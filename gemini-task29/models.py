"""Day29 model specs and static integrity verification.

Nothing here loads a model or starts a runtime.  Verification consists of a
pinned-revision check, file size and SHA-256 checks, and static GGUF metadata
checks.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path

import gguf

PINNED_REVISION = re.compile(r"^[0-9a-f]{40}$")
FORBIDDEN_REVISIONS = {"main", "master", "latest", "HEAD"}
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")

STATUS_VERIFIED = "VERIFIED"
STATUS_BLOCKED = "BLOCKED"
STATUS_UNKNOWN = "UNKNOWN"


class VerificationError(RuntimeError):
    """Raised when a model file cannot be inspected at all."""


@dataclass(frozen=True)
class ModelSpec:
    key: str
    label: str
    repo: str
    revision: str
    filename: str
    expected_size: int
    expected_sha256: str
    expected_file_type: int
    expected_architecture: str
    local_path: Path
    provenance: str

    @property
    def url(self) -> str:
        return (
            f"https://huggingface.co/{self.repo}/resolve/"
            f"{self.revision}/{self.filename}"
        )

    @property
    def download_required(self) -> bool:
        return self.provenance != "day27-existing"


@dataclass
class ModelVerification:
    spec: ModelSpec
    status: str = STATUS_UNKNOWN
    checks: list[dict] = field(default_factory=list)
    local_size: int | None = None
    local_sha256: str | None = None
    gguf: gguf.GgufInfo | None = None
    blocked_reason: str | None = None
    unknown_reason: str | None = None
    cross_checks: dict | None = None

    def add(self, name: str, ok: bool | None, detail: str) -> None:
        self.checks.append({"name": name, "ok": ok, "detail": detail})

    @property
    def failed_checks(self) -> list[dict]:
        return [item for item in self.checks if item["ok"] is False]

    @property
    def unknown_checks(self) -> list[dict]:
        return [item for item in self.checks if item["ok"] is None]

    def to_dict(self) -> dict:
        spec = self.spec
        return {
            "key": spec.key,
            "label": spec.label,
            "status": self.status,
            "provenance": spec.provenance,
            "source": {
                "repo": spec.repo,
                "revision": spec.revision,
                "filename": spec.filename,
                "url": spec.url,
                "download_required": spec.download_required,
            },
            "expected": {
                "size_bytes": spec.expected_size,
                "sha256_lfs_oid": spec.expected_sha256,
                "file_type": spec.expected_file_type,
                "file_type_name": gguf.FILE_TYPES.get(spec.expected_file_type),
                "architecture": spec.expected_architecture,
            },
            "local": {
                "path": str(spec.local_path),
                "size_bytes": self.local_size,
                "sha256": self.local_sha256,
            },
            "matches": {
                "size": self.local_size == spec.expected_size,
                "sha256": self.local_sha256 == spec.expected_sha256,
            },
            "gguf": self.gguf.to_dict() if self.gguf else None,
            "checks": self.checks,
            "cross_checks": self.cross_checks,
            "blocked_reason": self.blocked_reason,
            "unknown_reason": self.unknown_reason,
        }


def sha256_file(path: str | Path, chunk_size: int = 4 * 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        while True:
            chunk = handle.read(chunk_size)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def validate_spec(spec: ModelSpec) -> None:
    if spec.revision in FORBIDDEN_REVISIONS or not PINNED_REVISION.match(spec.revision):
        raise VerificationError(
            f"{spec.key}: revision must be a pinned 40-hex commit, got {spec.revision!r}"
        )
    if not SHA256_RE.match(spec.expected_sha256):
        raise VerificationError(f"{spec.key}: expected SHA-256 is not 64 hex chars")
    if spec.expected_size <= 0:
        raise VerificationError(f"{spec.key}: expected size must be positive")
    if spec.filename in {"", "latest", "main"}:
        raise VerificationError(f"{spec.key}: filename is not pinned")


def verify_model(spec: ModelSpec) -> ModelVerification:
    """Verify one model file; never substitutes a different file."""

    result = ModelVerification(spec=spec)

    try:
        validate_spec(spec)
    except VerificationError as exc:
        result.add("pinned_revision", False, str(exc))
        return _finalize(result)

    result.add(
        "pinned_revision",
        True,
        f"repo {spec.repo} @ {spec.revision}",
    )

    path = Path(spec.local_path)
    if not path.is_file():
        result.add("file_exists", False, f"missing file: {path}")
        return _finalize(result)
    result.add("file_exists", True, str(path))

    result.local_size = path.stat().st_size
    result.add(
        "size",
        result.local_size == spec.expected_size,
        f"{result.local_size} bytes (expected {spec.expected_size})",
    )

    result.local_sha256 = sha256_file(path)
    result.add(
        "sha256",
        result.local_sha256 == spec.expected_sha256,
        f"{result.local_sha256} (expected LFS OID {spec.expected_sha256})",
    )

    try:
        info = gguf.read_gguf(path)
    except gguf.GgufError as exc:
        result.add("gguf_parse", False, str(exc))
        return _finalize(result)
    result.gguf = info
    result.add(
        "gguf_parse",
        True,
        f"GGUF v{info.version}, {info.tensor_count} tensors, "
        f"{info.metadata_count} metadata entries",
    )

    result.add(
        "architecture",
        info.architecture == spec.expected_architecture,
        f"{info.architecture!r} (expected {spec.expected_architecture!r})",
    )
    result.add(
        "file_type",
        info.file_type == spec.expected_file_type,
        f"{info.file_type} ({info.quantization}) "
        f"(expected {spec.expected_file_type} "
        f"({gguf.FILE_TYPES.get(spec.expected_file_type)}))",
    )

    markers = gguf.chatml_markers(info.chat_template)
    if info.chat_template is None:
        result.add("chat_template", False, "tokenizer.chat_template is missing")
    elif not (markers["im_start"] and markers["im_end"]):
        result.add(
            "chat_template",
            None,
            "chat_template present but has no <|im_start|>/<|im_end|> markers",
        )
    else:
        result.add(
            "chat_template",
            True,
            "chat_template contains ChatML markers; "
            f"system_role={markers['system_role']}",
        )

    result.add(
        "tokenizer_metadata",
        bool(info.tokenizer_model and info.vocab_size),
        f"model={info.tokenizer_model!r}, vocab_size={info.vocab_size}, "
        f"bos={info.bos_token_id}, eos={info.eos_token_id}, "
        f"add_bos={info.add_bos_token}, add_eos={info.add_eos_token}",
    )

    return _finalize(result)


def _finalize(result: ModelVerification) -> ModelVerification:
    if result.failed_checks:
        result.status = STATUS_BLOCKED
        result.blocked_reason = "; ".join(
            f"{item['name']}: {item['detail']}" for item in result.failed_checks
        )
    elif result.unknown_checks:
        result.status = STATUS_UNKNOWN
        result.unknown_reason = "; ".join(
            f"{item['name']}: {item['detail']}" for item in result.unknown_checks
        )
    else:
        result.status = STATUS_VERIFIED
    return result
