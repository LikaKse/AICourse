#!/usr/bin/env python3
"""One-shot, bounded, CPU-only Qwen2.5-7B memory-boundary check.

This is not the production runner. It launches llama-cli directly with the
approved conservative flags, samples swap/pressure during the run, and kills
the process group if memory pressure becomes critical or swap grows sharply.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

EXPECTED_CLI_SHA256 = (
    "66c7f7e380e4c197664512812544ef645255550fe0d053cb568acaadf990f9cc"
)
EXPECTED_P1_SHA256 = (
    "dfce12e3862a5283ccfb88221b48480e58745165de856439950d0f22590580db"
)
EXPECTED_P2_SHA256 = (
    "539cf93f78e887edea1c04e2d7d8cdaca9d01dae9c9025bcb8accbe29df3d72a"
)
EXPECTED_P1_SIZE = 3_993_201_344
EXPECTED_P2_SIZE = 689_872_288
MAX_SWAP_GROWTH_MB = 512.0
MIN_SWAP_FREE_MB = 128.0
CRITICAL_PRESSURE_LEVEL = 4


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def run_text(args: list[str]) -> str:
    return subprocess.run(
        args, capture_output=True, text=True, check=False
    ).stdout


def swap_state() -> dict[str, float | str]:
    text = run_text(["/usr/sbin/sysctl", "vm.swapusage"]).strip()
    used = re.search(r"used\s*=\s*([0-9.,]+)\s*M", text)
    free = re.search(r"free\s*=\s*([0-9.,]+)\s*M", text)
    return {
        "raw": text,
        "used_mb": float(used.group(1).replace(",", ".")) if used else None,
        "free_mb": float(free.group(1).replace(",", ".")) if free else None,
    }


def pressure_level() -> int | None:
    text = run_text(
        ["/usr/sbin/sysctl", "-n", "kern.memorystatus_vm_pressure_level"]
    ).strip()
    try:
        return int(text)
    except ValueError:
        return None


def vm_state() -> dict[str, int | None]:
    text = run_text(["/usr/bin/vm_stat"])
    page_size = re.search(r"page size of (\d+) bytes", text)
    result: dict[str, int | None] = {
        "page_size": int(page_size.group(1)) if page_size else None,
        "free_pages": None,
        "active_pages": None,
        "inactive_pages": None,
        "wired_pages": None,
        "compressor_pages": None,
    }
    mapping = {
        "Pages free": "free_pages",
        "Pages active": "active_pages",
        "Pages inactive": "inactive_pages",
        "Pages wired down": "wired_pages",
        "Pages used by compressor": "compressor_pages",
    }
    for label, key in mapping.items():
        found = re.search(rf"^{label}:\s*(\d+)\.", text, re.MULTILINE)
        if found:
            result[key] = int(found.group(1))
    return result


def memory_pressure_text() -> str:
    return run_text(["/usr/bin/memory_pressure"])[-1200:]


def parse_time_file(path: Path) -> dict[str, float | int | None]:
    result: dict[str, float | int | None] = {
        "real_s": None,
        "user_s": None,
        "sys_s": None,
        "max_rss_bytes": None,
    }
    if not path.is_file():
        return result
    text = path.read_text(encoding="utf-8", errors="replace")
    first = re.search(
        r"^\s*([0-9.]+)\s+real\s+([0-9.]+)\s+user\s+([0-9.]+)\s+sys",
        text,
        re.MULTILINE,
    )
    if first:
        result["real_s"] = float(first.group(1))
        result["user_s"] = float(first.group(2))
        result["sys_s"] = float(first.group(3))
    rss = re.search(
        r"^\s*(\d+)\s+maximum resident set size", text, re.MULTILINE
    )
    if rss:
        result["max_rss_bytes"] = int(rss.group(1))
    return result


def parse_timings(path: Path) -> dict[str, float | None]:
    result: dict[str, float | None] = {
        "prompt_tps": None,
        "generation_tps": None,
    }
    if not path.is_file():
        return result
    text = path.read_text(encoding="utf-8", errors="replace")
    found = re.search(
        r"\[ Prompt:\s*([0-9.]+)\s*t/s\s*\|\s*Generation:\s*([0-9.]+)\s*t/s\s*\]",
        text,
    )
    if found:
        result["prompt_tps"] = float(found.group(1))
        result["generation_tps"] = float(found.group(2))
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cli", required=True)
    parser.add_argument("--part1", required=True)
    parser.add_argument("--part2", required=True)
    parser.add_argument("--prompt", required=True)
    parser.add_argument("--out-prefix", required=True)
    parser.add_argument("--timeout", type=float, default=300.0)
    parser.add_argument("--context-size", type=int, default=1024)
    parser.add_argument("--output-tokens", type=int, default=64)
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--batch-size", type=int, default=64)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--temperature", type=float, default=0.0)
    parser.add_argument("--top-p", type=float, default=1.0)
    args = parser.parse_args()

    cli = Path(args.cli)
    part1 = Path(args.part1)
    part2 = Path(args.part2)
    prompt = Path(args.prompt)
    prefix = Path(args.out_prefix)
    response_path = prefix.with_suffix(".response.txt")
    stderr_path = prefix.with_suffix(".stderr.log")
    time_path = prefix.with_suffix(".time.txt")
    metrics_path = prefix.with_suffix(".metrics.json")
    samples_path = prefix.with_suffix(".memory_samples.jsonl")
    for path in (
        response_path,
        stderr_path,
        time_path,
        metrics_path,
        samples_path,
    ):
        if path.exists():
            raise SystemExit(f"refusing to overwrite {path}")

    for path, label in ((cli, "llama-cli"), (part1, "model part 1"), (part2, "model part 2")):
        if not path.is_file() or path.is_symlink():
            raise SystemExit(f"{label} missing or symlinked: {path}")
    if sha256_file(cli) != EXPECTED_CLI_SHA256:
        raise SystemExit("llama-cli hash mismatch")
    if sha256_file(part1) != EXPECTED_P1_SHA256:
        raise SystemExit("model part 1 hash mismatch")
    if sha256_file(part2) != EXPECTED_P2_SHA256:
        raise SystemExit("model part 2 hash mismatch")
    if part1.stat().st_size != EXPECTED_P1_SIZE:
        raise SystemExit("model part 1 size mismatch")
    if part2.stat().st_size != EXPECTED_P2_SIZE:
        raise SystemExit("model part 2 size mismatch")

    running = run_text(["/bin/ps", "-ax", "-o", "comm="])
    for line in running.splitlines():
        name = line.strip().rsplit("/", 1)[-1]
        if name in ("llama-cli", "llama-server", "llama-tokenize"):
            raise SystemExit(f"another llama process is running: {line.strip()}")

    command = [
        "/usr/bin/time",
        "-l",
        "-o",
        str(time_path),
        str(cli),
        "-m",
        str(part1),
        "-f",
        str(prompt),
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
        "--single-turn",
        "--perf",
        "--show-timings",
        "-ngl",
        "0",
    ]
    env = {
        "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
        "LANG": "C",
        "LC_ALL": "C",
        "TZ": "UTC",
        "HOME": os.environ.get("HOME", "/tmp"),
    }

    swap_before = swap_state()
    vm_before = vm_state()
    pressure_before = pressure_level()
    pressure_text_before = memory_pressure_text()
    baseline_swap = swap_before["used_mb"]
    started = time.monotonic()
    timed_out = False
    memory_stop = False
    stop_reason = None
    samples: list[dict[str, object]] = []
    peak_sampled_swap = baseline_swap

    with response_path.open("xb") as stdout_handle, stderr_path.open(
        "xb"
    ) as stderr_handle:
        proc = subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=stdout_handle,
            stderr=stderr_handle,
            env=env,
            start_new_session=True,
        )
        deadline = started + args.timeout
        while proc.poll() is None:
            now = time.monotonic()
            if now >= deadline:
                timed_out = True
                stop_reason = "timeout"
                break
            swap = swap_state()
            pressure = pressure_level()
            vm = vm_state()
            used = swap["used_mb"]
            if used is not None and baseline_swap is not None:
                peak_sampled_swap = max(peak_sampled_swap, used)
                if used - baseline_swap >= MAX_SWAP_GROWTH_MB:
                    memory_stop = True
                    stop_reason = "swap_growth"
                    break
            if swap["free_mb"] is not None and swap["free_mb"] < MIN_SWAP_FREE_MB:
                memory_stop = True
                stop_reason = "swap_exhausted"
                break
            if pressure is not None and pressure >= CRITICAL_PRESSURE_LEVEL:
                memory_stop = True
                stop_reason = "critical_pressure"
                break
            if (
                pressure is not None
                and pressure >= 2
                and used is not None
                and baseline_swap is not None
                and used - baseline_swap >= 256.0
            ):
                memory_stop = True
                stop_reason = "warning_pressure_with_swap_growth"
                break
            samples.append(
                {
                    "t_s": round(now - started, 3),
                    "swap_used_mb": used,
                    "swap_free_mb": swap["free_mb"],
                    "pressure_level": pressure,
                    "vm": vm,
                }
            )
            time.sleep(0.5)
        if timed_out or memory_stop:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except OSError:
                proc.kill()
        try:
            exit_code = proc.wait(timeout=30)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except OSError:
                proc.kill()
            exit_code = proc.wait(timeout=10)

    wall_s = time.monotonic() - started
    swap_after = swap_state()
    vm_after = vm_state()
    pressure_after = pressure_level()
    pressure_text_after = memory_pressure_text()
    time_metrics = parse_time_file(time_path)
    timings = parse_timings(response_path)
    metrics = {
        "command": command,
        "env": env,
        "exit_code": exit_code,
        "timed_out": timed_out,
        "memory_stop": memory_stop,
        "stop_reason": stop_reason,
        "wall_s": wall_s,
        "time": time_metrics,
        "timings": timings,
        "swap_before": swap_before,
        "swap_after": swap_after,
        "swap_peak_sampled_mb": peak_sampled_swap,
        "swap_growth_mb": (
            swap_after["used_mb"] - baseline_swap
            if swap_after["used_mb"] is not None and baseline_swap is not None
            else None
        ),
        "vm_before": vm_before,
        "vm_after": vm_after,
        "pressure_level_before": pressure_before,
        "pressure_level_after": pressure_after,
        "memory_pressure_before_tail": pressure_text_before,
        "memory_pressure_after_tail": pressure_text_after,
        "samples": len(samples),
        "prompt_sha256": sha256_file(prompt),
        "cli_sha256": sha256_file(cli),
        "part1_sha256": sha256_file(part1),
        "part2_sha256": sha256_file(part2),
        "part1_size": part1.stat().st_size,
        "part2_size": part2.stat().st_size,
    }
    metrics_path.write_text(
        json.dumps(metrics, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    samples_path.write_text(
        "".join(json.dumps(sample, ensure_ascii=False) + "\n" for sample in samples),
        encoding="utf-8",
    )
    print(json.dumps(metrics, indent=2, ensure_ascii=False))
    if timed_out:
        return 124
    if memory_stop:
        return 125
    return exit_code if isinstance(exit_code, int) else 1


if __name__ == "__main__":
    sys.exit(main())
