"""Day29 M3 memory preflight and runtime guard.

The guard is deliberately fail-closed: a missing or malformed critical metric
is a violation, never an implicit "safe" result.  Thresholds are MiB-based;
page counts from ``vm_stat`` are converted with the page size reported by
``vm_stat`` itself.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import signal
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Sequence

import config

LLAMA_PROCESS_NAMES = {"llama-cli", "llama-server", "llama-tokenize"}

_START = "start"
_RUNTIME = "runtime"


@dataclass(frozen=True)
class CommandResult:
    ok: bool
    stdout: str
    stderr: str
    returncode: int | None
    timed_out: bool
    error: str | None


@dataclass(frozen=True)
class MemorySample:
    page_size: int | None
    free_pages: int | None
    inactive_pages: int | None
    speculative_pages: int | None
    compressed_pages: int | None
    file_backed_pages: int | None
    swap_used_mb: float | None
    swap_free_mb: float | None
    pressure_level: int | None
    free_percent: int | None

    def available_mib(self) -> float | None:
        """Estimated reclaimable memory in MiB.

        This is an estimate of ``free + inactive + speculative``; it is not a
        guarantee that all of it can be obtained immediately, because inactive
        pages may be dirty.  The kernel pressure level and swap limits remain
        mandatory signals.
        """

        if self.page_size is None:
            return None
        parts = (self.free_pages, self.inactive_pages, self.speculative_pages)
        if any(value is None for value in parts):
            return None
        total_pages = sum(value for value in parts if value is not None)
        return round(total_pages * self.page_size / (1024 * 1024), 3)

    def to_dict(self) -> dict:
        return {
            "page_size": self.page_size,
            "free_pages": self.free_pages,
            "available_mib": self.available_mib(),
            "inactive_pages": self.inactive_pages,
            "speculative_pages": self.speculative_pages,
            "compressed_pages": self.compressed_pages,
            "file_backed_pages": self.file_backed_pages,
            "swap_used_mb": self.swap_used_mb,
            "swap_free_mb": self.swap_free_mb,
            "pressure_level": self.pressure_level,
            "memory_free_percent": self.free_percent,
        }


@dataclass(frozen=True)
class MemorySampleResult:
    ok: bool
    sample: MemorySample | None
    errors: tuple[str, ...]
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class ProcessScan:
    ok: bool
    processes: tuple[dict, ...]
    error: str | None
    zombies: tuple[dict, ...] = ()


@dataclass(frozen=True)
class Evaluation:
    ok: bool
    violations: tuple[str, ...]
    checks: tuple[dict, ...]


@dataclass(frozen=True)
class TerminationResult:
    status: Literal["terminated", "already_exited", "termination_failed"]
    pgid: int
    term_sent: bool
    kill_sent: bool
    remaining: tuple[int, ...]
    detail: str

    def to_dict(self) -> dict:
        return {
            "status": self.status,
            "pgid": self.pgid,
            "term_sent": self.term_sent,
            "kill_sent": self.kill_sent,
            "remaining": list(self.remaining),
            "detail": self.detail,
        }


def _run_command(argv: Sequence[str], timeout: float = 10.0) -> CommandResult:
    try:
        proc = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            check=False,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        stdout = exc.stdout.decode("utf-8", "replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        stderr = exc.stderr.decode("utf-8", "replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        return CommandResult(False, stdout, stderr, None, True, "timeout")
    except OSError as exc:
        return CommandResult(False, "", "", None, False, str(exc))
    ok = proc.returncode == 0
    error = None
    if not ok:
        error = f"exit={proc.returncode}: {proc.stderr[-300:]}"
    return CommandResult(ok, proc.stdout, proc.stderr, proc.returncode, False, error)


def _run_text(argv: Sequence[str], timeout: float = 10.0) -> str:
    """Diagnostic helper; critical sampling uses :func:`_run_command`."""

    result = _run_command(argv, timeout=timeout)
    return result.stdout + result.stderr


def _pages(vm_text: str, label: str) -> int | None:
    match = re.search(rf"{re.escape(label)}:\s+(\d+)\.", vm_text)
    return int(match.group(1)) if match else None


def _page_size(vm_text: str) -> int | None:
    match = re.search(r"page size of (\d+) bytes", vm_text)
    return int(match.group(1)) if match else None


def _float_mb(pattern: str, text: str) -> float | None:
    match = re.search(pattern, text)
    if not match:
        return None
    return float(match.group(1).replace(",", "."))


def collect_memory() -> MemorySampleResult:
    """Collect all critical metrics; any command failure invalidates the sample."""

    vm = _run_command(["vm_stat"])
    swap = _run_command(["sysctl", "-n", "vm.swapusage"])
    pressure = _run_command(
        ["sysctl", "-n", "kern.memorystatus_vm_pressure_level"]
    )
    percent = _run_command(["memory_pressure", "-Q"], timeout=15.0)

    errors: list[str] = []
    warnings: list[str] = []
    for name, result in (
        ("vm_stat", vm),
        ("sysctl swapusage", swap),
        ("sysctl pressure", pressure),
    ):
        if not result.ok:
            detail = result.error or "command failed"
            if result.timed_out:
                detail = "timeout"
            errors.append(f"{name}: {detail}")
    if not percent.ok:
        detail = "timeout" if percent.timed_out else (percent.error or "command failed")
        warnings.append(f"memory_pressure (diagnostic): {detail}")

    page_size = _page_size(vm.stdout + vm.stderr)
    free_pages = _pages(vm.stdout + vm.stderr, "Pages free")
    inactive_pages = _pages(vm.stdout + vm.stderr, "Pages inactive")
    speculative_pages = _pages(vm.stdout + vm.stderr, "Pages speculative")
    compressed_pages = _pages(
        vm.stdout + vm.stderr, "Pages occupied by compressor"
    )
    file_backed_pages = _pages(vm.stdout + vm.stderr, "File-backed pages")

    swap_text = swap.stdout + swap.stderr
    swap_used_mb = _float_mb(r"used = ([\d.,]+)M", swap_text)
    swap_free_mb = _float_mb(r"free = ([\d.,]+)M", swap_text)

    pressure_text = pressure.stdout + pressure.stderr
    pressure_match = re.search(r"(\d+)", pressure_text)
    pressure_level = int(pressure_match.group(1)) if pressure_match else None

    percent_match = re.search(
        r"System-wide memory free percentage:\s*(\d+)%", percent.stdout + percent.stderr
    )
    free_percent = int(percent_match.group(1)) if percent_match else None
    if free_percent is None:
        warnings.append("memory_free_percent (diagnostic): missing or malformed")

    required = {
        "page_size": page_size,
        "free_pages": free_pages,
        "inactive_pages": inactive_pages,
        "speculative_pages": speculative_pages,
        "swap_used_mb": swap_used_mb,
        "swap_free_mb": swap_free_mb,
        "pressure_level": pressure_level,
    }
    for name, value in required.items():
        if value is None:
            errors.append(f"missing or malformed {name}")

    sample = MemorySample(
        page_size=page_size,
        free_pages=free_pages,
        inactive_pages=inactive_pages,
        speculative_pages=speculative_pages,
        compressed_pages=compressed_pages,
        file_backed_pages=file_backed_pages,
        swap_used_mb=swap_used_mb,
        swap_free_mb=swap_free_mb,
        pressure_level=pressure_level,
        free_percent=free_percent,
    )
    return MemorySampleResult(
        not errors, sample, tuple(errors), tuple(warnings)
    )


def scan_llama_processes() -> ProcessScan:
    """Scan for llama processes; zombies are not active processes."""

    result = _run_command(["ps", "-Ao", "pid=,stat=,comm="])
    if not result.ok:
        detail = "timeout" if result.timed_out else (result.error or "ps failed")
        return ProcessScan(False, (), detail)

    found: list[dict] = []
    zombies: list[dict] = []
    for line in result.stdout.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        parts = stripped.split(None, 2)
        if len(parts) != 3:
            return ProcessScan(False, (), f"malformed ps line: {stripped!r}")
        pid_text, stat, command = parts
        try:
            pid = int(pid_text)
        except ValueError:
            return ProcessScan(False, (), f"malformed ps pid: {pid_text!r}")
        name = command.rsplit("/", 1)[-1]
        if name in LLAMA_PROCESS_NAMES:
            item = {"pid": pid, "stat": stat, "command": command}
            if stat.startswith("Z"):
                zombies.append(item)
            else:
                found.append(item)
    return ProcessScan(True, tuple(found), None, tuple(zombies))


def _check(
    checks: list[dict], violations: list[str], name: str, ok: bool, detail: str
) -> None:
    checks.append({"name": name, "ok": bool(ok), "detail": detail})
    if not ok and name not in violations:
        violations.append(name)


def evaluate(
    sample_result: MemorySampleResult,
    *,
    phase: Literal["start", "runtime"],
    baseline: MemorySample | None = None,
    process_scan: ProcessScan | None = None,
    disk_free: int | None = None,
    required_disk_bytes: int = config.REQUIRED_DISK_BYTES,
) -> Evaluation:
    """Unified fail-closed evaluator for preflight and the runtime watchdog."""

    checks: list[dict] = []
    violations: list[str] = []

    if not sample_result.ok or sample_result.sample is None:
        detail = "; ".join(sample_result.errors) or "memory sample unavailable"
        _check(checks, violations, "observability", False, detail)
        return Evaluation(False, tuple(violations), tuple(checks))

    sample = sample_result.sample
    missing = [
        name
        for name, value in (
            ("page_size", sample.page_size),
            ("free_pages", sample.free_pages),
            ("inactive_pages", sample.inactive_pages),
            ("speculative_pages", sample.speculative_pages),
            ("swap_used_mb", sample.swap_used_mb),
            ("swap_free_mb", sample.swap_free_mb),
            ("pressure_level", sample.pressure_level),
        )
        if value is None
    ]
    _check(
        checks,
        violations,
        "observability",
        not missing,
        "all critical metrics present" if not missing else f"missing: {', '.join(missing)}",
    )

    available_mib = sample.available_mib()
    if phase == _START:
        _check(
            checks,
            violations,
            "pressure",
            sample.pressure_level == config.GUARD_START_PRESSURE_LEVEL,
            f"level {sample.pressure_level} (start requires "
            f"{config.GUARD_START_PRESSURE_LEVEL})",
        )
        _check(
            checks,
            violations,
            "available_mib",
            available_mib is not None
            and available_mib >= config.GUARD_START_RESERVE_MIB,
            f"{available_mib} MiB (start reserve "
            f"{config.GUARD_START_RESERVE_MIB} MiB)",
        )
        _check(
            checks,
            violations,
            "swap_free",
            sample.swap_free_mb is not None
            and sample.swap_free_mb >= config.GUARD_MIN_SWAP_FREE_START_MB,
            f"{sample.swap_free_mb} MiB free (start minimum "
            f"{config.GUARD_MIN_SWAP_FREE_START_MB} MiB)",
        )
        _check(
            checks,
            violations,
            "swap_used",
            sample.swap_used_mb is not None,
            f"{sample.swap_used_mb} MiB used (required for baseline)",
        )
        if process_scan is None:
            _check(
                checks,
                violations,
                "process_scan_failed",
                False,
                "process scan was not performed",
            )
        elif not process_scan.ok:
            _check(
                checks,
                violations,
                "process_scan_failed",
                False,
                process_scan.error or "process scan failed",
            )
        else:
            _check(
                checks,
                violations,
                "llama_processes",
                not process_scan.processes,
                "no llama processes"
                if not process_scan.processes
                else json.dumps(list(process_scan.processes), ensure_ascii=False),
            )
        _check(
            checks,
            violations,
            "disk_free",
            disk_free is not None and disk_free >= required_disk_bytes,
            f"{disk_free} bytes free (required {required_disk_bytes})",
        )
    else:
        _check(
            checks,
            violations,
            "pressure",
            sample.pressure_level is not None
            and sample.pressure_level < config.GUARD_CRITICAL_PRESSURE_LEVEL,
            f"level {sample.pressure_level} (critical "
            f"{config.GUARD_CRITICAL_PRESSURE_LEVEL})",
        )
        _check(
            checks,
            violations,
            "available_mib",
            available_mib is not None
            and available_mib >= config.GUARD_RUNTIME_FLOOR_MIB,
            f"{available_mib} MiB (runtime floor "
            f"{config.GUARD_RUNTIME_FLOOR_MIB} MiB)",
        )
        _check(
            checks,
            violations,
            "swap_free",
            sample.swap_free_mb is not None
            and sample.swap_free_mb >= config.GUARD_MIN_SWAP_FREE_RUNTIME_MB,
            f"{sample.swap_free_mb} MiB free (runtime minimum "
            f"{config.GUARD_MIN_SWAP_FREE_RUNTIME_MB} MiB)",
        )
        baseline_swap = baseline.swap_used_mb if baseline is not None else None
        growth_ok = (
            baseline_swap is not None
            and sample.swap_used_mb is not None
            and sample.swap_used_mb - baseline_swap
            < config.GUARD_MAX_SWAP_GROWTH_MB
        )
        _check(
            checks,
            violations,
            "swap_growth",
            growth_ok,
            f"growth {sample.swap_used_mb - baseline_swap if baseline_swap is not None and sample.swap_used_mb is not None else 'unknown'} MiB "
            f"(limit {config.GUARD_MAX_SWAP_GROWTH_MB} MiB)",
        )

    return Evaluation(not violations, tuple(violations), tuple(checks))


def violation_reason(
    baseline: MemorySample, current: MemorySample
) -> str | None:
    """Compatibility wrapper over the unified runtime evaluator."""

    result = evaluate(
        MemorySampleResult(True, current, ()),
        phase=_RUNTIME,
        baseline=baseline,
    )
    return result.violations[0] if result.violations else None


def preflight(
    *,
    required_disk_bytes: int = config.REQUIRED_DISK_BYTES,
    root: Path = config.PROJECT_ROOT,
    sample_result: MemorySampleResult | None = None,
    process_scan: ProcessScan | None = None,
    disk_free: int | None = None,
) -> dict:
    """Read-only readiness check; no model is started."""

    sample_result = sample_result if sample_result is not None else collect_memory()
    process_scan = process_scan if process_scan is not None else scan_llama_processes()

    disk_error = None
    if disk_free is None:
        try:
            disk_free = shutil.disk_usage(root).free
        except OSError as exc:
            disk_error = str(exc)
            disk_free = None

    evaluation = evaluate(
        sample_result,
        phase=_START,
        process_scan=process_scan,
        disk_free=disk_free,
        required_disk_bytes=required_disk_bytes,
    )
    checks = list(evaluation.checks)
    if disk_error is not None:
        checks.append(
            {"name": "disk_free", "ok": False, "detail": f"disk check failed: {disk_error}"}
        )
    report = {
        "ok": all(item["ok"] for item in checks),
        "checks": checks,
        "violations": list(evaluation.violations),
        "sample": (
            sample_result.sample.to_dict()
            if sample_result.sample is not None
            else None
        ),
        "sample_errors": list(sample_result.errors),
        "sample_warnings": list(sample_result.warnings),
        "processes": list(process_scan.processes) if process_scan.ok else [],
        "zombies": list(process_scan.zombies) if process_scan.ok else [],
        "process_error": process_scan.error,
        "thresholds": {
            "start_reserve_mib": config.GUARD_START_RESERVE_MIB,
            "runtime_floor_mib": config.GUARD_RUNTIME_FLOOR_MIB,
            "max_swap_growth_mb": config.GUARD_MAX_SWAP_GROWTH_MB,
            "min_swap_free_start_mb": config.GUARD_MIN_SWAP_FREE_START_MB,
            "min_swap_free_runtime_mb": config.GUARD_MIN_SWAP_FREE_RUNTIME_MB,
            "start_pressure_level": config.GUARD_START_PRESSURE_LEVEL,
            "critical_pressure_level": config.GUARD_CRITICAL_PRESSURE_LEVEL,
            "required_disk_bytes": required_disk_bytes,
        },
        "disk": {"root": str(root), "free_bytes": disk_free},
    }
    return report


def _probe_group(pgid: int) -> str:
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return "absent"
    except PermissionError:
        return "permission"
    except OSError:
        return "error"
    return "present"


def _group_members(pgid: int) -> tuple[bool, tuple[dict, ...], str | None]:
    result = _run_command(["ps", "-Ao", "pid=,pgid=,stat=,comm="])
    if not result.ok:
        detail = "timeout" if result.timed_out else (result.error or "ps failed")
        return False, (), detail
    members: list[dict] = []
    for line in result.stdout.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        parts = stripped.split(None, 3)
        if len(parts) != 4:
            return False, (), f"malformed ps line: {stripped!r}"
        pid_text, pgid_text, stat, command = parts
        try:
            pid = int(pid_text)
            member_pgid = int(pgid_text)
        except ValueError:
            return False, (), f"malformed ps pid/pgid: {stripped!r}"
        if member_pgid == pgid:
            members.append(
                {
                    "pid": pid,
                    "pgid": member_pgid,
                    "stat": stat,
                    "command": command,
                    "zombie": stat.startswith("Z"),
                }
            )
    return True, tuple(members), None


def _living(members: Sequence[dict]) -> tuple[int, ...]:
    return tuple(member["pid"] for member in members if not member["zombie"])


def terminate_group(pgid: int, *, timeout_s: float = 5.0) -> TerminationResult:
    """Terminate a process group and explicitly report whether that succeeded.

    ``proc.poll()``/``proc.wait()`` belong to the caller (smoke.py); this
    function only handles the process group and verifies it with ``ps``.
    """

    probe = _probe_group(pgid)
    if probe == "absent":
        return TerminationResult(
            "already_exited", pgid, False, False, (), "process group absent"
        )
    if probe in {"permission", "error"}:
        return TerminationResult(
            "termination_failed",
            pgid,
            False,
            False,
            (),
            f"cannot probe process group: {probe}",
        )

    ok, members, error = _group_members(pgid)
    if not ok:
        return TerminationResult(
            "termination_failed", pgid, False, False, (), error or "ps failed"
        )
    if not _living(members):
        zombies = [member["pid"] for member in members if member["zombie"]]
        return TerminationResult(
            "already_exited",
            pgid,
            False,
            False,
            (),
            f"only zombies remain: {zombies}" if zombies else "no living members",
        )

    try:
        os.killpg(pgid, signal.SIGTERM)
    except ProcessLookupError:
        return TerminationResult(
            "already_exited", pgid, False, False, (), "group vanished before SIGTERM"
        )
    except PermissionError as exc:
        return TerminationResult(
            "termination_failed", pgid, False, False, (), f"permission denied: {exc}"
        )
    except OSError as exc:
        return TerminationResult(
            "termination_failed", pgid, False, False, (), f"SIGTERM failed: {exc}"
        )

    deadline = time.monotonic() + timeout_s
    while True:
        ok, members, error = _group_members(pgid)
        if not ok:
            return TerminationResult(
                "termination_failed",
                pgid,
                True,
                False,
                (),
                error or "ps verification failed after SIGTERM",
            )
        if not _living(members):
            zombies = [member["pid"] for member in members if member["zombie"]]
            return TerminationResult(
                "terminated",
                pgid,
                True,
                False,
                (),
                f"only zombies remain: {zombies}" if zombies else "group cleared",
            )
        if time.monotonic() >= deadline:
            break
        time.sleep(0.1)

    try:
        os.killpg(pgid, signal.SIGKILL)
    except ProcessLookupError:
        return TerminationResult(
            "terminated", pgid, True, True, (), "group vanished before SIGKILL"
        )
    except PermissionError as exc:
        return TerminationResult(
            "termination_failed", pgid, True, False, (), f"permission denied: {exc}"
        )
    except OSError as exc:
        return TerminationResult(
            "termination_failed", pgid, True, False, (), f"SIGKILL failed: {exc}"
        )

    deadline = time.monotonic() + timeout_s
    while True:
        ok, members, error = _group_members(pgid)
        if not ok:
            return TerminationResult(
                "termination_failed",
                pgid,
                True,
                True,
                (),
                error or "ps verification failed after SIGKILL",
            )
        living = _living(members)
        if not living:
            zombies = [member["pid"] for member in members if member["zombie"]]
            return TerminationResult(
                "terminated",
                pgid,
                True,
                True,
                (),
                f"only zombies remain: {zombies}" if zombies else "group cleared",
            )
        if time.monotonic() >= deadline:
            return TerminationResult(
                "termination_failed",
                pgid,
                True,
                True,
                living,
                f"living members remain after SIGKILL: {list(living)}",
            )
        time.sleep(0.1)
