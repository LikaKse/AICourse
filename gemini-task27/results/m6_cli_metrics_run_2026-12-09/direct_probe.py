#!/usr/bin/env python3
"""M6: one controlled CLI run that keeps raw stdout/stderr.

Uses the real LocalLLM backend (same command builder, process manager, parser)
so the unmodified llama-cli logs are available for inspection.  One request,
same limits as the console demo.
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
sys.path.insert(0, str(OUT.parents[1]))

from config import DEFAULT_PATHS  # noqa: E402
from local_llm import GenerationRequest, LocalLLM  # noqa: E402

PROMPT = "Что такое локальная языковая модель? Ответь одним предложением."
REQUEST = GenerationRequest(
    prompt=PROMPT,
    context_size=1024,
    threads=2,
    batch_size=64,
    max_tokens=48,
    timeout=30.0,
)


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
    match = re.search(
        r"System-wide memory free percentage: (\d+)%",
        proc.stdout + proc.stderr,
    )
    return int(match.group(1)) if match else None


def llama_cli_rss_kb() -> int:
    proc = sh(["ps", "-Ao", "pid=,rss=,comm="])
    total = 0
    for line in proc.stdout.splitlines():
        parts = line.strip().split(None, 2)
        if len(parts) == 3 and parts[2].rsplit("/", 1)[-1] == "llama-cli":
            total += int(parts[1])
    return total


def main() -> int:
    if sh(["pgrep", "-x", "llama-cli"]).returncode == 0:
        raise SystemExit("refusing to run: llama-cli already active")

    llm = LocalLLM(paths=DEFAULT_PATHS)
    report = llm.preflight()
    for line in report.status_lines():
        print(line)
    if not report.ok:
        raise SystemExit("preflight failed")

    swap_before = swap_used_mb()
    free_before = free_percent()
    peak = {"rss_kb": 0}
    stop = threading.Event()

    def sampler() -> None:
        while not stop.is_set():
            peak["rss_kb"] = max(peak["rss_kb"], llama_cli_rss_kb())
            stop.wait(0.1)

    stream = (OUT / "answer_stream.txt").open("w", encoding="utf-8")

    def on_text(text: str) -> None:
        stream.write(text)
        stream.flush()

    thread = threading.Thread(target=sampler, name="m6-rss-sampler", daemon=True)
    started = time.monotonic()
    thread.start()
    try:
        result = llm.generate(REQUEST, on_text=on_text, on_status=lambda m: None)
    finally:
        stream.close()
        stop.set()
        thread.join(timeout=2.0)
    wall_s = time.monotonic() - started

    (OUT / "raw_stdout.txt").write_text(result.stdout, encoding="utf-8")
    (OUT / "raw_stderr.txt").write_text(result.stderr, encoding="utf-8")
    perf = result.perf
    summary = {
        "date_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "prompt": PROMPT,
        "params": {
            "context_size": 1024,
            "threads": 2,
            "batch_size": 64,
            "max_tokens": 48,
            "timeout_s": 30,
        },
        "exit_code": result.returncode,
        "app_wall_s": round(result.wall_s, 3),
        "outer_wall_s": round(wall_s, 3),
        "peak_rss_kb": peak["rss_kb"],
        "swap_before_mb": swap_before,
        "swap_after_mb": swap_used_mb(),
        "memory_free_percent_before": free_before,
        "memory_free_percent_after": free_percent(),
        "perf": None
        if perf is None
        else {
            "load_ms": perf.load_ms,
            "prompt_tokens": perf.prompt_tokens,
            "prompt_eval_ms": perf.prompt_eval_ms,
            "prompt_tokens_per_s": perf.prompt_tokens_per_s,
            "eval_runs": perf.eval_runs,
            "eval_ms": perf.eval_ms,
            "generated_tokens": perf.generated_tokens,
            "generation_tokens_per_s": perf.generation_tokens_per_s,
        },
        "raw_stdout_bytes": len(result.stdout.encode()),
        "raw_stderr_bytes": len(result.stderr.encode()),
        "leftover_pids": sh(["pgrep", "-x", "llama-cli"]).stdout.strip(),
    }
    (OUT / "direct_metrics.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
