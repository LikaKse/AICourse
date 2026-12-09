"""Read-only preflight checks for model/runtime artifacts."""

from __future__ import annotations

import hashlib
import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from config import DEFAULT_PATHS, AppPaths
from errors import PreflightError

MACHO_64_LE = b"\xcf\xfa\xed\xfe"
MACHO_64_BE = b"\xfe\xed\xfa\xcf"
MACHO_32_LE = b"\xce\xfa\xed\xfe"
MACHO_32_BE = b"\xfe\xed\xfa\xce"

CPU_ARCH_ABI64 = 0x01000000
CPU_TYPE_X86 = 7
CPU_TYPE_ARM = 12
CPU_TYPE_POWERPC = 18

CPU_NAMES = {
    CPU_TYPE_X86: "i386",
    CPU_TYPE_X86 | CPU_ARCH_ABI64: "x86_64",
    CPU_TYPE_ARM: "arm",
    CPU_TYPE_ARM | CPU_ARCH_ABI64: "arm64",
    CPU_TYPE_POWERPC: "ppc",
    CPU_TYPE_POWERPC | CPU_ARCH_ABI64: "ppc64",
}


def sha256_file(path: str | Path, *, chunk_size: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        while True:
            chunk = handle.read(chunk_size)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def read_macho_architecture(path: str | Path) -> str:
    """Return a readable architecture name for a thin Mach-O file."""
    with Path(path).open("rb") as handle:
        header = handle.read(8)
    if len(header) < 8:
        raise PreflightError(f"not a Mach-O file (short header): {path}")
    magic = header[:4]
    if magic in (MACHO_64_LE, MACHO_32_LE):
        cputype = struct.unpack("<I", header[4:8])[0]
    elif magic in (MACHO_64_BE, MACHO_32_BE):
        cputype = struct.unpack(">I", header[4:8])[0]
    else:
        raise PreflightError(f"not a thin Mach-O file: {path}")
    return CPU_NAMES.get(cputype, f"cputype-0x{cputype:08x}")


@dataclass(frozen=True)
class ArtifactCheck:
    label: str
    path: Path
    exists: bool
    regular: bool
    not_symlink: bool
    size: int | None = None
    size_ok: bool | None = None
    sha256: str | None = None
    sha_ok: bool | None = None
    arch: str | None = None
    arch_ok: bool | None = None
    required: bool = True
    skipped: bool = False
    warnings: tuple[str, ...] = field(default_factory=tuple)
    errors: tuple[str, ...] = field(default_factory=tuple)

    @property
    def ok(self) -> bool:
        return not self.errors

    def status_line(self) -> str:
        if self.skipped:
            state = "SKIP"
        elif self.errors:
            state = "FAIL"
        else:
            state = "OK"
        line = f"[preflight] {self.label}: {state} ({self.path})"
        if self.skipped:
            line += " - optional, not present"
        return line


@dataclass(frozen=True)
class PreflightReport:
    checks: tuple[ArtifactCheck, ...]
    errors: tuple[str, ...]
    warnings: tuple[str, ...] = field(default_factory=tuple)

    @property
    def ok(self) -> bool:
        return not self.errors

    def status_lines(self) -> list[str]:
        lines = [check.status_line() for check in self.checks]
        lines.extend(f"[preflight] warning: {warning}" for warning in self.warnings)
        lines.extend(f"[preflight] error: {error}" for error in self.errors)
        return lines


def check_artifact(
    *,
    label: str,
    path: str | Path,
    expected_sha256: str,
    expected_size: int | None = None,
    expected_arch: str | None = None,
    required: bool = True,
    sha_func: Callable[[str | Path], str] = sha256_file,
    arch_func: Callable[[str | Path], str] = read_macho_architecture,
) -> ArtifactCheck:
    artifact = Path(path)
    errors: list[str] = []
    warnings: list[str] = []
    exists = artifact.exists()
    not_symlink = not artifact.is_symlink()
    regular = artifact.is_file() and not artifact.is_symlink()

    if not exists:
        if required:
            errors.append(f"{label} missing: {artifact}")
        else:
            warnings.append(f"{label} not present (optional): {artifact}")
            return ArtifactCheck(
                label=label,
                path=artifact,
                exists=False,
                regular=False,
                not_symlink=not_symlink,
                required=required,
                skipped=True,
                warnings=tuple(warnings),
            )
    if exists and not not_symlink:
        errors.append(f"{label} must not be a symlink: {artifact}")
    if exists and not regular:
        errors.append(f"{label} is not a regular file: {artifact}")

    size = None
    size_ok = None
    sha = None
    sha_ok = None
    arch = None
    arch_ok = None

    if regular:
        size = artifact.stat().st_size
        if expected_size is not None:
            size_ok = size == expected_size
            if not size_ok:
                errors.append(
                    f"{label} size mismatch: expected {expected_size}, got {size}"
                )
        try:
            sha = sha_func(artifact)
            sha_ok = sha.lower() == expected_sha256.lower()
            if not sha_ok:
                errors.append(f"{label} SHA-256 mismatch: {artifact}")
        except OSError as exc:
            errors.append(f"{label} cannot be hashed: {exc}")
        if expected_arch is not None:
            try:
                arch = arch_func(artifact)
                arch_ok = arch == expected_arch
                if not arch_ok:
                    errors.append(
                        f"{label} architecture mismatch: expected "
                        f"{expected_arch}, got {arch}"
                    )
            except (OSError, PreflightError) as exc:
                errors.append(f"{label} architecture check failed: {exc}")

    return ArtifactCheck(
        label=label,
        path=artifact,
        exists=exists,
        regular=regular,
        not_symlink=not_symlink,
        size=size,
        size_ok=size_ok,
        sha256=sha,
        sha_ok=sha_ok,
        arch=arch,
        arch_ok=arch_ok,
        required=required,
        warnings=tuple(warnings),
        errors=tuple(errors),
    )


def run_preflight(
    paths: AppPaths = DEFAULT_PATHS,
    *,
    require_tokenizer: bool = False,
    sha_func: Callable[[str | Path], str] = sha256_file,
    arch_func: Callable[[str | Path], str] = read_macho_architecture,
) -> PreflightReport:
    checks = (
        check_artifact(
            label="model",
            path=paths.model,
            expected_sha256=paths.model_sha256,
            expected_size=paths.model_size_bytes,
            sha_func=sha_func,
        ),
        check_artifact(
            label="llama-cli",
            path=paths.llama_cli,
            expected_sha256=paths.llama_cli_sha256,
            expected_arch=paths.expected_arch,
            sha_func=sha_func,
            arch_func=arch_func,
        ),
        check_artifact(
            label="llama-tokenize",
            path=paths.tokenizer,
            expected_sha256=paths.tokenizer_sha256,
            expected_arch=paths.expected_arch,
            required=require_tokenizer,
            sha_func=sha_func,
            arch_func=arch_func,
        ),
    )
    errors = tuple(error for check in checks for error in check.errors)
    warnings = tuple(warning for check in checks for warning in check.warnings)
    return PreflightReport(checks=checks, errors=errors, warnings=warnings)


def require_preflight(report: PreflightReport) -> None:
    if not report.ok:
        raise PreflightError("; ".join(report.errors))
