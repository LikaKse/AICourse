"""Правила классификации запросов и технической проверки ответов.

Важно: validate_local_answer проверяет только пригодность ответа для
маршрутизации (пустота, отказ, явная ошибка, минимальная длина/формат).
Она не проверяет фактическую истинность и не заменяет evaluator.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Request:
    id: str
    text: str
    private: bool = False
    required_format: str | None = None
    category: str = "simple"


@dataclass(frozen=True)
class Decision:
    category: str
    private: bool
    score: int
    reasons: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class ValidationResult:
    ok: bool
    reasons: tuple[str, ...]
    checks: tuple[dict, ...] = field(default_factory=tuple)


_PRIVATE_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b"),
        "email",
    ),
    (
        re.compile(r"(?<![\d+])(?:\+?\d[\d\s().\-]{8,}\d)(?!\d)"),
        "phone_number",
    ),
    (
        re.compile(
            r"\b(?:ИНН|СНИЛС|паспорт\w*|passport|password|пароль|секрет|secret|"
            r"api[_\-]?key|access[_\-]?token|private[_\-]?key)\b",
            re.IGNORECASE,
        ),
        "sensitive_term",
    ),
    (
        re.compile(r"\bsk-[A-Za-z0-9_\-]{12,}\b"),
        "api_key_like",
    ),
    (
        re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
        "aws_key_like",
    ),
)

_ANALYSIS_TERMS = (
    "проанализ",
    "сравни",
    "исследуй",
    "почему",
    "объясни",
    "пошаг",
    "многошаг",
    "стратег",
    "архитектур",
    "таблиц",
    "код",
    "json",
    "план",
    "контекст",
    "длинн",
    "несколько этапов",
    "декомпоз",
    "оцен",
)
_LONG_TERMS = ("длинн", "контекст", "многошаг", "пошаг", "несколько этапов")

_ERROR_RE = re.compile(
    r"\b(?:error|traceback|exception|failed|failure|timeout|ошибка|сбой|"
    r"не удалось)\b",
    re.IGNORECASE,
)
_REFUSAL_RE = re.compile(
    r"(?:не могу|не знаю|недостаточно (?:информации|данных)|"
    r"как языковая модель|cannot (?:answer|help)|i can't|i do not know|"
    r"невозможно ответить|не удалось ответить)",
    re.IGNORECASE,
)
_JSON_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)```", re.IGNORECASE | re.DOTALL)


def detect_private(text: str) -> tuple[bool, tuple[str, ...]]:
    reasons: list[str] = []
    for pattern, label in _PRIVATE_PATTERNS:
        if pattern.search(text):
            reasons.append(label)
    return bool(reasons), tuple(dict.fromkeys(reasons))


def classify(
    text: str,
    *,
    private_flag: bool = False,
) -> Decision:
    private_pattern, reasons = detect_private(text)
    private = bool(private_flag or private_pattern)
    if private:
        if private_flag:
            reasons = ("explicit_private", *reasons)
        return Decision(
            category="private",
            private=True,
            score=99,
            reasons=tuple(dict.fromkeys(reasons)),
        )

    lower = text.casefold()
    score = 0
    if len(text) >= 350:
        score += 2
    if len(text) >= 700:
        score += 2
    score += sum(1 for term in _ANALYSIS_TERMS if term in lower)
    if text.count("?") >= 2:
        score += 1
    if len(re.findall(r"^\s*(?:[-*]|\d+[.)])\s+", text, re.MULTILINE)) >= 2:
        score += 1

    long_context = len(text) >= 700 or any(term in lower for term in _LONG_TERMS)
    if long_context:
        category = "long_context"
    elif score >= 1 or len(text) >= 350:
        category = "complex"
    else:
        category = "simple"

    # The category is decided only by the policy rules above. Request.category
    # in the demo set is metadata, not a routing override.
    return Decision(
        category=category,
        private=False,
        score=score,
        reasons=(
            f"length={len(text)}",
            f"score={score}",
            f"long_context={long_context}",
        ),
    )


def _minimum_answer_chars(query: str) -> int:
    # Short factual questions may have short answers ("Париж", "4").
    if len(query) < 20:
        return 1
    return max(8, min(40, len(query) // 10))


def _check_json(answer: str) -> tuple[bool, str]:
    text = answer.strip()
    match = _JSON_FENCE_RE.search(text)
    candidate = match.group(1) if match else text
    try:
        json.loads(candidate)
    except json.JSONDecodeError:
        return False, "required JSON could not be parsed"
    return True, "valid JSON"


def validate_local_answer(
    query: str,
    answer: str,
    *,
    required_format: str | None = None,
) -> ValidationResult:
    checks: list[dict] = []
    reasons: list[str] = []

    def add(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"name": name, "ok": ok, "detail": detail})
        if not ok:
            reasons.append(name)

    text = (answer or "").strip()
    add("non_empty", bool(text), "answer is empty" if not text else "")
    if not text:
        return ValidationResult(False, tuple(reasons), tuple(checks))

    add(
        "no_error",
        _ERROR_RE.search(text) is None,
        "provider/error marker found" if _ERROR_RE.search(text) else "",
    )
    add(
        "no_refusal",
        _REFUSAL_RE.search(text) is None,
        "refusal/cannot-answer marker found" if _REFUSAL_RE.search(text) else "",
    )
    minimum = _minimum_answer_chars(query)
    add(
        "minimum_length",
        len(text) >= minimum,
        f"{len(text)} chars, minimum {minimum}",
    )

    if required_format:
        fmt = required_format.lower()
        if fmt == "json":
            ok, detail = _check_json(text)
            add("required_json", ok, detail)
        elif fmt == "list":
            lines = [
                line
                for line in text.splitlines()
                if re.match(r"^\s*(?:[-*]|\d+[.)])\s+\S", line)
            ]
            add("required_list", len(lines) >= 2, f"{len(lines)} list items")
        elif fmt == "code":
            ok = "```" in text or re.search(r"\b(?:def|class)\s+\w+", text) is not None
            add("required_code", ok, "code block/function not found")
        elif fmt == "table":
            lines = [line for line in text.splitlines() if "|" in line]
            add("required_table", len(lines) >= 2, f"{len(lines)} table-like lines")

    return ValidationResult(ok=not reasons, reasons=tuple(reasons), checks=tuple(checks))
