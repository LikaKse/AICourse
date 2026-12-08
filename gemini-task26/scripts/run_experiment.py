#!/usr/bin/env python3
"""Guarded llama-cli runner for Day26.

Production safety dependencies are fixed paths.  Callers cannot replace the
monitor, time binary, config or llama-cli through CLI options.  Tests may inject
RunDependencies directly, but the CLI path is closed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import secrets
import signal
import stat
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from types import MappingProxyType
from typing import Any, Callable, Iterable, Mapping, Sequence

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from day26_core import (  # noqa: E402
    A_RSS_LIMIT_BYTES,
    B_RSS_LIMIT_BYTES,
    B2_TO_B1_MAX_SWAP_MB,
    CONTEXT_SEQUENCE,
    MAX_UNRESPONSIVE_SECONDS,
    MIN_FREE_SWAP_MB,
    MANDATORY_A_RUNS,
    B_REQUIRED_RUNS,
    ALLOWED_RUN_IDS,
    RUN_SPECS,
    RUN_SWAP_GROWTH_LIMIT_MB,
    append_jsonl,
    check_context,
    _context_prerequisite_error,
    empty_result,
    evaluate_b3,
    row_fingerprint,
    swap_metrics,
    validate_result_row,
    validate_run_id,
)
from day26_state import (  # noqa: E402
    LockBusy,
    StateError,
    block_state_error,
    clear_run_in_progress,
    init_state,
    load_state,
    paths as state_paths,
    publish_run,
    read_registry,
    read_run_in_progress,
    register_run,
    run_lock,
    seal_run,
    write_block_state,
    write_emergency_block,
    write_run_in_progress,
)
from day26_tokenizer import (  # noqa: E402
    TRUSTED_TOKENIZER_BINARY_SHA256,
    TokenizerError,
    count_prompt_tokens,
    sha256_file,
    verify_manifest,
)

CONFIG_PATH = ROOT / "config" / "models.json"
RUNTIME_DIR = ROOT / "runtime" / "llama-b13044-bin-macos-x64"
RUNTIME_BINARY = RUNTIME_DIR / "llama-cli"
MONITOR_SCRIPT = ROOT / "scripts" / "monitor_macos.sh"
TIME_BIN = Path("/usr/bin/time")
STATE_DIR = ROOT / "results" / "state"

# Trust anchors intentionally live in code, not in mutable models.json.
# They stay null until an independent verification of the downloaded artifacts.
TRUSTED_RUNTIME_BINARY_SHA256: str | None = None
TRUSTED_MONITOR_SCRIPT_SHA256: str | None = None

EXPECTED_RUNTIME = {
    "primary": "llama.cpp",
    "version": "b13044",
    "build": "llama-b13044-bin-macos-x64",
    "commit": "d9fdc03b8f4b7848a272fe196297f2e7c38ff630",
    "asset": "llama-b13044-bin-macos-x64.tar.gz",
    "asset_size_bytes": 12806044,
    "asset_sha256": "bef794b46fae583bc03850846665adabe8a7befb453497bfa077f4688c1b0dce",
    "fallback": "Ollama",
}
EXPECTED_MODEL_FILES = {
    "A": (
        {
            "name": "qwen2.5-1.5b-instruct-q4_k_m.gguf",
            "size_bytes": 1117320736,
            "sha256": "6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e",
        },
    ),
    "B": (
        {
            "name": "qwen2.5-7b-instruct-q4_k_m-00001-of-00002.gguf",
            "size_bytes": 3993201344,
            "sha256": "dfce12e3862a5283ccfb88221b48480e58745165de856439950d0f22590580db",
        },
        {
            "name": "qwen2.5-7b-instruct-q4_k_m-00002-of-00002.gguf",
            "size_bytes": 689872288,
            "sha256": "539cf93f78e887edea1c04e2d7d8cdaca9d01dae9c9025bcb8accbe29df3d72a",
        },
    ),
}
EXPECTED_MODEL_IDS = {
    "A": {
        "model_id": "qwen2.5-1.5b-q4_k_m",
        "revision": "dd26da440ef0330c47919d1ecae0966d24022222",
        "quantization": "Q4_K_M",
    },
    "B": {
        "model_id": "qwen2.5-7b-q4_k_m",
        "revision": "293ca9a10157b0e5fc5cb32af8b636a88bede891",
        "quantization": "Q4_K_M",
    },
}

MONITOR_HEADER = "timestamp,pid,rss_kb,rss_bytes,swap_used_mb,swap_free_mb,memory_pressure"
MONITOR_ENV = MappingProxyType(
    {
        "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
        "LANG": "C",
        "LC_ALL": "C",
        "TZ": "UTC",
    }
)
# Every helper command (sysctl, ps, pmset, file, ...) gets this explicit
# allowlist.  None of them may inherit the caller environment.
SYSTEM_ENV = MappingProxyType(
    {
        "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
        "LANG": "C",
        "LC_ALL": "C",
        "TZ": "UTC",
    }
)
LLAMA_ENV = MappingProxyType(
    {
        "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
        "LANG": "C",
        "LC_ALL": "C",
        "TZ": "UTC",
    }
)
UNAVAILABLE_GRACE_SECONDS = 5.0
MONITOR_WAIT_SECONDS = 5.0
SIGINT_WAIT_SECONDS = 5.0
SIGTERM_WAIT_SECONDS = 5.0
SIGKILL_WAIT_SECONDS = 2.0
MIN_MONITOR_INTERVAL = 0.1
MAX_MONITOR_INTERVAL = 5.0

TIME_L_RSS_RE = re.compile(r"(?m)^\s*(\d+)\s+maximum resident set size\s*$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")


class PreflightError(RuntimeError):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class RunDependencies:
    config_path: Path = CONFIG_PATH
    runtime_binary: Path = RUNTIME_BINARY
    monitor_script: Path = MONITOR_SCRIPT
    time_bin: Path = TIME_BIN
    state_dir: Path = STATE_DIR


DEFAULT_DEPENDENCIES = RunDependencies()


@dataclass(frozen=True)
class ModelFiles:
    model: dict[str, Any]
    paths: tuple[Path, ...]
    sizes: tuple[int, ...]
    hashes: tuple[str, ...]

    @property
    def primary_path(self) -> Path:
        return self.paths[0]

    @property
    def sha256_joined(self) -> str:
        return ";".join(self.hashes)

    def to_list(self) -> list[dict[str, Any]]:
        return [
            {"name": path.name, "size_bytes": size, "sha256": digest}
            for path, size, digest in zip(self.paths, self.sizes, self.hashes)
        ]


@dataclass(frozen=True)
class SwapReading:
    used_mb: float
    free_mb: float
    total_mb: float


@dataclass(frozen=True)
class MonitorSample:
    timestamp: str
    pid: int
    rss_bytes: int | None
    swap_used_mb: float | None
    swap_free_mb: float | None
    memory_pressure: str | None


def utc_timestamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


@dataclass(frozen=True)
class FileIdentity:
    device: int
    inode: int
    size: int
    mtime_ns: int


def file_identity(path: str | Path) -> FileIdentity:
    info = Path(path).stat()
    return FileIdentity(
        device=info.st_dev,
        inode=info.st_ino,
        size=info.st_size,
        mtime_ns=info.st_mtime_ns,
    )


def artifact_identity_errors(
    before: Mapping[str, FileIdentity],
    *,
    paths_to_check: Sequence[str | Path],
) -> list[str]:
    errors: list[str] = []
    for raw_path in paths_to_check:
        key = str(Path(raw_path))
        if key not in before:
            errors.append(f"artifact_identity_missing:{key}")
            continue
        try:
            current = file_identity(raw_path)
        except OSError:
            errors.append(f"artifact_missing:{key}")
            continue
        if current != before[key]:
            errors.append(f"artifact_changed:{key}")
    return errors


def process_identity(
    pid: int,
    *,
    runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> str:
    completed = _run_command(
        ["/bin/ps", "-o", "lstart=,user=,pgid=", "-p", str(pid)],
        runner=runner,
        env=dict(MONITOR_ENV),
    )
    if completed.returncode != 0:
        raise PreflightError("process_identity_unavailable")
    identity = " ".join(completed.stdout.split())
    if not identity:
        raise PreflightError("process_identity_unavailable")
    return identity


def _run_command(
    command: Sequence[str],
    *,
    runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    timeout: float = 30.0,
    env: Mapping[str, str] | None = SYSTEM_ENV,
) -> subprocess.CompletedProcess[str]:
    if env is None:
        raise PreflightError("subprocess_environment_required")
    kwargs: dict[str, Any] = {
        "capture_output": True,
        "text": True,
        "timeout": timeout,
        "check": False,
        "env": dict(env),
    }
    return runner(list(command), **kwargs)


def verify_production_dependencies(deps: RunDependencies) -> None:
    expected = {
        "config_path": CONFIG_PATH,
        "runtime_binary": RUNTIME_BINARY,
        "monitor_script": MONITOR_SCRIPT,
        "time_bin": TIME_BIN,
        "state_dir": STATE_DIR,
    }
    for field_name, expected_path in expected.items():
        actual = Path(getattr(deps, field_name)).resolve()
        if actual != expected_path.resolve():
            raise PreflightError(f"untrusted_dependency:{field_name}")
    if not isinstance(TRUSTED_RUNTIME_BINARY_SHA256, str) or not HEX64_RE.match(
        TRUSTED_RUNTIME_BINARY_SHA256
    ):
        raise PreflightError("runtime_binary_sha256_not_pinned_in_code")
    if not isinstance(TRUSTED_MONITOR_SCRIPT_SHA256, str) or not HEX64_RE.match(
        TRUSTED_MONITOR_SCRIPT_SHA256
    ):
        raise PreflightError("monitor_script_sha256_not_pinned_in_code")
    if not isinstance(TRUSTED_TOKENIZER_BINARY_SHA256, str) or not HEX64_RE.match(
        TRUSTED_TOKENIZER_BINARY_SHA256
    ):
        raise PreflightError("tokenizer_trust_anchor_not_pinned_in_code")
    verify_monitor_script(
        deps.monitor_script,
        expected_sha256=TRUSTED_MONITOR_SCRIPT_SHA256,
    )
    verify_time_bin(deps.time_bin)


def verify_monitor_script(
    path: str | Path,
    *,
    expected_sha256: str,
) -> Path:
    candidate = Path(path)
    if candidate.resolve() != MONITOR_SCRIPT.resolve():
        raise PreflightError("untrusted_monitor_script")
    if not candidate.is_file() or not os.access(candidate, os.X_OK):
        raise PreflightError("monitor_script_missing_or_not_executable")
    if not isinstance(expected_sha256, str) or not HEX64_RE.match(
        expected_sha256
    ):
        raise PreflightError("monitor_script_sha256_invalid")
    if sha256_file(candidate) != expected_sha256:
        raise PreflightError("monitor_script_sha256_mismatch")
    return candidate


def verify_time_bin(path: str | Path) -> Path:
    candidate = Path(path)
    if candidate.resolve() != TIME_BIN.resolve():
        raise PreflightError("untrusted_time_binary")
    if not candidate.is_file() or not os.access(candidate, os.X_OK):
        raise PreflightError("time_binary_missing")
    return candidate


def load_config(path: str | Path) -> dict[str, Any]:
    config_path = Path(path)
    if not config_path.is_file():
        raise PreflightError("config_missing")
    try:
        config = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PreflightError("config_invalid") from exc
    if not isinstance(config, dict):
        raise PreflightError("config_invalid")
    if config.get("verified_locally") is not False:
        raise PreflightError("config_verified_locally_must_be_false")
    runtime = config.get("runtime")
    if not isinstance(runtime, dict):
        raise PreflightError("config_runtime_invalid")
    for key, value in EXPECTED_RUNTIME.items():
        if runtime.get(key) != value:
            raise PreflightError(f"config_runtime_mismatch:{key}")
    if runtime.get("fallback_policy") != "only_with_separate_approval":
        raise PreflightError("config_fallback_policy_mismatch")
    models = config.get("models")
    if not isinstance(models, list) or len(models) != 2:
        raise PreflightError("config_model_set_mismatch")
    seen: set[str] = set()
    for model in models:
        role = model.get("role")
        if role not in {"A", "B"} or role in seen:
            raise PreflightError("config_model_role_mismatch")
        seen.add(role)
        expected_identity = EXPECTED_MODEL_IDS[role]
        for key, value in expected_identity.items():
            if model.get(key) != value:
                raise PreflightError(f"config_model_{role}_mismatch:{key}")
        files = model.get("files")
        if not isinstance(files, list):
            raise PreflightError(f"config_model_{role}_files_invalid")
        expected_files = [dict(item) for item in EXPECTED_MODEL_FILES[role]]
        comparable = [
            {
                "name": item.get("name"),
                "size_bytes": item.get("size_bytes"),
                "sha256": item.get("sha256"),
            }
            for item in files
            if isinstance(item, dict)
        ]
        if comparable != expected_files:
            raise PreflightError(f"config_model_{role}_files_mismatch")
    if seen != {"A", "B"}:
        raise PreflightError("config_model_set_mismatch")
    return config


def find_model(config: dict[str, Any], role: str) -> dict[str, Any]:
    if role not in {"A", "B"}:
        raise PreflightError("invalid_role")
    for model in config.get("models", []):
        if model.get("role") == role:
            return model
    raise PreflightError(f"model_role_missing:{role}")


def verify_model_files(
    model_cfg: dict[str, Any],
    model_dir: str | Path,
    *,
    hasher: Callable[[str | Path], str] = sha256_file,
) -> ModelFiles:
    directory = Path(model_dir)
    if not directory.is_dir():
        raise PreflightError("model_dir_missing")
    paths: list[Path] = []
    sizes: list[int] = []
    hashes: list[str] = []
    for expected in model_cfg.get("files", []):
        name = expected.get("name")
        if not isinstance(name, str) or not name:
            raise PreflightError("model_config_invalid")
        path = directory / name
        if not path.is_file():
            raise PreflightError(f"model_file_missing:{name}")
        size = path.stat().st_size
        if size != expected.get("size_bytes"):
            raise PreflightError(f"model_file_size_mismatch:{name}")
        digest = hasher(path)
        if digest != expected.get("sha256"):
            raise PreflightError(f"model_file_sha256_mismatch:{name}")
        paths.append(path)
        sizes.append(size)
        hashes.append(digest)
    if not paths:
        raise PreflightError("model_config_invalid")
    return ModelFiles(
        model=model_cfg,
        paths=tuple(paths),
        sizes=tuple(sizes),
        hashes=tuple(hashes),
    )


def verify_runtime_binary(
    path: str | Path,
    *,
    expected_sha256: Any,
    expected_arch: str = "x86_64",
    runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    hasher: Callable[[str | Path], str] = sha256_file,
) -> str:
    binary = Path(path)
    if not isinstance(expected_sha256, str) or not HEX64_RE.match(expected_sha256):
        raise PreflightError("runtime_binary_sha256_not_approved")
    if not binary.is_file():
        raise PreflightError("runtime_binary_missing")
    if not os.access(binary, os.X_OK):
        raise PreflightError("runtime_binary_not_executable")
    actual_hash = hasher(binary)
    if actual_hash != expected_sha256:
        raise PreflightError("runtime_binary_sha256_mismatch")
    completed = _run_command(["/usr/bin/file", "-b", str(binary)], runner=runner)
    if completed.returncode != 0:
        raise PreflightError("runtime_file_inspection_failed")
    description = completed.stdout.strip()
    if "Mach-O" not in description or "64-bit" not in description:
        raise PreflightError("runtime_binary_not_macho64")
    if expected_arch not in description:
        raise PreflightError(f"runtime_binary_wrong_arch:{expected_arch}")
    return description


def read_boot_id(
    *,
    runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> str:
    completed = _run_command(
        ["/usr/sbin/sysctl", "-n", "kern.boottime"], runner=runner
    )
    if completed.returncode != 0:
        raise PreflightError("boot_id_unavailable")
    match = re.search(r"sec\s*=\s*(\d+)", completed.stdout)
    if not match:
        raise PreflightError("boot_id_unavailable")
    return f"boot-{match.group(1)}"


def read_swap(
    *,
    runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> SwapReading:
    completed = _run_command(
        ["/usr/sbin/sysctl", "-n", "vm.swapusage"], runner=runner
    )
    if completed.returncode != 0:
        raise PreflightError("swap_unavailable")
    text = completed.stdout

    def extract(label: str) -> float:
        match = re.search(label + r"\s*=\s*([0-9]+(?:[.,][0-9]+)?)M", text)
        if not match:
            raise PreflightError("swap_unavailable")
        value = float(match.group(1).replace(",", "."))
        if not math.isfinite(value) or value < 0:
            raise PreflightError("swap_invalid")
        return value

    return SwapReading(
        used_mb=extract("used"),
        free_mb=extract("free"),
        total_mb=extract("total"),
    )


def read_memory_pressure(
    *,
    runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> str:
    completed = _run_command(
        ["/usr/sbin/sysctl", "-n", "kern.memorystatus_vm_pressure_level"],
        runner=runner,
    )
    if completed.returncode != 0:
        return "unavailable"
    return {"1": "normal", "2": "warning", "4": "critical"}.get(
        completed.stdout.strip(), "unavailable"
    )


def capture_snapshot(
    *,
    run_id: str,
    kind: str,
    boot_id: str,
    swap: SwapReading | None = None,
    memory_pressure: str | None = None,
    now: Callable[[], str] = utc_timestamp,
    id_factory: Callable[[], str] | None = None,
) -> dict[str, Any]:
    if swap is None:
        swap = read_swap()
    if memory_pressure is None:
        memory_pressure = read_memory_pressure()
    snapshot_id = (
        id_factory()
        if id_factory is not None
        else f"{kind}_{run_id}_{boot_id}_{time.time_ns()}_{secrets.token_hex(4)}"
    )
    return {
        "kind": kind,
        "snapshot_id": snapshot_id,
        "run_id": run_id,
        "boot_id": boot_id,
        "timestamp": now(),
        "swap_used_mb": swap.used_mb,
        "swap_free_mb": swap.free_mb,
        "memory_pressure": memory_pressure,
    }


def load_b1_snapshot(path: str | Path, *, boot_id: str) -> dict[str, Any]:
    snapshot_path = Path(path)
    if not snapshot_path.is_file():
        raise PreflightError("b1_missing")
    try:
        payload = json.loads(snapshot_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PreflightError("b1_invalid") from exc
    if not isinstance(payload, dict):
        raise PreflightError("b1_invalid")
    for field in ("snapshot_id", "boot_id", "timestamp"):
        if not isinstance(payload.get(field), str) or not payload[field]:
            raise PreflightError(f"b1_missing_{field}")
    if payload.get("boot_id") != boot_id:
        raise PreflightError("b1_boot_mismatch")
    spent = payload.get("swap_used_mb")
    if (
        not isinstance(spent, (int, float))
        or isinstance(spent, bool)
        or not math.isfinite(spent)
        or spent < 0
    ):
        raise PreflightError("b1_swap_invalid")
    return payload


def read_time_l_peak_rss(text: str) -> int | None:
    matches = TIME_L_RSS_RE.findall(text)
    if not matches:
        return None
    peak = max(int(item) for item in matches)
    return peak if peak > 0 else None


def parse_monitor_sample(
    line: str,
    *,
    expected_pid: int | None = None,
) -> MonitorSample | None:
    text = line.strip()
    if not text or text == MONITOR_HEADER:
        return None
    parts = text.split(",")
    if len(parts) != 7:
        raise ValueError("monitor_row_has_wrong_column_count")
    timestamp, pid_text, rss_kb_text, rss_text, used_text, free_text, pressure = parts
    if not pid_text.isdigit():
        raise ValueError("monitor_pid_invalid")
    pid = int(pid_text)
    if pid <= 0 or (expected_pid is not None and pid != expected_pid):
        raise ValueError("monitor_pid_invalid")
    if rss_text == "":
        rss_bytes = None
    else:
        if not rss_text.isdigit() or int(rss_text) <= 0:
            raise ValueError("monitor_rss_invalid")
        rss_bytes = int(rss_text)
    if rss_kb_text not in {"", "0"} and not rss_kb_text.isdigit():
        raise ValueError("monitor_rss_kb_invalid")

    def parse_mb(value: str) -> float | None:
        if value == "":
            return None
        number = float(value)
        if not math.isfinite(number) or number < 0:
            raise ValueError("monitor_swap_invalid")
        return number

    normalized_pressure = pressure.strip()
    memory_pressure = (
        None
        if normalized_pressure in {"", "unavailable", "unknown"}
        else normalized_pressure
    )
    return MonitorSample(
        timestamp=timestamp,
        pid=pid,
        rss_bytes=rss_bytes,
        swap_used_mb=parse_mb(used_text),
        swap_free_mb=parse_mb(free_text),
        memory_pressure=memory_pressure,
    )


def monitor_violation(
    sample: MonitorSample,
    *,
    rss_limit_bytes: int,
    b2_swap_used_mb: float,
) -> str | None:
    if sample.rss_bytes is None:
        return "monitor_rss_unavailable"
    if sample.rss_bytes >= rss_limit_bytes:
        return "rss_limit_exceeded"
    if sample.swap_used_mb is None or sample.swap_free_mb is None:
        return "monitor_swap_unavailable"
    if sample.swap_used_mb - b2_swap_used_mb > RUN_SWAP_GROWTH_LIMIT_MB:
        return "swap_growth_exceeded"
    if sample.swap_free_mb < MIN_FREE_SWAP_MB:
        return "swap_free_low"
    if sample.memory_pressure is None:
        return "monitor_memory_pressure_unavailable"
    if sample.memory_pressure.lower() == "critical":
        return "memory_pressure_critical"
    return None


class MonitorController:
    """Operational monitor state machine, including grace and freshness."""

    def __init__(
        self,
        *,
        rss_limit_bytes: int,
        b2_swap_used_mb: float,
        interval_seconds: float,
        expected_pid: int,
        grace_seconds: float = UNAVAILABLE_GRACE_SECONDS,
    ):
        self.rss_limit_bytes = rss_limit_bytes
        self.b2_swap_used_mb = b2_swap_used_mb
        self.interval_seconds = interval_seconds
        self.expected_pid = expected_pid
        self.grace_seconds = grace_seconds
        self.max_staleness = max(3.0 * interval_seconds, 5.0)
        self.started = time.monotonic()
        self.last_sample_monotonic: float | None = None
        self.last_complete_monotonic: float | None = None
        self.last_sample_missing = False
        self.unavailable_since: float | None = None
        self.saw_sample = False

    def feed(
        self,
        line: str,
        *,
        now_monotonic: float | None = None,
        now_utc: datetime | None = None,
    ) -> str | None:
        now_mono = time.monotonic() if now_monotonic is None else now_monotonic
        now_utc = datetime.now(timezone.utc) if now_utc is None else now_utc
        sample = parse_monitor_sample(line, expected_pid=self.expected_pid)
        if sample is None:
            return None
        self.saw_sample = True
        self.last_sample_monotonic = now_mono
        try:
            sample_time = datetime.strptime(
                sample.timestamp, "%Y-%m-%dT%H:%M:%SZ"
            ).replace(tzinfo=timezone.utc)
        except ValueError:
            return "monitor_invalid_timestamp"
        if (now_utc - sample_time).total_seconds() > self.max_staleness:
            return "monitor_stale_timestamp"
        missing = (
            sample.rss_bytes is None
            or sample.swap_used_mb is None
            or sample.swap_free_mb is None
            or sample.memory_pressure is None
        )
        self.last_sample_missing = missing
        if missing:
            if self.unavailable_since is None:
                self.unavailable_since = now_mono
                return None
            if now_mono - self.unavailable_since > self.grace_seconds:
                return "monitor_metrics_unavailable"
            return None
        self.unavailable_since = None
        self.last_complete_monotonic = now_mono
        return monitor_violation(
            sample,
            rss_limit_bytes=self.rss_limit_bytes,
            b2_swap_used_mb=self.b2_swap_used_mb,
        )

    def freshness_violation(self, now_monotonic: float | None = None) -> str | None:
        now = time.monotonic() if now_monotonic is None else now_monotonic
        anchor = self.last_complete_monotonic or self.started
        if now - anchor > self.max_staleness:
            return "monitor_stale"
        return None

    def finalize(
        self,
        *,
        returncode: int | None,
        partial_buffer: str,
        now_monotonic: float | None = None,
        ignore_returncode: bool = False,
    ) -> list[str]:
        now = time.monotonic() if now_monotonic is None else now_monotonic
        issues: list[str] = []
        if partial_buffer.strip():
            issues.append("monitor_partial_row")
        if not ignore_returncode and returncode != 0:
            issues.append("monitor_failed")
        if not self.saw_sample:
            issues.append("monitor_no_samples")
        if self.last_complete_monotonic is None:
            issues.append("monitor_no_complete_samples")
        if self.last_sample_missing:
            issues.append("monitor_last_sample_incomplete")
        anchor = self.last_complete_monotonic
        if anchor is not None and now - anchor > self.max_staleness:
            issues.append("monitor_stale")
        return issues


def drain_monitor_lines(
    lines: Iterable[str],
    controller: MonitorController | None,
) -> tuple[list[str], str | None, str | None]:
    reasons: list[str] = []
    if controller is None:
        return reasons, "monitor_failed", None
    for line in lines:
        try:
            reason = controller.feed(line)
        except Exception as exc:
            return reasons, "monitor_final_drain_failed", f"{type(exc).__name__}: {exc}"
        if reason is not None:
            reasons.append(reason)
    return reasons, None, None


def stop_process(
    proc: Any,
    *,
    signal_group: Callable[[int], None],
    remaining_counter: Callable[[], int | None],
    sigint_wait: float = SIGINT_WAIT_SECONDS,
    sigterm_wait: float = SIGTERM_WAIT_SECONDS,
    sigkill_wait: float = SIGKILL_WAIT_SECONDS,
) -> dict[str, Any]:
    result = {
        "sigint_sent": False,
        "sigterm_sent": False,
        "sigkill_sent": False,
        "exited": False,
        "remaining": None,
    }
    if proc.poll() is not None:
        result["exited"] = True
        result["remaining"] = remaining_counter()
        return result
    result["sigint_sent"] = True
    signal_group(signal.SIGINT)
    try:
        proc.wait(timeout=sigint_wait)
        result["exited"] = True
    except subprocess.TimeoutExpired:
        result["sigterm_sent"] = True
        signal_group(signal.SIGTERM)
        try:
            proc.wait(timeout=sigterm_wait)
            result["exited"] = True
        except subprocess.TimeoutExpired:
            result["sigkill_sent"] = True
            signal_group(signal.SIGKILL)
            try:
                proc.wait(timeout=sigkill_wait)
                result["exited"] = True
            except subprocess.TimeoutExpired:
                result["exited"] = proc.poll() is not None
    result["remaining"] = remaining_counter()
    return result


def process_group_members(pgid: int) -> list[int] | None:
    completed = subprocess.run(
        ["/bin/ps", "-A", "-o", "pid=,pgid="],
        capture_output=True,
        text=True,
        check=False,
        env=dict(SYSTEM_ENV),
    )
    if completed.returncode != 0:
        return None
    members: list[int] = []
    for line in completed.stdout.splitlines():
        parts = line.split()
        if len(parts) != 2 or not parts[0].isdigit() or not parts[1].isdigit():
            continue
        pid = int(parts[0])
        if int(parts[1]) == pgid and pid != os.getpid():
            members.append(pid)
    return members


def group_member_count(pgid: int) -> int | None:
    members = process_group_members(pgid)
    return None if members is None else len(members)


def safe_killpg(pgid: int, sig: int) -> None:
    try:
        os.killpg(pgid, sig)
    except ProcessLookupError:
        return


def read_thermal_state(
    *,
    runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> tuple[str, bool | None]:
    completed = _run_command(["/usr/bin/pmset", "-g", "therm"], runner=runner)
    if completed.returncode != 0:
        return "unavailable", None
    limits = [int(value) for value in re.findall(r"CPU_\w+_Limit\s*=\s*(\d+)", completed.stdout)]
    if not limits:
        return "unavailable", None
    if any(limit < 100 for limit in limits):
        return "throttled", True
    return "normal", False


def parse_llama_cli_metrics(text: str) -> dict[str, Any]:
    result: dict[str, Any] = {
        "load_time_s": None,
        "cli_prompt_eval_ms": None,
        "prompt_eval_time_s": None,
        "generation_time_s": None,
        "total_time_s": None,
        "output_tokens_actual": None,
    }

    def number_after(line: str, label: str) -> float | None:
        match = re.search(label + r"\s*=\s*([0-9]+(?:\.[0-9]+)?)", line)
        return float(match.group(1)) if match else None

    load_ms = prompt_ms = eval_ms = total_ms = output_runs = None
    for line in text.splitlines():
        lowered = line.lower()
        if "prompt eval time" in lowered:
            value = number_after(line, "prompt eval time")
            if value is not None:
                prompt_ms = value
        elif "eval time" in lowered:
            value = number_after(line, "eval time")
            if value is not None:
                eval_ms = value
            runs = re.search(
                r"eval time\s*=\s*[0-9.]+\s*ms\s*/\s*(\d+)\s+runs?",
                line,
            )
            if runs:
                output_runs = int(runs.group(1))
        elif "load time" in lowered:
            value = number_after(line, "load time")
            if value is not None:
                load_ms = value
        elif "total time" in lowered:
            value = number_after(line, "total time")
            if value is not None:
                total_ms = value
    if load_ms is not None:
        result["load_time_s"] = round(load_ms / 1000.0, 6)
    if prompt_ms is not None:
        result["cli_prompt_eval_ms"] = round(prompt_ms, 3)
        result["prompt_eval_time_s"] = round(prompt_ms / 1000.0, 6)
    if eval_ms is not None:
        result["generation_time_s"] = round(eval_ms / 1000.0, 6)
    if total_ms is not None:
        result["total_time_s"] = round(total_ms / 1000.0, 6)
    result["output_tokens_actual"] = output_runs
    return result


def _model_metadata(model: dict[str, Any]) -> dict[str, Any]:
    return {
        "model_id": model.get("model_id"),
        "model_revision": model.get("revision"),
        "model_quantization": model.get("quantization"),
    }


def _runtime_metadata(config: dict[str, Any]) -> dict[str, Any]:
    runtime = config.get("runtime", {})
    return {
        "runtime_name": runtime.get("primary"),
        "runtime_version": runtime.get("version"),
        "runtime_build": runtime.get("build"),
        "runtime_commit": runtime.get("commit"),
    }


def make_not_run_result(
    *,
    run_id: str,
    experiment_type: str,
    stop_reason: str,
    run_kind: str | None = None,
    model: dict[str, Any] | None = None,
    config: dict[str, Any] | None = None,
    prompt_id: str | None = None,
    prompt_sha256: str | None = None,
    context_size: int | None = None,
    prompt_tokens_actual: int | None = None,
    output_tokens_target: int | None = None,
    reserve_tokens: int | None = None,
    notes: str | None = None,
) -> dict[str, Any]:
    result = empty_result()
    result.update(
        {
            "run_id": run_id,
            "experiment_type": experiment_type,
            "run_kind": run_kind,
            "status": "NOT RUN",
            "experiment_status": "not_run",
            "stop_reason": stop_reason,
            "requires_reboot": False,
            "next_runs_blocked_reason": None,
            "prompt_id": prompt_id,
            "prompt_sha256": prompt_sha256,
            "context_size": context_size,
            "prompt_tokens_actual": prompt_tokens_actual,
            "output_tokens_target": output_tokens_target,
            "reserve_tokens": reserve_tokens,
            "context_overflow_risk": True,
            "b2_id": None,
            "b3_id": None,
            "b3_status": None,
            "b3_restored": None,
            "comparison_valid": False,
            "comparison_reason": "not_run",
            "notes": notes or stop_reason,
        }
    )
    if model is not None:
        result.update(_model_metadata(model))
    if config is not None:
        result.update(_runtime_metadata(config))
    return result


def read_jsonl_rows(path: str | Path) -> list[dict[str, Any]]:
    jsonl_path = Path(path)
    if not jsonl_path.is_file():
        return []
    rows: list[dict[str, Any]] = []
    for line in jsonl_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        parsed = json.loads(line)
        if not isinstance(parsed, dict):
            raise ValueError("jsonl_row_not_object")
        rows.append(parsed)
    return rows


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + f".tmp.{os.getpid()}.{secrets.token_hex(4)}")
    with temp.open("w", encoding="utf-8") as handle:
        handle.write(text)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temp, path)


def _safe_out_base(out_dir: str | Path) -> Path:
    base = Path(out_dir)
    base.mkdir(parents=True, exist_ok=True)
    try:
        resolved = base.resolve(strict=True)
        info = os.stat(resolved, follow_symlinks=False)
    except OSError as exc:
        raise PreflightError("out_dir_invalid") from exc
    if not stat.S_ISDIR(info.st_mode) or base.is_symlink():
        raise PreflightError("out_dir_not_real_directory")
    return resolved


def _safe_run_dir(out_dir: str | Path, run_id: str) -> tuple[Path, int]:
    try:
        validate_run_id(run_id)
    except ValueError as exc:
        raise PreflightError(str(exc)) from exc
    base = _safe_out_base(out_dir)
    run_dir = base / run_id
    if run_dir.parent != base:
        raise PreflightError("run_dir_parent_escape")
    if run_dir.exists() or run_dir.is_symlink():
        try:
            info = os.lstat(run_dir)
        except OSError as exc:
            raise PreflightError("run_dir_unreadable") from exc
        if not stat.S_ISDIR(info.st_mode):
            raise PreflightError("run_dir_not_directory")
    else:
        try:
            os.mkdir(run_dir, 0o700)
        except FileExistsError:
            pass
        except OSError as exc:
            raise PreflightError("run_dir_create_failed") from exc
    flags = os.O_RDONLY
    if hasattr(os, "O_DIRECTORY"):
        flags |= os.O_DIRECTORY
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        dir_fd = os.open(run_dir, flags)
    except OSError as exc:
        raise PreflightError("run_dir_open_failed") from exc
    try:
        opened = os.fstat(dir_fd)
        current = os.stat(run_dir, follow_symlinks=False)
        if (
            not stat.S_ISDIR(opened.st_mode)
            or (opened.st_dev, opened.st_ino) != (current.st_dev, current.st_ino)
        ):
            raise PreflightError("run_dir_changed")
        return run_dir, dir_fd
    except Exception:
        os.close(dir_fd)
        raise


def _write_new_file_at(dir_fd: int, name: str, text: str) -> None:
    if "/" in name or name in {"", ".", ".."}:
        raise PreflightError("unsafe_output_name")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        fd = os.open(name, flags, 0o600, dir_fd=dir_fd)
    except FileExistsError as exc:
        raise PreflightError(f"output_exists:{name}") from exc
    except OSError as exc:
        raise PreflightError(f"output_open_failed:{name}") from exc
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            fd = -1
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
    finally:
        if fd >= 0:
            os.close(fd)


def write_result(
    *,
    out_dir: str | Path,
    run_id: str,
    result: dict[str, Any],
) -> Path:
    base = _safe_out_base(out_dir)
    try:
        validate_run_id(run_id)
    except ValueError as exc:
        raise PreflightError(str(exc)) from exc
    if result.get("run_id") != run_id:
        raise PreflightError("result_run_id_mismatch")
    run_dir, dir_fd = _safe_run_dir(base, run_id)
    try:
        result_path = run_dir / "result.json"
        try:
            os.stat("result.json", dir_fd=dir_fd, follow_symlinks=False)
        except FileNotFoundError:
            pass
        except OSError as exc:
            raise PreflightError("result_path_unreadable") from exc
        else:
            raise PreflightError(f"result_exists:{run_id}")
        # Publish the individual result file first, then append the JSONL row
        # that Gate/summary consume.  A failure before the append leaves no
        # success row; a failure after it leaves a sealed row, but never an
        # unsealed success.  The two files are still not one atomic transaction.
        _write_new_file_at(
            dir_fd,
            "result.json",
            json.dumps(result, ensure_ascii=False, indent=2) + "\n",
        )
        append_jsonl(base / "runs.jsonl", result)
        return result_path
    finally:
        os.close(dir_fd)


def write_emergency_result(
    *,
    out_dir: str | Path,
    run_id: str,
    payload: Mapping[str, Any],
) -> Path:
    base = _safe_out_base(out_dir)
    try:
        validate_run_id(run_id)
    except ValueError as exc:
        raise PreflightError(str(exc)) from exc
    run_dir, dir_fd = _safe_run_dir(base, run_id)
    try:
        for _ in range(5):
            name = "EMERGENCY.json"
            try:
                os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
            except FileNotFoundError:
                pass
            else:
                name = f"EMERGENCY_{time.time_ns()}.json"
            try:
                _write_new_file_at(
                    dir_fd,
                    name,
                    json.dumps(dict(payload), ensure_ascii=False, indent=2) + "\n",
                )
                return run_dir / name
            except PreflightError as exc:
                if "output_exists" not in str(exc):
                    raise
        raise PreflightError("emergency_name_exhausted")
    finally:
        os.close(dir_fd)


def safe_call(
    label: str,
    func: Callable[[], Any],
    *,
    default: Any,
    diagnostics: list[str],
) -> Any:
    try:
        return func()
    except Exception as exc:
        diagnostics.append(f"{label}:{type(exc).__name__}:{exc}")
        return default


def monitor_blocks_success(
    monitor_issues: Sequence[str],
    monitor_sample_reasons: Sequence[str],
) -> bool:
    return bool(monitor_issues) or bool(monitor_sample_reasons)


def cleanup_is_confirmed(
    proc_stop: Mapping[str, Any] | None,
    monitor_stop: Mapping[str, Any] | None,
) -> bool:
    return (
        proc_stop is not None
        and proc_stop.get("exited") is True
        and proc_stop.get("remaining") == 0
        and monitor_stop is not None
        and monitor_stop.get("exited") is True
        and monitor_stop.get("remaining") == 0
    )


def result_requires_state_block(result: Mapping[str, Any]) -> bool:
    return bool(
        result.get("requires_reboot")
        or result.get("next_runs_blocked_reason")
    )


def write_block_state_safely(
    state_dir: str | Path,
    *,
    boot_id: str,
    run_id: str,
    reason: str,
    diagnostics: list[str],
) -> None:
    try:
        write_block_state(
            state_dir,
            boot_id=boot_id,
            run_id=run_id,
            reason=reason,
        )
    except Exception as exc:
        diagnostics.append(f"write_block_state:{type(exc).__name__}:{exc}")
        try:
            write_emergency_block(state_dir, reason=reason, boot_id=boot_id)
        except Exception as emergency_exc:
            diagnostics.append(
                f"write_emergency_block:{type(emergency_exc).__name__}:{emergency_exc}"
            )


def _positive_int_arg(value: str) -> int:
    try:
        parsed = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be integer") from exc
    if parsed <= 0:
        raise argparse.ArgumentTypeError("must be positive")
    return parsed


def _nonnegative_int_arg(value: str) -> int:
    try:
        parsed = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be integer") from exc
    if parsed < 0:
        raise argparse.ArgumentTypeError("must be non-negative")
    return parsed


def _interval_arg(value: str) -> float:
    try:
        parsed = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be number") from exc
    if not math.isfinite(parsed) or parsed < MIN_MONITOR_INTERVAL or parsed > MAX_MONITOR_INTERVAL:
        raise argparse.ArgumentTypeError(
            f"interval must be between {MIN_MONITOR_INTERVAL} and {MAX_MONITOR_INTERVAL}"
        )
    return parsed


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Guarded Day26 llama-cli runner")
    parser.add_argument("--allow-model-run", action="store_true")
    parser.add_argument("--role", choices=("A", "B"), required=True)
    parser.add_argument("--tokenizer", required=True)
    parser.add_argument("--tokenizer-manifest", required=True)
    parser.add_argument("--model-dir", required=True)
    parser.add_argument("--prompt", required=True)
    parser.add_argument("--prompt-id", default="manual")
    parser.add_argument("--run-id", required=True, choices=ALLOWED_RUN_IDS)
    parser.add_argument("--run-kind", default="short")
    parser.add_argument("--context-size", type=_positive_int_arg, required=True)
    parser.add_argument("--output-tokens", type=_positive_int_arg, required=True)
    parser.add_argument("--reserve-tokens", type=_nonnegative_int_arg, required=True)
    parser.add_argument("--b1", required=True)
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--threads", type=_positive_int_arg, default=4)
    parser.add_argument("--batch-size", type=_positive_int_arg, default=512)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--temperature", type=float, default=0.0)
    parser.add_argument("--top-p", type=float, default=1.0)
    parser.add_argument("--monitor-interval", type=_interval_arg, default=0.5)
    parser.add_argument("--recovery-wait", type=float, default=5.0)
    parser.add_argument(
        "--unresponsive-seconds",
        type=float,
        default=MAX_UNRESPONSIVE_SECONDS,
    )
    return parser


def _not_run(
    *,
    args: argparse.Namespace,
    reason: str,
    config: dict[str, Any] | None,
    model: dict[str, Any] | None,
    prompt_sha256: str | None = None,
) -> dict[str, Any]:
    return make_not_run_result(
        run_id=args.run_id,
        experiment_type="cli",
        run_kind=args.run_kind,
        stop_reason=reason,
        model=model,
        config=config,
        prompt_id=args.prompt_id,
        prompt_sha256=prompt_sha256,
        context_size=args.context_size,
        output_tokens_target=args.output_tokens,
        reserve_tokens=args.reserve_tokens,
        notes=reason,
    )


def _write_result_safely(
    *,
    args: argparse.Namespace,
    result: dict[str, Any],
    diagnostics: list[str],
) -> bool:
    try:
        write_result(out_dir=args.out_dir, run_id=args.run_id, result=result)
        return True
    except Exception as exc:
        diagnostics.append(f"write_result:{type(exc).__name__}:{exc}")
        try:
            write_emergency_result(
                out_dir=args.out_dir,
                run_id=args.run_id,
                payload={
                    "schema_version": "day26-emergency-result-v1",
                    "run_id": args.run_id,
                    "reason": result.get("stop_reason") or "write_result_failed",
                    "diagnostics": diagnostics,
                    "result": result,
                },
            )
        except Exception as emergency_exc:
            diagnostics.append(
                f"write_emergency_result:{type(emergency_exc).__name__}:{emergency_exc}"
            )
        return False


def _seal_and_publish_result(
    *,
    args: argparse.Namespace,
    result: dict[str, Any],
    deps: RunDependencies,
    boot_id: str,
    diagnostics: list[str],
) -> tuple[bool, bool]:
    """Seal first, then publish.  Returns (sealed, result_written)."""
    try:
        seal_run(
            deps.state_dir,
            run_id=args.run_id,
            boot_id=boot_id,
            result_sha256=row_fingerprint(result),
            status=result["status"],
            experiment_status=result["experiment_status"],
        )
    except Exception as exc:
        diagnostics.append(f"seal_run:{type(exc).__name__}:{exc}")
        result["requires_reboot"] = True
        result["notes"] = ";".join(
            [item for item in [result.get("notes"), *diagnostics] if item]
        )
        write_block_state_safely(
            deps.state_dir,
            boot_id=boot_id,
            run_id=args.run_id,
            reason="registry_seal_failed",
            diagnostics=diagnostics,
        )
        try:
            write_emergency_result(
                out_dir=args.out_dir,
                run_id=args.run_id,
                payload={
                    "schema_version": "day26-emergency-result-v1",
                    "run_id": args.run_id,
                    "reason": "registry_seal_failed",
                    "diagnostics": diagnostics,
                },
            )
        except Exception as emergency_exc:
            diagnostics.append(
                f"registry_seal_emergency:"
                f"{type(emergency_exc).__name__}:{emergency_exc}"
            )
        return False, False
    result_written = _write_result_safely(
        args=args,
        result=result,
        diagnostics=diagnostics,
    )
    return True, result_written


def _run_experiment_locked(
    args: argparse.Namespace,
    deps: RunDependencies,
) -> dict[str, Any]:
    config: dict[str, Any] | None = None
    model: dict[str, Any] | None = None
    prompt_path = Path(args.prompt)
    prompt_sha256 = sha256_file(prompt_path) if prompt_path.is_file() else None
    diagnostics: list[str] = []
    artifact_paths: list[Path] = []
    artifact_before: dict[str, FileIdentity] = {}

    try:
        verify_production_dependencies(deps)
        config = load_config(deps.config_path)
        model = find_model(config, args.role)
        if not prompt_path.is_file():
            raise PreflightError("prompt_missing")
        spec = RUN_SPECS.get(args.run_id)
        if spec is None:
            raise PreflightError("untrusted_run_id")
        if args.run_kind != spec["run_kind"]:
            raise PreflightError("run_kind_mismatch")
        if args.prompt_id != spec["prompt_id"]:
            raise PreflightError("prompt_id_mismatch")
        if prompt_sha256 != spec["prompt_sha256"]:
            raise PreflightError("prompt_sha256_mismatch")
        boot_id = read_boot_id()
        block = block_state_error(deps.state_dir, boot_id=boot_id)
        if block:
            raise PreflightError(block)
        files = verify_model_files(model, args.model_dir)
        runtime_sha = TRUSTED_RUNTIME_BINARY_SHA256
        verify_runtime_binary(deps.runtime_binary, expected_sha256=runtime_sha)
        artifact_paths = [
            *files.paths,
            deps.runtime_binary,
            Path(args.tokenizer),
            deps.monitor_script,
            Path(args.tokenizer_manifest),
            prompt_path,
            Path(args.b1),
        ]
        artifact_before = {str(path): file_identity(path) for path in artifact_paths}
        b1 = load_b1_snapshot(args.b1, boot_id=boot_id)
        swap_before = read_swap()
        if swap_before.used_mb - float(b1["swap_used_mb"]) > B2_TO_B1_MAX_SWAP_MB:
            raise PreflightError("b2_swap_delta_exceeded")
        verify_manifest(
            args.tokenizer_manifest,
            model_cfg=model,
            model_file_hashes=files.hashes,
            tokenizer_binary=args.tokenizer,
        )
        prompt_tokens = count_prompt_tokens(
            tokenizer_binary=args.tokenizer,
            model_file=files.primary_path,
            prompt_file=prompt_path,
            trusted_binary_sha256=TRUSTED_TOKENIZER_BINARY_SHA256,
            expected_model_sha256=files.hashes[0],
        )
        context_check = check_context(
            prompt_tokens_actual=prompt_tokens,
            output_tokens_target=args.output_tokens,
            reserve_tokens=args.reserve_tokens,
            context_size=args.context_size,
        )
        if not context_check["fits"]:
            raise PreflightError("context_overflow_prevented")
        identity_errors = artifact_identity_errors(
            artifact_before,
            paths_to_check=artifact_paths,
        )
        if identity_errors:
            raise PreflightError("artifact_changed_during_preflight")
        try:
            existing_rows = read_jsonl_rows(Path(args.out_dir) / "runs.jsonl")
        except (OSError, ValueError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise PreflightError("existing_results_corrupted") from exc
        registry_rows = read_registry(deps.state_dir)
        previous_error = _context_prerequisite_error(
            existing_rows,
            role=args.role,
            run_id=args.run_id,
            context_size=args.context_size,
            model_id=model.get("model_id"),
            boot_id=boot_id,
            prompt_id=args.prompt_id,
            experiment_type="cli",
            run_kind=args.run_kind,
            registry_rows=registry_rows,
            verify_publication=True,
        )
        if previous_error:
            raise PreflightError(previous_error)
        register_run(
            deps.state_dir,
            run_id=args.run_id,
            boot_id=boot_id,
            role=args.role,
            model_id=model.get("model_id"),
            model_revision=model.get("revision"),
            model_quantization=model.get("quantization"),
            context_size=args.context_size,
            prompt_id=args.prompt_id,
            prompt_sha256=prompt_sha256 or "",
            experiment_type="cli",
            run_kind=args.run_kind,
        )
        b2 = capture_snapshot(
            run_id=args.run_id,
            kind="b2",
            boot_id=boot_id,
            swap=swap_before,
        )
    except (PreflightError, TokenizerError, StateError, OSError) as exc:
        reason = getattr(exc, "reason", str(exc))
        result = _not_run(
            args=args,
            reason=reason,
            config=config,
            model=model,
            prompt_sha256=prompt_sha256,
        )
        _write_result_safely(args=args, result=result, diagnostics=diagnostics)
        return result

    rss_limit = A_RSS_LIMIT_BYTES if args.role == "A" else B_RSS_LIMIT_BYTES
    try:
        out_base = _safe_out_base(args.out_dir)
        validate_run_id(args.run_id)
        candidate = out_base / args.run_id
        if candidate.exists() or candidate.is_symlink():
            raise FileExistsError(args.run_id)
        run_dir, run_dir_fd = _safe_run_dir(out_base, args.run_id)
        os.close(run_dir_fd)
    except FileExistsError:
        result = _not_run(
            args=args,
            reason=f"run_dir_exists:{args.run_id}",
            config=config,
            model=model,
            prompt_sha256=prompt_sha256,
        )
        _write_result_safely(args=args, result=result, diagnostics=diagnostics)
        return result
    except PreflightError as exc:
        result = _not_run(
            args=args,
            reason=exc.reason,
            config=config,
            model=model,
            prompt_sha256=prompt_sha256,
        )
        _write_result_safely(args=args, result=result, diagnostics=diagnostics)
        return result
    stdout_path = run_dir / "llama-cli.log"
    monitor_csv = run_dir / "monitor.csv"
    monitor_log = run_dir / "monitor.log"
    time_output = run_dir / "time.txt"

    identity_errors = artifact_identity_errors(
        artifact_before,
        paths_to_check=artifact_paths,
    )
    if identity_errors:
        result = _not_run(
            args=args,
            reason="artifact_changed_before_start",
            config=config,
            model=model,
            prompt_sha256=prompt_sha256,
        )
        _write_result_safely(args=args, result=result, diagnostics=diagnostics)
        return result
    try:
        write_run_in_progress(
            deps.state_dir,
            run_id=args.run_id,
            boot_id=boot_id,
            supervisor_pid=os.getpid(),
            child_pid=None,
            child_pgid=None,
        )
    except Exception as exc:
        diagnostics.append(f"write_run_in_progress:{type(exc).__name__}:{exc}")
        result = _not_run(
            args=args,
            reason="run_progress_write_failed",
            config=config,
            model=model,
            prompt_sha256=prompt_sha256,
        )
        _write_result_safely(args=args, result=result, diagnostics=diagnostics)
        return result

    llama_command = [
        str(deps.time_bin),
        "-l",
        "-o",
        str(time_output),
        str(deps.runtime_binary),
        "-m",
        str(files.primary_path),
        "-f",
        str(prompt_path),
        "-n",
        str(args.output_tokens),
        "-c",
        str(args.context_size),
        "-t",
        str(args.threads),
        "-b",
        str(args.batch_size),
        "--seed",
        str(args.seed),
        "--temp",
        str(args.temperature),
        "--top-p",
        str(args.top_p),
        "--no-display-prompt",
        "-no-cnv",
    ]
    stop_request: dict[str, str | None] = {"reason": None}

    def handle_signal(signum: int, _frame: Any) -> None:
        if stop_request["reason"] is None:
            stop_request["reason"] = (
                "signal_sigint" if signum == signal.SIGINT else "signal_sigterm"
            )

    previous_handlers = {
        signal.SIGINT: signal.signal(signal.SIGINT, handle_signal),
        signal.SIGTERM: signal.signal(signal.SIGTERM, handle_signal),
    }
    run_started_at = utc_timestamp()
    proc: subprocess.Popen[Any] | None = None
    monitor_proc: subprocess.Popen[Any] | None = None
    proc_pgid: int | None = None
    monitor_pgid: int | None = None
    monitor_stopped_by_us = False
    expected_identity = ""
    stop_reason: str | None = None
    monitor_issues: list[str] = []
    monitor_violations: list[str] = []
    exit_code: int | None = None
    proc_stop: dict[str, Any] | None = None
    monitor_stop: dict[str, Any] | None = None
    controller: MonitorController | None = None
    monitor_offset = 0
    monitor_buffer = ""
    monitor_sample_reasons: list[str] = []
    runner_error: str | None = None
    try:
        with stdout_path.open("wb") as stdout_handle:
            proc = subprocess.Popen(
                llama_command,
                stdout=stdout_handle,
                stderr=subprocess.STDOUT,
                env=dict(LLAMA_ENV),
                start_new_session=True,
            )
            proc_pgid = os.getpgid(proc.pid)
            expected_identity = process_identity(proc.pid)
            write_run_in_progress(
                deps.state_dir,
                run_id=args.run_id,
                boot_id=boot_id,
                supervisor_pid=os.getpid(),
                child_pid=proc.pid,
                child_pgid=proc_pgid,
            )
            with monitor_log.open("wb") as monitor_handle:
                monitor_proc = subprocess.Popen(
                    [
                        str(deps.monitor_script),
                        str(proc.pid),
                        str(args.monitor_interval),
                        str(monitor_csv),
                        expected_identity,
                    ],
                    stdout=monitor_handle,
                    stderr=subprocess.STDOUT,
                    env=dict(MONITOR_ENV),
                    start_new_session=True,
                )
                monitor_pgid = os.getpgid(monitor_proc.pid)
            controller = MonitorController(
                rss_limit_bytes=rss_limit,
                b2_swap_used_mb=float(b2["swap_used_mb"]),
                interval_seconds=args.monitor_interval,
                expected_pid=proc.pid,
            )
            last_output_size = 0
            last_output_change = time.monotonic()
            while True:
                if stop_request["reason"] is not None:
                    stop_reason = stop_request["reason"]
                    break
                if proc.poll() is not None:
                    exit_code = proc.returncode
                    stop_reason = "completed" if exit_code == 0 else f"exit_{exit_code}"
                    break
                if monitor_proc.poll() is not None:
                    monitor_sample_reasons.append("monitor_failed")
                    stop_reason = "monitor_failed"
                    break
                if monitor_csv.is_file():
                    try:
                        with monitor_csv.open("r", encoding="utf-8") as handle:
                            handle.seek(monitor_offset)
                            chunk = handle.read()
                            monitor_offset = handle.tell()
                    except UnicodeDecodeError as exc:
                        diagnostics.append(
                            f"monitor_read:UnicodeDecodeError:{exc}"
                        )
                        monitor_sample_reasons.append("monitor_invalid_utf8")
                        stop_reason = "monitor_invalid_utf8"
                        break
                    except OSError as exc:
                        diagnostics.append(
                            f"monitor_read:{type(exc).__name__}:{exc}"
                        )
                        monitor_sample_reasons.append("monitor_read_failed")
                        stop_reason = "monitor_read_failed"
                        break
                    chunk = monitor_buffer + chunk
                    lines = chunk.split("\n")
                    monitor_buffer = lines.pop()
                    for line in lines:
                        try:
                            reason = controller.feed(line)
                        except Exception as exc:
                            diagnostics.append(
                                f"monitor_feed:{type(exc).__name__}:{exc}"
                            )
                            monitor_sample_reasons.append("monitor_invalid_row")
                            stop_reason = "monitor_invalid_row"
                            break
                        if reason is not None:
                            monitor_sample_reasons.append(reason)
                            stop_reason = reason
                            break
                    if stop_reason is not None:
                        break
                fresh = controller.freshness_violation()
                if fresh is not None:
                    monitor_sample_reasons.append(fresh)
                    stop_reason = fresh
                    break
                current_size = stdout_path.stat().st_size
                if current_size != last_output_size:
                    last_output_size = current_size
                    last_output_change = time.monotonic()
                elif time.monotonic() - last_output_change > args.unresponsive_seconds:
                    stop_reason = "unresponsive_timeout"
                    break
                time.sleep(0.2)
    except Exception as exc:
        runner_error = f"{type(exc).__name__}: {exc}"
        if stop_reason is None:
            stop_reason = "runner_error"
    finally:
        if proc is not None:
            if proc_pgid is None:
                try:
                    proc_pgid = os.getpgid(proc.pid)
                except ProcessLookupError:
                    proc_pgid = None
            try:
                proc_stop = stop_process(
                    proc,
                    signal_group=(
                        (lambda sig, group=proc_pgid: safe_killpg(group, sig))
                        if proc_pgid is not None
                        else (lambda sig: None)
                    ),
                    remaining_counter=(
                        (lambda group=proc_pgid: group_member_count(group))
                        if proc_pgid is not None
                        else (lambda: 0)
                    ),
                )
            except Exception as exc:
                diagnostics.append(f"stop_llama_process:{type(exc).__name__}:{exc}")
                proc_stop = {"exited": False, "remaining": None}
        if monitor_proc is not None:
            # If llama-cli ended normally, give the monitor a chance to notice
            # the missing PID and finish by itself before we stop it.
            if (
                monitor_proc.poll() is None
                and proc is not None
                and proc.poll() is not None
                and stop_reason == "completed"
            ):
                try:
                    monitor_proc.wait(timeout=MONITOR_WAIT_SECONDS)
                except subprocess.TimeoutExpired:
                    monitor_stopped_by_us = True
            if monitor_proc.poll() is None:
                monitor_stopped_by_us = True
            if monitor_pgid is None:
                try:
                    monitor_pgid = os.getpgid(monitor_proc.pid)
                except ProcessLookupError:
                    monitor_pgid = None
            try:
                monitor_stop = stop_process(
                    monitor_proc,
                    signal_group=(
                        (lambda sig, group=monitor_pgid: safe_killpg(group, sig))
                        if monitor_pgid is not None
                        else (lambda sig: None)
                    ),
                    remaining_counter=(
                        (lambda group=monitor_pgid: group_member_count(group))
                        if monitor_pgid is not None
                        else (lambda: 0)
                    ),
                    sigint_wait=1.0,
                    sigterm_wait=2.0,
                )
            except Exception as exc:
                diagnostics.append(f"stop_monitor_process:{type(exc).__name__}:{exc}")
                monitor_stop = {"exited": False, "remaining": None}
        for signum, handler in previous_handlers.items():
            signal.signal(signum, handler)

    if proc is None:
        try:
            clear_run_in_progress(deps.state_dir, run_id=args.run_id)
        except Exception as exc:
            diagnostics.append(f"clear_run_in_progress:{type(exc).__name__}:{exc}")
        result = _not_run(
            args=args,
            reason=f"runner_error_before_start:{runner_error or 'unknown'}",
            config=config,
            model=model,
            prompt_sha256=prompt_sha256,
        )
        _write_result_safely(args=args, result=result, diagnostics=diagnostics)
        return result
    if monitor_proc is None or controller is None:
        monitor_issues.append("monitor_failed")

    # Final monitor drain after the process and monitor have been stopped.
    final_reasons: list[str] = []
    final_error: str | None = None
    final_detail: str | None = None
    try:
        if monitor_csv.is_file():
            with monitor_csv.open("r", encoding="utf-8") as handle:
                handle.seek(monitor_offset)
                chunk = handle.read()
                monitor_offset = handle.tell()
            chunk = monitor_buffer + chunk
            lines = chunk.split("\n")
            monitor_buffer = lines.pop()
            final_reasons, final_error, final_detail = drain_monitor_lines(
                lines,
                controller,
            )
            monitor_sample_reasons.extend(final_reasons)
    except UnicodeDecodeError as exc:
        monitor_issues.append("monitor_invalid_utf8")
        diagnostics.append(f"monitor_final_read:UnicodeDecodeError:{exc}")
    except OSError as exc:
        monitor_issues.append(f"monitor_read_failed:{type(exc).__name__}")
        diagnostics.append(f"monitor_final_read:{type(exc).__name__}:{exc}")
    if final_error is not None:
        monitor_issues.append(final_error)
        if final_detail:
            diagnostics.append(f"monitor_final_drain:{final_detail}")

    ignore_monitor_returncode = monitor_stopped_by_us and stop_reason not in {
        None,
        "completed",
    }
    try:
        finalize_issues = (
            controller.finalize(
                returncode=monitor_proc.returncode if monitor_proc is not None else None,
                partial_buffer=monitor_buffer,
                ignore_returncode=ignore_monitor_returncode,
            )
            if controller is not None
            else ["monitor_failed"]
        )
    except Exception as exc:
        finalize_issues = ["monitor_finalize_failed"]
        diagnostics.append(f"monitor_finalize:{type(exc).__name__}:{exc}")
    monitor_issues.extend(finalize_issues)
    monitor_violations.extend(
        reason for reason in monitor_sample_reasons if reason
    )
    if monitor_issues and stop_reason in {None, "completed"}:
        stop_reason = monitor_issues[0]
    if monitor_sample_reasons and stop_reason in {None, "completed"}:
        stop_reason = monitor_sample_reasons[0]

    cleanup_confirmed = cleanup_is_confirmed(proc_stop, monitor_stop)
    cleanup_unconfirmed = not cleanup_confirmed
    artifact_after_errors = artifact_identity_errors(
        artifact_before,
        paths_to_check=artifact_paths,
    )
    artifact_changed = bool(artifact_after_errors)
    diagnostics.extend(artifact_after_errors)

    run_finished_at = utc_timestamp()
    time_text = safe_call(
        "read_time_output",
        lambda: time_output.read_text(encoding="utf-8"),
        default="",
        diagnostics=diagnostics,
    )
    rss_peak = read_time_l_peak_rss(time_text)
    log_text = safe_call(
        "read_cli_log",
        lambda: stdout_path.read_text(encoding="utf-8", errors="replace"),
        default="",
        diagnostics=diagnostics,
    )
    metrics = parse_llama_cli_metrics(log_text)
    thermal_state, thermal_throttled = safe_call(
        "read_thermal_state",
        read_thermal_state,
        default=("unavailable", None),
        diagnostics=diagnostics,
    )

    b3: dict[str, Any] | None = None
    b3_swap: SwapReading | None = None
    b3_pressure = "unavailable"
    if cleanup_confirmed:
        swap_after_stop = safe_call(
            "read_swap_after_stop",
            read_swap,
            default=None,
            diagnostics=diagnostics,
        )
        time.sleep(max(0.0, args.recovery_wait))
        b3_swap = safe_call(
            "read_b3_swap",
            read_swap,
            default=None,
            diagnostics=diagnostics,
        )
        b3_pressure = safe_call(
            "read_b3_pressure",
            read_memory_pressure,
            default="unavailable",
            diagnostics=diagnostics,
        )
        if b3_swap is not None:
            try:
                b3 = capture_snapshot(
                    run_id=args.run_id,
                    kind="b3",
                    boot_id=boot_id,
                    swap=b3_swap,
                    memory_pressure=b3_pressure,
                )
            except Exception as exc:
                diagnostics.append(f"capture_b3:{type(exc).__name__}:{exc}")
        swap_growth_after_stop = (
            max(0.0, round(b3_swap.used_mb - swap_after_stop.used_mb, 6))
            if b3_swap is not None and swap_after_stop is not None
            else None
        )
    else:
        swap_growth_after_stop = None

    remaining = proc_stop.get("remaining") if proc_stop else None
    b3_result = evaluate_b3(
        b2_swap_used_mb=float(b2["swap_used_mb"]),
        b3_swap_used_mb=None if b3 is None else float(b3["swap_used_mb"]),
        swap_free_mb=None if b3_swap is None else b3_swap.free_mb,
        memory_pressure_ok=(
            b3 is not None
            and b3_pressure in {"normal", "ok", "green", "fair"}
        ),
        memory_pressure_critical=b3_pressure == "critical",
        llm_processes_remaining=remaining,
        swap_growth_after_stop_mb=swap_growth_after_stop,
        unavailable=b3 is None,
    )
    if b3 is None:
        b3 = {
            "snapshot_id": None,
            "timestamp": run_finished_at,
            "swap_used_mb": None,
            "swap_free_mb": None,
            "memory_pressure": "unavailable",
        }

    limit_reasons = {
        "rss_limit_exceeded",
        "swap_growth_exceeded",
        "swap_free_low",
        "memory_pressure_critical",
    }
    monitor_problem = monitor_blocks_success(monitor_issues, monitor_sample_reasons)
    signal_reasons = {"signal_sigint", "signal_sigterm"}
    metrics_complete = (
        metrics["load_time_s"] is not None
        and metrics["cli_prompt_eval_ms"] is not None
        and metrics["prompt_eval_time_s"] is not None
        and metrics["prompt_eval_time_s"] > 0
        and metrics["generation_time_s"] is not None
        and metrics["generation_time_s"] > 0
        and metrics["total_time_s"] is not None
        and metrics["total_time_s"] > 0
        and metrics["output_tokens_actual"] is not None
        and metrics["output_tokens_actual"] > 0
    )
    peak_limit_exceeded = rss_peak is not None and rss_peak >= rss_limit
    if peak_limit_exceeded:
        status = "aborted"
        experiment_status = "failed_limit_exceeded"
        stop_reason = "rss_peak_limit_exceeded"
        requires_reboot = True
    elif stop_reason == "completed" and exit_code == 0 and rss_peak is not None:
        if cleanup_unconfirmed:
            status = "aborted"
            experiment_status = "failed_aborted"
            stop_reason = "cleanup_unconfirmed"
            requires_reboot = True
        elif artifact_changed:
            status = "aborted"
            experiment_status = "failed_aborted"
            stop_reason = "artifact_changed_during_run"
            requires_reboot = True
        elif monitor_problem:
            status = "aborted"
            experiment_status = "failed_aborted"
            stop_reason = stop_reason or "monitor_failed"
            requires_reboot = True
        elif thermal_state == "unavailable":
            status = "aborted"
            experiment_status = "failed_aborted"
            stop_reason = "thermal_state_unavailable"
            requires_reboot = False
        elif thermal_throttled:
            status = "aborted"
            experiment_status = "failed_aborted"
            stop_reason = "thermal_throttled"
            requires_reboot = False
        elif not metrics_complete:
            status = "aborted"
            experiment_status = "failed_aborted"
            stop_reason = "metrics_incomplete"
            requires_reboot = False
        elif not b3_result["b3_restored"]:
            status = "aborted"
            experiment_status = "failed_aborted"
            stop_reason = "b3_not_restored"
            requires_reboot = True
        else:
            status = "completed"
            experiment_status = "success"
            stop_reason = None
            requires_reboot = False
    elif rss_peak is None:
        status = "aborted"
        experiment_status = "failed_rss_unconfirmed"
        stop_reason = "rss_peak_unconfirmed"
        requires_reboot = True
    elif stop_reason in limit_reasons:
        status = "aborted"
        experiment_status = "failed_limit_exceeded"
        requires_reboot = True
    elif stop_reason in signal_reasons or monitor_problem:
        status = "aborted"
        experiment_status = "failed_aborted"
        requires_reboot = True
    elif cleanup_unconfirmed:
        status = "aborted"
        experiment_status = "failed_aborted"
        stop_reason = "cleanup_unconfirmed"
        requires_reboot = True
    elif stop_reason == "completed" and exit_code == 0:
        status = "aborted"
        experiment_status = "failed_aborted"
        stop_reason = "metrics_incomplete"
        requires_reboot = False
    else:
        status = "aborted"
        experiment_status = "failed_aborted"
        requires_reboot = False

    if cleanup_unconfirmed or (
        remaining is not None and remaining != 0
    ) or artifact_changed:
        status = "aborted"
        experiment_status = "failed_aborted"
        requires_reboot = True
        if cleanup_unconfirmed:
            stop_reason = "cleanup_unconfirmed"
        elif remaining is not None and remaining != 0:
            stop_reason = "llm_processes_remaining"
        else:
            stop_reason = "artifact_changed_during_run"

    result = empty_result()
    result.update(_model_metadata(model))
    result.update(_runtime_metadata(config))
    result.update(
        {
            "run_id": args.run_id,
            "experiment_type": "cli",
            "run_kind": args.run_kind,
            "status": status,
            "experiment_status": experiment_status,
            "stop_reason": stop_reason,
            "requires_reboot": requires_reboot,
            "next_runs_blocked_reason": (
                stop_reason
                if stop_reason
                in {
                    "b3_not_restored",
                    "cleanup_unconfirmed",
                    "llm_processes_remaining",
                    "monitor_failed",
                    "monitor_stale",
                    "monitor_stale_timestamp",
                    "monitor_no_samples",
                    "monitor_no_complete_samples",
                    "monitor_last_sample_incomplete",
                    "monitor_metrics_unavailable",
                    "monitor_invalid_row",
                    "monitor_invalid_timestamp",
                    "monitor_invalid_utf8",
                    "monitor_read_failed",
                    "monitor_partial_row",
                    "monitor_final_drain_failed",
                    "monitor_finalize_failed",
                    "artifact_changed_during_run",
                    "thermal_state_unavailable",
                    "thermal_throttled",
                    "metrics_incomplete",
                }
                else None
            ),
            "model_files": files.to_list(),
            "model_file_sha256": files.sha256_joined,
            "prompt_id": args.prompt_id,
            "prompt_sha256": prompt_sha256,
            "context_size": args.context_size,
            "prompt_tokens_actual": prompt_tokens,
            "output_tokens_target": args.output_tokens,
            "reserve_tokens": args.reserve_tokens,
            "context_overflow_risk": False,
            "threads": args.threads,
            "batch_size": args.batch_size,
            "seed": args.seed,
            "temperature": args.temperature,
            "top_p": args.top_p,
            "load_time_s": metrics["load_time_s"],
            "cli_prompt_eval_ms": metrics["cli_prompt_eval_ms"],
            "server_ttft_ms": None,
            "prompt_eval_time_s": metrics["prompt_eval_time_s"],
            "generation_time_s": metrics["generation_time_s"],
            "total_time_s": metrics["total_time_s"],
            "output_tokens_actual": metrics["output_tokens_actual"],
            "rss_peak_bytes": rss_peak,
            "rss_peak_source": "time -l",
            "rss_scope": "cli_process",
            "operational_rss_limit_exceeded": "rss_limit_exceeded" in monitor_violations,
            "limit_exceeded": peak_limit_exceeded
            or any(reason in limit_reasons for reason in monitor_violations),
            "b1_boot_id": b1["boot_id"],
            "b2_boot_id": b2["boot_id"],
            "b3_boot_id": boot_id if b3.get("snapshot_id") else None,
            "b1_id": b1["snapshot_id"],
            "b2_id": b2["snapshot_id"],
            "b3_id": b3.get("snapshot_id"),
            "b2_run_id": args.run_id,
            "b3_run_id": args.run_id if b3.get("snapshot_id") else None,
            "b1_timestamp": b1["timestamp"],
            "b2_timestamp": b2["timestamp"],
            "run_started_at": run_started_at,
            "run_finished_at": run_finished_at,
            "b3_timestamp": b3.get("timestamp"),
            "b1_swap_used_mb": float(b1["swap_used_mb"]),
            "b2_swap_used_mb": float(b2["swap_used_mb"]),
            "b3_swap_used_mb": (
                None if b3.get("swap_used_mb") is None else float(b3["swap_used_mb"])
            ),
            "swap_free_mb": b3_swap.free_mb if b3_swap is not None else None,
            "memory_pressure": b3_pressure,
            "thermal_state": thermal_state,
            "thermal_throttled": thermal_throttled,
            "b3_status": b3_result["b3_status"],
            "b3_restored": b3_result["b3_restored"],
            "llm_processes_remaining": remaining,
            "comparison_valid": False,
            "comparison_reason": "not_computed",
            "notes": ";".join(diagnostics + monitor_issues + monitor_violations) or None,
        }
    )
    if result["b2_swap_used_mb"] is not None and result["b3_swap_used_mb"] is not None:
        result.update(
            swap_metrics(
                b1_swap_used_mb=result["b1_swap_used_mb"],
                b2_swap_used_mb=result["b2_swap_used_mb"],
                b3_swap_used_mb=result["b3_swap_used_mb"],
            )
        )
    if metrics["prompt_eval_time_s"] and prompt_tokens:
        result["prompt_tokens_per_sec"] = round(
            prompt_tokens / metrics["prompt_eval_time_s"], 6
        )
    if metrics["generation_time_s"] and metrics["output_tokens_actual"]:
        result["generation_tokens_per_sec"] = round(
            metrics["output_tokens_actual"] / metrics["generation_time_s"], 6
        )
    validation_errors = validate_result_row(result)
    if validation_errors:
        if result.get("status") == "completed":
            result["status"] = "aborted"
            result["experiment_status"] = "failed_aborted"
            result["stop_reason"] = "result_validation_failed"
            result["requires_reboot"] = True
        result["notes"] = ";".join(
            [item for item in [result.get("notes"), "result_validation_failed", *validation_errors] if item]
        )
    if result["next_runs_blocked_reason"]:
        result["requires_reboot"] = True
    if result_requires_state_block(result):
        write_block_state_safely(
            deps.state_dir,
            boot_id=boot_id,
            run_id=args.run_id,
            reason=result["next_runs_blocked_reason"]
            or result["stop_reason"]
            or "requires_reboot",
            diagnostics=diagnostics,
        )
        if diagnostics:
            result["notes"] = ";".join(
                [item for item in [result.get("notes"), *diagnostics] if item]
            )
    # Seal before publication.  A completed success row must never become
    # visible to Gate/summary before its registry seal exists.  The result file
    # and JSONL are still separate files, so this is not a multi-file atomic
    # transaction; the ordering only guarantees "seal before publish".
    sealed, result_written = _seal_and_publish_result(
        args=args,
        result=result,
        deps=deps,
        boot_id=boot_id,
        diagnostics=diagnostics,
    )
    published = False
    if sealed and not result_written:
        diagnostics.append("publication_incomplete:result_write_failed")
        write_block_state_safely(
            deps.state_dir,
            boot_id=boot_id,
            run_id=args.run_id,
            reason="publication_incomplete",
            diagnostics=diagnostics,
        )
    if result_written and sealed:
        try:
            result_path = (
                Path(args.out_dir).resolve()
                / args.run_id
                / "result.json"
            )
            line = (
                json.dumps(
                    result,
                    ensure_ascii=False,
                    sort_keys=True,
                    allow_nan=False,
                )
                + "\n"
            )
            publish_run(
                deps.state_dir,
                run_id=args.run_id,
                boot_id=boot_id,
                out_dir=str(Path(args.out_dir).resolve()),
                result_sha256=row_fingerprint(result),
                result_file_sha256=sha256_file(result_path),
                jsonl_line_sha256=hashlib.sha256(
                    line.encode("utf-8")
                ).hexdigest(),
            )
            published = True
        except Exception as exc:
            diagnostics.append(f"publish_run:{type(exc).__name__}:{exc}")
            write_block_state_safely(
                deps.state_dir,
                boot_id=boot_id,
                run_id=args.run_id,
                reason="registry_publish_failed",
                diagnostics=diagnostics,
            )
            try:
                write_emergency_result(
                    out_dir=args.out_dir,
                    run_id=args.run_id,
                    payload={
                        "schema_version": "day26-emergency-result-v1",
                        "run_id": args.run_id,
                        "reason": "registry_publish_failed",
                        "diagnostics": diagnostics,
                    },
                )
            except Exception as emergency_exc:
                diagnostics.append(
                    f"registry_publish_emergency:"
                    f"{type(emergency_exc).__name__}:{emergency_exc}"
                )
    if result_written and sealed and published:
        state_files = state_paths(deps.state_dir)
        blocking_marker_present = (
            not result["requires_reboot"]
            or state_files["block"].is_file()
            or state_files["emergency"].is_file()
        )
        if blocking_marker_present:
            try:
                clear_run_in_progress(deps.state_dir, run_id=args.run_id)
            except Exception as exc:
                print(
                    f"WARNING: cannot clear run_in_progress: {type(exc).__name__}: {exc}",
                    file=sys.stderr,
                    flush=True,
                )
    return result


def _run_experiment(
    args: argparse.Namespace,
    *,
    deps: RunDependencies = DEFAULT_DEPENDENCIES,
) -> dict[str, Any]:
    try:
        with run_lock(deps.state_dir):
            return _run_experiment_locked(args, deps)
    except (LockBusy, StateError) as exc:
        result = _not_run(
            args=args,
            reason=str(exc),
            config=None,
            model=None,
        )
        diagnostics: list[str] = []
        _write_result_safely(args=args, result=result, diagnostics=diagnostics)
        return result


def _main_from_trusted_launcher(
    argv: Sequence[str] | None = None,
) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.allow_model_run:
        print("REFUSED: --allow-model-run is required", flush=True)
        return 3
    try:
        verify_production_dependencies(DEFAULT_DEPENDENCIES)
    except PreflightError as exc:
        print(f"REFUSED: {exc}", flush=True)
        return 4
    try:
        result = _run_experiment(args)
    except Exception as exc:
        print(f"ERROR: runner failed safely: {type(exc).__name__}: {exc}", flush=True)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("experiment_status") == "success" else 1


def main(argv: Sequence[str] | None = None) -> int:
    """Public CLI refuses production execution; use run_llama.sh.

    The trusted wrapper invokes ``_main_from_trusted_launcher`` after reading
    and hashing the runner bytes.  Direct script execution is deliberately
    fail-closed even with ``--allow-model-run``.
    """
    parser = build_parser()
    parser.parse_args(argv)
    print(
        "REFUSED: production execution must use run_llama.sh",
        flush=True,
    )
    return 4


if __name__ == "__main__":
    raise SystemExit(main())
