"""Memory guard для M2.

Запускает дочернюю команду, сэмплирует swap/free pages/pressure и убивает
только её process group при нарушении порогов. Пользовательские процессы не
трогает.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import signal
import subprocess
import sys
import time
from dataclasses import dataclass
from typing import Sequence

import settings


@dataclass(frozen=True)
class MemorySample:
    swap_used_mb: float | None
    swap_free_mb: float | None
    free_pages: int | None
    pressure_level: int | None


def _run_text(argv: Sequence[str]) -> str:
    proc = subprocess.run(argv, capture_output=True, text=True, check=False)
    return proc.stdout + proc.stderr


def sample_memory() -> MemorySample:
    swap_text = _run_text(["sysctl", "-n", "vm.swapusage"])
    used = re.search(r"used = ([\d.,]+)M", swap_text)
    free = re.search(r"free = ([\d.,]+)M", swap_text)
    vm_text = _run_text(["vm_stat"])
    page_match = re.search(r"page size of (\d+) bytes", vm_text)
    free_match = re.search(r"Pages free:\s+(\d+)\.", vm_text)
    pressure_text = _run_text(
        ["sysctl", "-n", "kern.memorystatus_vm_pressure_level"]
    )
    pressure_match = re.search(r"(\d+)", pressure_text)
    return MemorySample(
        swap_used_mb=float(used.group(1).replace(",", ".")) if used else None,
        swap_free_mb=float(free.group(1).replace(",", ".")) if free else None,
        free_pages=int(free_match.group(1)) if free_match else None,
        pressure_level=int(pressure_match.group(1)) if pressure_match else None,
    )


def violation_reason(baseline: MemorySample, current: MemorySample) -> str | None:
    if current.pressure_level is not None and current.pressure_level >= settings.M2_CRITICAL_PRESSURE_LEVEL:
        return "pressure_warning"
    if (
        current.swap_used_mb is not None
        and baseline.swap_used_mb is not None
        and current.swap_used_mb - baseline.swap_used_mb >= settings.M2_MAX_SWAP_GROWTH_MB
    ):
        return "swap_growth"
    if (
        current.swap_free_mb is not None
        and current.swap_free_mb < settings.M2_MIN_SWAP_FREE_MB
    ):
        return "swap_exhausted"
    if current.free_pages is not None and current.free_pages < settings.M2_MIN_FREE_PAGES:
        return "low_free_pages"
    return None


def run_guarded(argv: Sequence[str], timeout: float) -> dict:
    if not argv:
        raise ValueError("empty command")
    before = sample_memory()
    started = time.monotonic()
    samples: list[dict] = []
    stop_reason: str | None = None
    proc = subprocess.Popen(
        list(argv),
        stdout=sys.stdout,
        stderr=sys.stderr,
        start_new_session=True,
    )
    while proc.poll() is None:
        now = time.monotonic()
        if now - started >= timeout:
            stop_reason = "timeout"
            break
        current = sample_memory()
        reason = violation_reason(before, current)
        samples.append(
            {
                "t_s": round(now - started, 3),
                "swap_used_mb": current.swap_used_mb,
                "swap_free_mb": current.swap_free_mb,
                "free_pages": current.free_pages,
                "pressure_level": current.pressure_level,
            }
        )
        if reason:
            stop_reason = reason
            break
        time.sleep(0.5)
    if stop_reason:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, OSError):
            proc.kill()
    returncode = proc.wait(timeout=10)
    after = sample_memory()
    return {
        "returncode": returncode,
        "stop_reason": stop_reason,
        "wall_s": round(time.monotonic() - started, 3),
        "before": before.__dict__,
        "after": after.__dict__,
        "samples": samples,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Day28 M2 memory guard")
    parser.add_argument("--timeout", type=float, default=settings.M2_STAGE_TIMEOUT)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    command = args.command
    if command and command[0] == "--":
        command = command[1:]
    if not command:
        print("usage: memory_guard.py [--timeout N] -- command ...", file=sys.stderr)
        return 2
    result = run_guarded(command, timeout=args.timeout)
    print("[guard] " + json.dumps(result, ensure_ascii=False))
    return 0 if result["returncode"] == 0 and result["stop_reason"] is None else 5


if __name__ == "__main__":
    raise SystemExit(main())
