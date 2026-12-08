#!/usr/bin/env python3
"""One context-size run for the Qwen2.5-1.5B context sweep.

The runner is deliberately conservative: it verifies hashes, recounts the
prompt with the native tokenizer, samples swap/free pages/pressure, and kills
the process group on timeout or memory-guard violation.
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

ROOT = Path(__file__).resolve().parents[2]
EXPECTED_CLI_SHA256 = (
    "66c7f7e380e4c197664512812544ef645255550fe0d053cb568acaadf990f9cc"
)
EXPECTED_MODEL_SHA256 = (
    "6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e"
)
MAX_SWAP_GROWTH_MB = 512.0
MIN_SWAP_FREE_MB = 128.0
MIN_FREE_PAGES = 8192
CRITICAL_PRESSURE_LEVEL = 2
QUESTION_MARKER = "Question: Based on the project documentation above"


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


def count_tokens(path: Path, tokenizer: Path, model: Path) -> int:
    proc = subprocess.run(
        [str(tokenizer), "-m", str(model), "-f", str(path), "--ids"],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise SystemExit(f"tokenizer failed: {proc.stderr[-500:]}")
    try:
        ids = json.loads(proc.stdout.strip())
    except json.JSONDecodeError as exc:
        raise SystemExit(f"tokenizer output not a list: {exc}") from exc
    if not isinstance(ids, list) or not ids:
        raise SystemExit("tokenizer returned empty/non-list output")
    return len(ids)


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
    }
    mapping = {
        "Pages free": "free_pages",
        "Pages active": "active_pages",
        "Pages inactive": "inactive_pages",
        "Pages wired down": "wired_pages",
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


def extract_answer(response_text: str) -> str:
    if QUESTION_MARKER not in response_text:
        return ""
    body = response_text.rsplit(QUESTION_MARKER, 1)[1]
    body = body.split("\n\n[ Prompt:", 1)[0]
    return body.strip() + ("\n" if body.strip() else "")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--context-size", type=int, required=True)
    parser.add_argument("--prompt", required=True)
    parser.add_argument("--expected-prompt-tokens", type=int, required=True)
    parser.add_argument("--expected-prompt-sha256", required=True)
    parser.add_argument("--output-tokens", type=int, default=128)
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--batch-size", type=int, default=64)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--temperature", type=float, default=0.0)
    parser.add_argument("--top-p", type=float, default=1.0)
    parser.add_argument("--timeout", type=float, default=180.0)
    parser.add_argument("--out-prefix", required=True)
    args = parser.parse_args()

    cli = ROOT / "runtime" / "llama-b13044-bin-macos-x64" / "llama-cli"
    tokenizer = (
        ROOT / "runtime" / "llama-b13044-bin-macos-x64" / "llama-tokenize"
    )
    model = (
        ROOT
        / "quarantine"
        / "models"
        / "model_a"
        / "qwen2.5-1.5b-instruct-q4_k_m.gguf"
    )
    prompt = Path(args.prompt)
    prefix = Path(args.out_prefix)
    response_path = prefix.with_suffix(".response.txt")
    stderr_path = prefix.with_suffix(".stderr.log")
    time_path = prefix.with_suffix(".time.txt")
    metrics_path = prefix.with_suffix(".metrics.json")
    samples_path = prefix.with_suffix(".memory_samples.jsonl")
    answer_path = prefix.with_suffix(".answer.txt")
    for path in (
        response_path,
        stderr_path,
        time_path,
        metrics_path,
        samples_path,
        answer_path,
    ):
        if path.exists():
            raise SystemExit(f"refusing to overwrite {path}")

    for path, label in (
        (cli, "llama-cli"),
        (tokenizer, "llama-tokenize"),
        (model, "model A"),
        (prompt, "prompt"),
    ):
        if not path.is_file() or path.is_symlink():
            raise SystemExit(f"{label} missing or symlinked: {path}")
    if sha256_file(cli) != EXPECTED_CLI_SHA256:
        raise SystemExit("llama-cli hash mismatch")
    if sha256_file(model) != EXPECTED_MODEL_SHA256:
        raise SystemExit("model A hash mismatch")
    if sha256_file(prompt) != args.expected_prompt_sha256:
        raise SystemExit("prompt hash mismatch")

    prompt_tokens = count_tokens(prompt, tokenizer, model)
    if prompt_tokens != args.expected_prompt_tokens:
        raise SystemExit(
            f"prompt token mismatch: expected {args.expected_prompt_tokens}, "
            f"got {prompt_tokens}"
        )
    if prompt_tokens + args.output_tokens > args.context_size:
        raise SystemExit(
            f"prompt does not fit: {prompt_tokens} + {args.output_tokens} > "
            f"{args.context_size}"
        )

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
    peak_swap = baseline_swap
    min_free_pages = vm_before["free_pages"]
    max_pressure = pressure_before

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
                peak_swap = max(peak_swap, used)
                if used - baseline_swap >= MAX_SWAP_GROWTH_MB:
                    memory_stop = True
                    stop_reason = "swap_growth"
                    break
            if swap["free_mb"] is not None and swap["free_mb"] < MIN_SWAP_FREE_MB:
                memory_stop = True
                stop_reason = "swap_exhausted"
                break
            if pressure is not None:
                max_pressure = max(max_pressure or pressure, pressure)
                if pressure >= CRITICAL_PRESSURE_LEVEL:
                    memory_stop = True
                    stop_reason = "pressure_warning"
                    break
            free_pages = vm["free_pages"]
            if free_pages is not None:
                min_free_pages = (
                    free_pages
                    if min_free_pages is None
                    else min(min_free_pages, free_pages)
                )
                if free_pages < MIN_FREE_PAGES:
                    memory_stop = True
                    stop_reason = "low_free_pages"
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
    response_text = response_path.read_text(encoding="utf-8", errors="replace")
    answer = extract_answer(response_text)
    answer_path.write_text(answer, encoding="utf-8")
    answer_tokens = None
    if answer.strip():
        try:
            answer_tokens = count_tokens(answer_path, tokenizer, model)
        except SystemExit:
            answer_tokens = None
    metrics = {
        "context_size": args.context_size,
        "prompt_tokens": prompt_tokens,
        "prompt_sha256": args.expected_prompt_sha256,
        "output_tokens_limit": args.output_tokens,
        "command": command,
        "env": env,
        "exit_code": exit_code,
        "timed_out": timed_out,
        "memory_stop": memory_stop,
        "stop_reason": stop_reason,
        "wall_s": wall_s,
        "time": time_metrics,
        "timings": timings,
        "generated_tokens_proxy": answer_tokens,
        "generated_tokens_exact": (
            args.output_tokens
            if answer_tokens == args.output_tokens
            else None
        ),
        "generated_tokens_source": (
            "re-tokenized visible answer (proxy); llama-cli does not print a count"
        ),
        "swap_before": swap_before,
        "swap_after": swap_after,
        "swap_peak_sampled_mb": peak_swap,
        "swap_growth_mb": (
            swap_after["used_mb"] - baseline_swap
            if swap_after["used_mb"] is not None and baseline_swap is not None
            else None
        ),
        "vm_before": vm_before,
        "vm_after": vm_after,
        "min_free_pages": min_free_pages,
        "max_pressure_level": max_pressure,
        "pressure_level_before": pressure_before,
        "pressure_level_after": pressure_after,
        "memory_pressure_before_tail": pressure_text_before,
        "memory_pressure_after_tail": pressure_text_after,
        "samples": len(samples),
        "cli_sha256": sha256_file(cli),
        "model_sha256": sha256_file(model),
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
