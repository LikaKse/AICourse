#!/usr/bin/env python3
"""One-shot, bounded, CPU-only llama-cli run for the manual Day26 check.

This is not the production runner. It only launches llama-cli directly with
explicit, conservative flags, enforces a wall-clock timeout, and records raw
stdout/stderr plus /usr/bin/time -l metrics.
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
EXPECTED_MODEL_SHA256 = (
    "6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e"
)
EXPECTED_MODEL_SIZE = 1_117_320_736


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def swap_usage() -> str:
    try:
        return subprocess.run(
            ["/usr/sbin/sysctl", "vm.swapusage"],
            capture_output=True,
            text=True,
            check=False,
        ).stdout.strip()
    except OSError:
        return ""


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


def parse_llama_perf(path: Path) -> dict[str, float | int | None]:
    result: dict[str, float | int | None] = {
        "load_ms": None,
        "prompt_eval_ms": None,
        "prompt_tokens": None,
        "prompt_tokens_per_s": None,
        "eval_ms": None,
        "generated_tokens": None,
        "generated_tokens_per_s": None,
        "total_ms": None,
    }
    if not path.is_file():
        return result
    text = path.read_text(encoding="utf-8", errors="replace")
    patterns = {
        "load_ms": r"load time\s*=\s*([0-9.]+)\s*ms",
        "prompt_eval_ms": r"prompt eval time\s*=\s*([0-9.]+)\s*ms",
        "eval_ms": r"(?<!prompt )eval time\s*=\s*([0-9.]+)\s*ms",
        "total_ms": r"total time\s*=\s*([0-9.]+)\s*ms",
    }
    for key, pattern in patterns.items():
        found = re.search(pattern, text)
        if found:
            result[key] = float(found.group(1))
    prompt = re.search(
        r"prompt eval time\s*=\s*[0-9.]+\s*ms\s*/\s*(\d+)\s*tokens?"
        r"\s*\(\s*[0-9.]+\s*ms per token,\s*([0-9.]+)\s*tokens per second\)",
        text,
    )
    if prompt:
        result["prompt_tokens"] = int(prompt.group(1))
        result["prompt_tokens_per_s"] = float(prompt.group(2))
    generated = re.search(
        r"(?<!prompt )eval time\s*=\s*[0-9.]+\s*ms\s*/\s*(\d+)\s*runs?"
        r"\s*\(\s*[0-9.]+\s*ms per token,\s*([0-9.]+)\s*tokens per second\)",
        text,
    )
    if generated:
        result["generated_tokens"] = int(generated.group(1))
        result["generated_tokens_per_s"] = float(generated.group(2))
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cli", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--prompt", required=True)
    parser.add_argument("--out-prefix", required=True)
    parser.add_argument("--timeout", type=float, default=300.0)
    parser.add_argument("--context-size", type=int, default=2048)
    parser.add_argument("--output-tokens", type=int, default=320)
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--batch-size", type=int, default=128)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--temperature", type=float, default=0.0)
    parser.add_argument("--top-p", type=float, default=1.0)
    args = parser.parse_args()

    cli = Path(args.cli)
    model = Path(args.model)
    prompt = Path(args.prompt)
    prefix = Path(args.out_prefix)
    response_path = prefix.with_suffix(".response.txt")
    stderr_path = prefix.with_suffix(".stderr.log")
    time_path = prefix.with_suffix(".time.txt")
    metrics_path = prefix.with_suffix(".metrics.json")
    for path in (response_path, stderr_path, time_path, metrics_path):
        if path.exists():
            raise SystemExit(f"refusing to overwrite {path}")

    if not cli.is_file() or cli.is_symlink():
        raise SystemExit("llama-cli missing or symlinked")
    if not model.is_file() or model.is_symlink():
        raise SystemExit("model missing or symlinked")
    if not prompt.is_file() or prompt.is_symlink():
        raise SystemExit("prompt missing or symlinked")
    if sha256_file(cli) != EXPECTED_CLI_SHA256:
        raise SystemExit("llama-cli hash mismatch")
    if sha256_file(model) != EXPECTED_MODEL_SHA256:
        raise SystemExit("model hash mismatch")
    if model.stat().st_size != EXPECTED_MODEL_SIZE:
        raise SystemExit("model size mismatch")

    command = [
        "/usr/bin/time",
        "-l",
        "-o",
        str(time_path),
        str(cli),
        "-m",
        str(model),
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
        # b13044 llama-cli rejects -no-cnv (it belongs to llama-completion);
        # --single-turn exits after the first conversation turn.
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
    swap_before = swap_usage()
    started = time.monotonic()
    timed_out = False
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
        try:
            exit_code = proc.wait(timeout=args.timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except OSError:
                proc.kill()
            try:
                exit_code = proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                exit_code = None
    wall_s = time.monotonic() - started
    swap_after = swap_usage()

    time_metrics = parse_time_file(time_path)
    perf = parse_llama_perf(stderr_path)
    metrics = {
        "command": command,
        "env": env,
        "exit_code": exit_code,
        "timed_out": timed_out,
        "wall_s": wall_s,
        "time": time_metrics,
        "llama_perf": perf,
        "swap_before": swap_before,
        "swap_after": swap_after,
        "prompt_sha256": sha256_file(prompt),
        "cli_sha256": sha256_file(cli),
        "model_sha256": sha256_file(model),
        "model_size": model.stat().st_size,
    }
    metrics_path.write_text(
        json.dumps(metrics, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(metrics, indent=2, ensure_ascii=False))
    if timed_out:
        return 124
    return exit_code if isinstance(exit_code, int) else 1


if __name__ == "__main__":
    sys.exit(main())
