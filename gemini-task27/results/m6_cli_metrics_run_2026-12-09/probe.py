#!/usr/bin/env python3
"""M6: controlled CLI run with the metrics fix (one request).

Same parameters as the first M6 run.  Parses the app's `[metrics]` line,
records wall time, peak RSS of llama-cli, swap/pressure before and after.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[1]

PROMPT = "Что такое локальная языковая модель? Ответь одним предложением."
CMD = [
    sys.executable,
    "-B",
    str(ROOT / "main.py"),
    PROMPT,
    "--allow-model-run",
    "--backend",
    "cli",
    "--context-size",
    "1024",
    "--threads",
    "2",
    "--batch-size",
    "64",
    "--max-tokens",
    "48",
    "--timeout",
    "30",
]


def sh(argv: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(argv, capture_output=True, text=True)


def swap_used_mb() -> float:
    out = sh(["sysctl", "-n", "vm.swapusage"]).stdout
    match = re.search(r"used = ([\d.,]+)M", out)
    if not match:
        raise RuntimeError(f"cannot parse swap usage: {out!r}")
    return float(match.group(1).replace(",", "."))


def free_percent() -> int | None:
    proc = sh(["memory_pressure"])
    text = proc.stdout + proc.stderr
    match = re.search(r"System-wide memory free percentage: (\d+)%", text)
    return int(match.group(1)) if match else None


def vm_stat() -> str:
    return sh(["vm_stat"]).stdout


def llama_cli_rss_kb() -> int:
    proc = sh(["ps", "-Ao", "pid=,rss=,comm="])
    total = 0
    for line in proc.stdout.splitlines():
        parts = line.strip().split(None, 2)
        if len(parts) != 3:
            continue
        if parts[2].rsplit("/", 1)[-1] == "llama-cli":
            total += int(parts[1])
    return total


def parse_metrics_line(stdout: str) -> dict[str, object]:
    match = re.search(r"\[metrics\] (.+)", stdout)
    if not match:
        return {}
    result: dict[str, object] = {}
    for token in match.group(1).split():
        if "=" not in token:
            continue
        key, value = token.split("=", 1)
        if key in ("prompt_tokens", "generated_tokens"):
            result[key] = int(value)
        elif key in ("prompt", "generation"):
            result[f"{key}_tokens_per_s"] = float(value)
        elif key == "load":
            result["load_ms"] = float(value.rstrip("s")) * 1000.0
    return result


def main() -> int:
    if subprocess.run(["pgrep", "-x", "llama-cli"], capture_output=True).returncode == 0:
        print("refusing to run: a llama-cli process is already active", file=sys.stderr)
        return 2

    before = {
        "swap_used_mb": swap_used_mb(),
        "free_percent": free_percent(),
        "vm_stat": vm_stat(),
    }
    (OUT / "vm_stat_before.txt").write_text(before["vm_stat"], encoding="utf-8")

    peak = {"rss_kb": 0}
    stop = threading.Event()

    def sampler() -> None:
        while not stop.is_set():
            peak["rss_kb"] = max(peak["rss_kb"], llama_cli_rss_kb())
            stop.wait(0.1)

    thread = threading.Thread(target=sampler, name="m6-rss-sampler", daemon=True)
    started = time.monotonic()
    thread.start()
    with (OUT / "stdout.log").open("w", encoding="utf-8") as out_handle, (
        OUT / "stderr.log"
    ).open("w", encoding="utf-8") as err_handle:
        proc = subprocess.Popen(CMD, stdout=out_handle, stderr=err_handle)
        returncode = proc.wait()
    wall_s = time.monotonic() - started
    stop.set()
    thread.join(timeout=2.0)

    after = {
        "swap_used_mb": swap_used_mb(),
        "free_percent": free_percent(),
        "vm_stat": vm_stat(),
    }
    (OUT / "vm_stat_after.txt").write_text(after["vm_stat"], encoding="utf-8")

    stdout = (OUT / "stdout.log").read_text(encoding="utf-8")
    stderr = (OUT / "stderr.log").read_text(encoding="utf-8")
    measured = parse_metrics_line(stdout)
    done = re.search(r"\[done\] wall=([\d.]+)s exit=(\d+)", stdout)
    answer_match = re.search(
        r"\[model\] Streaming output\.\.\.\n(.*?)\n\n\[done\]", stdout, re.S
    )
    leftovers = subprocess.run(
        ["pgrep", "-x", "llama-cli"], capture_output=True, text=True
    ).stdout.strip()

    metrics = {
        "run_id": "m6_cli_metrics_run_2026-12-09",
        "date_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "model": "qwen2.5-0.5b-instruct-q4_k_m.gguf",
        "backend": "cli",
        "command": CMD[1:],
        "prompt": PROMPT,
        "params": {
            "context_size": 1024,
            "threads": 2,
            "batch_size": 64,
            "max_tokens": 48,
            "timeout_s": 30,
            "temperature": 0.0,
            "top_p": 1.0,
            "seed": 42,
        },
        "exit_code": returncode,
        "process_wall_s": round(wall_s, 3),
        "reported_wall_s": float(done.group(1)) if done else None,
        "peak_rss_kb": peak["rss_kb"],
        "peak_rss_mib": round(peak["rss_kb"] / 1024, 2),
        "swap_before_mb": before["swap_used_mb"],
        "swap_after_mb": after["swap_used_mb"],
        "swap_delta_mb": round(after["swap_used_mb"] - before["swap_used_mb"], 2),
        "memory_free_percent_before": before["free_percent"],
        "memory_free_percent_after": after["free_percent"],
        "prompt_tokens": measured.get("prompt_tokens"),
        "generated_tokens": measured.get("generated_tokens"),
        "prompt_tokens_per_s": measured.get("prompt_tokens_per_s"),
        "generation_tokens_per_s": measured.get("generation_tokens_per_s"),
        "load_ms": measured.get("load_ms"),
        "answer": answer_match.group(1).strip() if answer_match else None,
        "llama_cli_leftover_pids": leftovers,
        "warnings": [
            line for line in stderr.splitlines() if line.startswith("[stderr]")
        ],
    }
    (OUT / "metrics.json").write_text(
        json.dumps(metrics, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(metrics, ensure_ascii=False, indent=2))
    return returncode


if __name__ == "__main__":
    raise SystemExit(main())
