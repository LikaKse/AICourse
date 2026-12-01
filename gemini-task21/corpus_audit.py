"""Аудит исходных файлов корпуса: секреты и персональные данные.

Статусы:
- clean: находок нет (или только разрешённые placeholder-строки);
- review_required: неоднозначная PII/возможный секрет, нужно ручное подтверждение;
- blocked: подтверждённый секрет/чувствительное значение, файл нельзя копировать.

В отчёт попадают только masked_fragment, тип находки, файл и строка.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

STATUS_CLEAN = "clean"
STATUS_REVIEW = "review_required"
STATUS_BLOCKED = "blocked"

PLACEHOLDER_VALUES = {
    "...",
    "…",
    "ваш_ключ",
    "your_key",
    "your-key",
    "your_api_key",
    "changeme",
    "change_me",
    "none",
    "null",
    "***",
    "<key>",
    "<token>",
}

BLOCKED_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("google_api_key", re.compile(r"AIza[0-9A-Za-z_\-]{35}")),
    ("openai_api_key", re.compile(r"\bsk-[A-Za-z0-9_\-]{20,}\b")),
    ("github_token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("slack_token", re.compile(r"\bxox[baprs]-[A-Za-z0-9\-]{10,}\b")),
    (
        "private_key",
        re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"),
    ),
    ("passport_number", re.compile(r"\b\d{2}\s?\d{2}\s?\d{6}\b")),
    ("snils", re.compile(r"\b\d{3}-\d{3}-\d{3}\s?\d{2}\b")),
]

REVIEW_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("email", re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")),
    (
        "phone",
        re.compile(r"(?<![A-Za-z0-9])(?!\d{4}-\d{2}-\d{2})(?:\+?\d[\d\s().\-]{8,}\d)(?![A-Za-z0-9])"),
    ),
    (
        "possible_pii",
        re.compile(
            r"(?i)\b(?:ФИО|ИНН|СНИЛС|паспорт|дата рождения|адрес регистрации|"
            r"проживаю|прописан|e-mail|email)\b"
        ),
    ),
]

SECRET_ASSIGNMENT = re.compile(
    r"(?i)\b(api[_-]?key|secret|password|passwd|access[_-]?token|auth[_-]?token)\b"
    r"\s*[:=]\s*[\"']?([^\s\"'<>]{8,})"
)

HIGH_ENTROPY = re.compile(r"\b[A-Fa-f0-9]{40,}\b")


@dataclass(frozen=True)
class Finding:
    type: str
    severity: str
    line: int
    masked_fragment: str


@dataclass
class AuditResult:
    path: str
    sha256: str
    status: str
    findings: list[Finding]
    words: int
    chars: int
    nonblank_lines: int
    checked_at: str

    def to_dict(self) -> dict:
        data = asdict(self)
        data["findings"] = [asdict(item) for item in self.findings]
        return data


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def mask_value(value: str) -> str:
    """Безопасная маска: не сохраняет полное значение."""
    clean = value.strip()
    if not clean:
        return "***"
    if "@" in clean:
        local, _, domain = clean.partition("@")
        tld = domain.rsplit(".", 1)[-1] if "." in domain else ""
        return f"{local[:1]}***@***.{tld}" if tld else f"{local[:1]}***@***"
    digits = re.sub(r"\D", "", clean)
    if len(digits) >= 7:
        return f"***{digits[-2:]} (digits={len(digits)})"
    if len(clean) <= 6:
        return "***"
    return f"{clean[:3]}***{clean[-2:]} (len={len(clean)})"


def _is_placeholder(value: str) -> bool:
    lowered = value.strip().strip("\"'").lower()
    if lowered in PLACEHOLDER_VALUES:
        return True
    if lowered.startswith("<") and lowered.endswith(">"):
        return True
    if lowered.startswith("${") and lowered.endswith("}"):
        return True
    return False


def _line_findings(line: str, line_no: int) -> list[Finding]:
    findings: list[Finding] = []
    for name, pattern in BLOCKED_PATTERNS:
        for match in pattern.finditer(line):
            findings.append(Finding(name, STATUS_BLOCKED, line_no, mask_value(match.group(0))))
    for name, pattern in REVIEW_PATTERNS:
        for match in pattern.finditer(line):
            findings.append(Finding(name, STATUS_REVIEW, line_no, mask_value(match.group(0))))
    for match in SECRET_ASSIGNMENT.finditer(line):
        value = match.group(2)
        if _is_placeholder(value):
            continue
        findings.append(Finding("secret_assignment", STATUS_BLOCKED, line_no, mask_value(value)))
    for match in HIGH_ENTROPY.finditer(line):
        findings.append(Finding("high_entropy", STATUS_REVIEW, line_no, mask_value(match.group(0))))
    return findings


def audit_text(path: str, text: str) -> AuditResult:
    findings: list[Finding] = []
    private_key = re.search(
        r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----",
        text,
    )
    if private_key:
        line_no = text[:private_key.start()].count("\n") + 1
        findings.append(Finding("private_key", STATUS_BLOCKED, line_no, "***PRIVATE KEY***"))
    for line_no, line in enumerate(text.splitlines(), 1):
        findings.extend(_line_findings(line, line_no))
    if any(item.severity == STATUS_BLOCKED for item in findings):
        status = STATUS_BLOCKED
    elif findings:
        status = STATUS_REVIEW
    else:
        status = STATUS_CLEAN
    return AuditResult(
        path=path,
        sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(),
        status=status,
        findings=findings,
        words=len(text.split()),
        chars=len(text),
        nonblank_lines=sum(1 for line in text.splitlines() if line.strip()),
        checked_at=utc_now_iso(),
    )


def audit_file(root: Path, relative_path: str) -> AuditResult:
    path = root / relative_path
    text = path.read_text(encoding="utf-8")
    return audit_text(relative_path, text)


def load_overrides(path: Path) -> dict[str, dict]:
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    return {item["path"]: item for item in data.get("items", [])}


def apply_override(result: AuditResult, overrides: dict[str, dict]) -> tuple[AuditResult, str | None]:
    """Разрешает review_required только при совпадении SHA-256. blocked не разрешается."""
    override = overrides.get(result.path)
    if not override or result.status != STATUS_REVIEW:
        return result, None
    if override.get("status") != STATUS_CLEAN:
        return result, None
    if override.get("sha256") != result.sha256:
        return result, "override_sha_mismatch"
    return (
        AuditResult(
            path=result.path,
            sha256=result.sha256,
            status=STATUS_CLEAN,
            findings=result.findings,
            words=result.words,
            chars=result.chars,
            nonblank_lines=result.nonblank_lines,
            checked_at=result.checked_at,
        ),
        "manual_override",
    )


def audit_many(root: Path, sources: Iterable[tuple[str, str, str]], overrides_path: Path) -> list[dict]:
    overrides = load_overrides(overrides_path)
    report: list[dict] = []
    for origin, corpus_path, fmt in sources:
        result = audit_file(root, origin)
        result, override_reason = apply_override(result, overrides)
        payload = result.to_dict()
        payload["origin"] = origin
        payload["corpus_path"] = corpus_path
        payload["format"] = fmt
        if override_reason:
            payload["override"] = override_reason
        report.append(payload)
    return report


def write_report(path: Path, items: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "version": 1,
        "generated_at": utc_now_iso(),
        "summary": {
            STATUS_CLEAN: sum(1 for item in items if item["status"] == STATUS_CLEAN),
            STATUS_REVIEW: sum(1 for item in items if item["status"] == STATUS_REVIEW),
            STATUS_BLOCKED: sum(1 for item in items if item["status"] == STATUS_BLOCKED),
        },
        "items": items,
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
