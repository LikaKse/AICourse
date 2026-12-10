"""Day29 M3 smoke tests: real llama-cli runs, one process at a time.

This is the first stage allowed to execute a model.  Scope is intentionally
small (4 runs): validate chat template application, streaming/TTFT detection,
llama.cpp timing parsing, RSS sampling and the memory guard on all three
models.  The 120-run matrix is a later stage.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import pty
import re
import struct
import subprocess
import termios
import sys
import threading
import time
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

import config
import evaluation
import experiment
import memory_guard
import metrics
import models
import prompts
import safeio

SMOKE_RUNS = (
    {
        "id": "S1",
        "model_key": "smollm2-360m-instruct-q4_k_m",
        "context_size": 1024,
        "prompt_id": "P1",
        "question_id": "q01_mcp_servers",
        "top_k": 1,
    },
    {
        "id": "S2",
        "model_key": "qwen2.5-0.5b-instruct-q4_k_m",
        "context_size": 1024,
        "prompt_id": "P1",
        "question_id": "q01_mcp_servers",
        "top_k": 1,
    },
    {
        "id": "S3",
        "model_key": "qwen2.5-0.5b-instruct-q4_k_m",
        "context_size": 2048,
        "prompt_id": "P2",
        "question_id": "q01_mcp_servers",
        "top_k": 5,
    },
    {
        "id": "S4",
        "model_key": "qwen2.5-0.5b-instruct-q8_0",
        "context_size": 1024,
        "prompt_id": "P1",
        "question_id": "q01_mcp_servers",
        "top_k": 1,
    },
    {
        "id": "S5",
        "model_key": "qwen2.5-0.5b-instruct-q4_k_m",
        "context_size": 2048,
        "prompt_id": "P1",
        "question_id": "q01_mcp_servers",
        "top_k": 5,
    },
)

LLAMA_ENV = {
    "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
    "LANG": "C",
    "LC_ALL": "C",
    "TZ": "UTC",
    "HOME": str(Path.home()),
}


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def utc_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def build_command(
    spec: models.ModelSpec,
    *,
    prompt_file: Path,
    system_prompt: str,
    context_size: int,
) -> list[str]:
    return [
        str(config.LLAMA_CLI),
        "-m",
        str(spec.local_path),
        "-f",
        str(prompt_file),
        "-sys",
        system_prompt,
        "-n",
        str(config.MAX_OUTPUT_TOKENS),
        "-c",
        str(context_size),
        "-t",
        str(config.THREADS),
        "-b",
        str(config.BATCH_SIZE),
        "--seed",
        str(config.SEED),
        "--temp",
        f"{config.TEMPERATURE}",
        "--top-p",
        f"{config.TOP_P}",
        "--log-verbosity",
        "4",
        "--no-display-prompt",
        "--single-turn",
        "--perf",
        "--show-timings",
        "-ngl",
        "0",
    ]


TRUNCATED_MARKER = b"(truncated)"
ANSI_BYTES = re.compile(rb"\x1b\[[0-9;]*[A-Za-z]")
ANSI_TEXT = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def strip_ansi_bytes(data: bytes) -> bytes:
    return ANSI_BYTES.sub(b"", data)


def strip_ansi_text(text: str) -> str:
    return ANSI_TEXT.sub("", text)


SERVICE_PREFIXES = (
    b"[ Prompt:",
    b"Exiting...",
    b"available commands",
    b"build      :",
    b"model      :",
    b"ftype      :",
    b"modalities :",
    b"llama_",
    b"slot ",
    b"load time",
    b"print_timing",
)


def echo_end(buffer: bytes, user_prompt: bytes) -> int | None:
    """End offset of the echoed user prompt, including the truncation marker."""

    index = buffer.find(user_prompt)
    if index >= 0:
        return index + len(user_prompt)
    marker = buffer.find(TRUNCATED_MARKER)
    if marker >= 0:
        return marker + len(TRUNCATED_MARKER)
    return None


def answer_offset(buffer: bytes, user_prompt: bytes) -> int | None:
    """Offset of the first non-whitespace byte after the echoed prompt."""

    position = echo_end(buffer, user_prompt)
    if position is None:
        return None
    while position < len(buffer) and buffer[position : position + 1] in b" \t\r\n":
        position += 1
    return position if position < len(buffer) else None


def first_generation_offset(buffer: bytes, user_prompt: bytes) -> int | None:
    """First generation byte after the echo, ignoring llama-cli service text.

    Partial service prefixes are ignored until they can be distinguished from
    model text.  Returns ``None`` while only banner/timing/prompt data exists.
    """

    normalized = strip_ansi_bytes(buffer.replace(b"\r\n", b"\n"))
    position = answer_offset(normalized, user_prompt)
    if position is None:
        return None
    candidate = normalized[position:]
    for prefix in SERVICE_PREFIXES:
        if candidate.startswith(prefix):
            return None
        if prefix.startswith(candidate):
            return None
    return position


def ttft_validation(
    candidate_ms: float | None,
    *,
    returncode: int,
    timed_out: bool,
    guard_stopped: bool,
    completion_tokens: int | None,
    answer: str,
) -> tuple[bool, str | None]:
    """Reject fictitious TTFT values from failed/empty runs."""

    if candidate_ms is None:
        return False, "no_candidate"
    if timed_out:
        return False, "timeout"
    if guard_stopped:
        return False, "guard_stop"
    if returncode != 0:
        return False, "nonzero_exit"
    if not completion_tokens or completion_tokens <= 0:
        return False, "no_completion_tokens"
    if not answer.strip():
        return False, "empty_answer"
    return True, None


def extract_answer(stdout: str, user_prompt: str) -> str:
    index = stdout.find(user_prompt)
    if index >= 0:
        tail = stdout[index + len(user_prompt) :]
    else:
        marker = stdout.find("(truncated)")
        if marker < 0:
            return ""
        tail = stdout[marker + len("(truncated)") :]
    cut = len(tail)
    for marker in ("\n\n[ Prompt:", "\n[ Prompt:", "\nExiting...", "\n\nExiting..."):
        position = tail.find(marker)
        if position >= 0:
            cut = min(cut, position)
    return tail[:cut].strip()


class RunArtifacts:
    ARTIFACT_NAMES = (
        "system.txt",
        "prompt_user.txt",
        "command.txt",
        "stdout.txt",
        "stderr.txt",
        "answer.txt",
        "metrics.json",
    )

    def __init__(self, run_dir: Path, *, root: Path | None = None) -> None:
        self.run_dir = config.ensure_writable(run_dir)
        self.root = config.ensure_writable(root or run_dir.parent)
        safeio.ensure_dir(self.run_dir, root=self.root)
        # Fail before any model spawn if an artifact path is a symlink,
        # hard link or escapes the root.
        for name in self.ARTIFACT_NAMES:
            safeio.assert_safe_path(
                self.run_dir / name, root=self.root, reject_hardlink=True
            )

    def write_text(self, name: str, text: str) -> Path:
        return safeio.write_text(
            self.run_dir / name, text, root=self.root
        )


def _rss_kb() -> int | None:
    result = memory_guard._run_command(["ps", "-Ao", "pid=,rss=,comm="])
    if not result.ok:
        return None
    total = 0
    for line in result.stdout.splitlines():
        parts = line.strip().split(None, 2)
        if len(parts) != 3:
            return None
        try:
            rss = int(parts[1])
        except ValueError:
            return None
        if parts[2].rsplit("/", 1)[-1] == "llama-cli":
            total += rss
    return total


def _stop_process(proc: subprocess.Popen) -> memory_guard.TerminationResult:
    """Terminate the group, wait for the leader, then verify with a new scan."""

    group = memory_guard.terminate_group(proc.pid)
    wait_ok = True
    wait_error: str | None = None
    try:
        proc.wait(timeout=30)
    except subprocess.TimeoutExpired:
        wait_ok = False
        wait_error = "proc.wait timeout"

    scan = memory_guard.scan_llama_processes()
    problems: list[str] = []
    remaining = list(group.remaining)
    if group.status == "termination_failed":
        problems.append(group.detail)
    if not wait_ok:
        problems.append(wait_error or "proc.wait failed")
    if not scan.ok:
        problems.append(scan.error or "post-stop ps failed")
    elif scan.processes:
        problems.append(
            "llama processes remain: " + json.dumps(list(scan.processes), ensure_ascii=False)
        )
        remaining.extend(item["pid"] for item in scan.processes)

    if problems:
        return replace(
            group,
            status="termination_failed",
            remaining=tuple(sorted(set(remaining))),
            detail="; ".join(part for part in problems if part),
        )
    return group


def _early_failure(
    run: dict,
    spec,
    artifacts: "RunArtifacts",
    reason: str,
    errors: list[str],
    questions: dict,
    item: dict,
) -> dict:
    """Fail-closed result when the model must not be started at all."""

    artifacts.write_text("stdout.txt", "")
    artifacts.write_text("stderr.txt", "")
    artifacts.write_text("answer.txt", "")
    quality = evaluation.evaluate_answer(
        "",
        rubric=evaluation.DEFAULT_RUBRIC,
        question_id=run["question_id"],
        execution_validity=False,
        stop_reason=reason,
        prompt_id=run["prompt_id"],
        evidence_texts=[chunk.text for chunk in item["evidence"]],
    )
    question_text = evaluation.local_question(run["question_id"], item["question"])
    user_prompt_for_hash = prompts.build_user_prompt(question_text, item["evidence"])
    prompt_for_hash = prompts.render_chatml(
        prompts.PROMPT_SYSTEMS[run["prompt_id"]], user_prompt_for_hash
    )
    result = {
        "run_id": run["id"],
        "started_at_utc": utc_now(),
        "model_key": spec.key,
        "model_sha256": spec.expected_sha256,
        "context_size": run["context_size"],
        "prompt_id": run["prompt_id"],
        "question_id": run["question_id"],
        "top_k": run["top_k"],
        "eval_version": evaluation.EVAL_VERSION,
        "rubric_sha256": evaluation.rubric_sha256(),
        "prompt_sha256": prompts.prompt_sha256(prompt_for_hash),
        "system_prompt_sha256": prompts.prompt_sha256(
            prompts.PROMPT_SYSTEMS[run["prompt_id"]]
        ),
        "user_prompt_sha256": prompts.prompt_sha256(user_prompt_for_hash),
        "command": None,
        "env": sorted(LLAMA_ENV),
        "params": {
            "max_output_tokens": config.MAX_OUTPUT_TOKENS,
            "temperature": config.TEMPERATURE,
            "top_p": config.TOP_P,
            "seed": config.SEED,
            "threads": config.THREADS,
            "batch_size": config.BATCH_SIZE,
            "context_size": run["context_size"],
            "timeout_s": config.GENERATION_TIMEOUT_S,
        },
        "exit_code": None,
        "stop_reason": reason,
        "status": "failed",
        "failure_reason": reason,
        "guard": {
            "stop_reason": None,
            "violations": [reason],
            "pre_sample_ok": False,
            "post_sample_ok": False,
            "observability_warning": list(errors),
            "stop_requested": True,
            "termination": None,
            "samples": [],
            "baseline": None,
        },
        "wall_s": 0.0,
        "ttft_ms": None,
        "ttft_candidate_ms": None,
        "ttft_method": None,
        "ttft_invalid_reason": reason,
        "ttft_minus_prefill_ms": None,
        "first_stdout_ms": None,
        "prompt_tokens": None,
        "completion_tokens": None,
        "prompt_eval_ms": None,
        "eval_ms": None,
        "prompt_tokens_per_s": None,
        "generation_tokens_per_s": None,
        "timings_source": None,
        "peak_rss_kb": None,
        "swap_before_mb": None,
        "swap_after_mb": None,
        "swap_delta_mb": None,
        "memory_before": None,
        "memory_after": None,
        "answer": "",
        "answer_chars": 0,
        "quality": quality,
        "artifacts": {
            "command": str((artifacts.run_dir / "command.txt").relative_to(config.PROJECT_ROOT)),
            "stdout": str((artifacts.run_dir / "stdout.txt").relative_to(config.PROJECT_ROOT)),
            "stderr": str((artifacts.run_dir / "stderr.txt").relative_to(config.PROJECT_ROOT)),
            "answer": str((artifacts.run_dir / "answer.txt").relative_to(config.PROJECT_ROOT)),
            "metrics": str((artifacts.run_dir / "metrics.json").relative_to(config.PROJECT_ROOT)),
        },
    }
    artifacts.write_text(
        "metrics.json",
        json.dumps(result, ensure_ascii=False, indent=2) + "\n",
    )
    return result


def run_one(
    run: dict,
    evidence: dict,
    questions: dict,
    run_dir: Path,
    stop_event: threading.Event | None = None,
    *,
    root: Path | None = None,
) -> dict:
    spec = config.MODEL_SPECS_BY_KEY[run["model_key"]]
    artifacts = RunArtifacts(run_dir / run["id"], root=root or run_dir)
    item = evidence[run["question_id"]]
    system_prompt = prompts.PROMPT_SYSTEMS[run["prompt_id"]]
    question_text = evaluation.local_question(
        run["question_id"], item["question"]
    )
    user_prompt = prompts.build_user_prompt(question_text, item["evidence"])

    artifacts.write_text("system.txt", system_prompt)
    prompt_file = artifacts.write_text("prompt_user.txt", user_prompt)

    command = build_command(
        spec,
        prompt_file=prompt_file,
        system_prompt=system_prompt,
        context_size=run["context_size"],
    )
    artifacts.write_text("command.txt", "\n".join(command) + "\n")

    pre_sample = memory_guard.collect_memory()
    if not pre_sample.ok or pre_sample.sample is None:
        return _early_failure(
            run,
            spec,
            artifacts,
            "pre_sample_failed",
            list(pre_sample.errors),
            questions,
            item,
        )
    scan = memory_guard.scan_llama_processes()
    if not scan.ok:
        return _early_failure(
            run,
            spec,
            artifacts,
            "process_scan_failed",
            [scan.error or "process scan failed"],
            questions,
            item,
        )
    if scan.processes:
        return _early_failure(
            run,
            spec,
            artifacts,
            "llama_process_active",
            [json.dumps(list(scan.processes), ensure_ascii=False)],
            questions,
            item,
        )

    baseline = pre_sample.sample
    started = time.monotonic()
    state = {
        "ttft_ms": None,
        "ttft_method": None,
        "ttft_candidate_ms": None,
        "first_stdout_ms": None,
        "answer_start": None,
        "guard_stop": False,
        "guard_reason": None,
        "guard_violations": [],
        "timed_out": False,
        "external_signal": False,
        "pre_sample_ok": True,
        "termination": None,
    }
    stdout_buffer = bytearray()
    stderr_buffer = bytearray()
    lock = threading.Lock()
    prompt_bytes = user_prompt.encode("utf-8")

    def read_stream(stream, target: bytearray, is_stdout: bool = False) -> None:
        while True:
            chunk = stream.read(4096)
            if not chunk:
                break
            with lock:
                target.extend(chunk)
        try:
            stream.close()
        except OSError:
            pass

    def read_fd(fd: int, target: bytearray) -> None:
        while True:
            try:
                chunk = os.read(fd, 4096)
            except OSError:
                break
            if not chunk:
                break
            with lock:
                target.extend(chunk)
                now = time.monotonic()
                if state["first_stdout_ms"] is None:
                    state["first_stdout_ms"] = round((now - started) * 1000, 3)
                if state["ttft_ms"] is None:
                    normalized = strip_ansi_bytes(
                        bytes(target).replace(b"\r\n", b"\n")
                    )
                    offset = first_generation_offset(normalized, prompt_bytes)
                    if offset is not None:
                        state["answer_start"] = offset
                        state["ttft_candidate_ms"] = round((now - started) * 1000, 3)
                        state["ttft_ms"] = state["ttft_candidate_ms"]
                        state["ttft_method"] = (
                            "prompt_echo"
                            if prompt_bytes in normalized
                            else "truncated_echo"
                        )
        try:
            os.close(fd)
        except OSError:
            pass

    peak = {"rss_kb": None}
    sampler_stop = threading.Event()

    def sampler() -> None:
        while not sampler_stop.is_set():
            value = _rss_kb()
            if value is not None:
                current = peak["rss_kb"]
                peak["rss_kb"] = value if current is None else max(current, value)
            sampler_stop.wait(0.1)

    master_fd, slave_fd = pty.openpty()
    fcntl.ioctl(
        slave_fd,
        termios.TIOCSWINSZ,
        struct.pack("HHHH", 200, 4096, 0, 0),
    )
    try:
        proc = subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=slave_fd,
            stderr=subprocess.PIPE,
            start_new_session=True,
            env=dict(LLAMA_ENV),
        )
    except OSError as exc:
        os.close(master_fd)
        os.close(slave_fd)
        return _early_failure(
            run, spec, artifacts, "spawn_failed", [str(exc)], questions, item
        )
    os.close(slave_fd)
    stdout_thread = threading.Thread(
        target=read_fd, args=(master_fd, stdout_buffer), daemon=True
    )
    stderr_thread = threading.Thread(
        target=read_stream, args=(proc.stderr, stderr_buffer, False), daemon=True
    )
    rss_thread = threading.Thread(target=sampler, daemon=True)
    stdout_thread.start()
    stderr_thread.start()
    rss_thread.start()

    guard_samples: list[dict] = []
    try:
        while proc.poll() is None:
            elapsed = time.monotonic() - started
            if stop_event is not None and stop_event.is_set():
                state["external_signal"] = True
                state["termination"] = _stop_process(proc)
                break
            if elapsed >= config.GENERATION_TIMEOUT_S:
                state["timed_out"] = True
                state["termination"] = _stop_process(proc)
                break
            current = memory_guard.collect_memory()
            verdict = memory_guard.evaluate(
                current, phase="runtime", baseline=baseline
            )
            sample_dict = (
                current.sample.to_dict() if current.sample is not None else None
            )
            guard_samples.append(
                {
                    "t_s": round(elapsed, 3),
                    "ok": current.ok,
                    "errors": list(current.errors),
                    "sample": sample_dict,
                }
            )
            if not verdict.ok:
                state["guard_stop"] = True
                state["guard_reason"] = verdict.violations[0]
                state["guard_violations"] = list(verdict.violations)
                state["termination"] = _stop_process(proc)
                break
            time.sleep(config.GUARD_SAMPLE_INTERVAL_S)
    finally:
        if proc.poll() is None and state["termination"] is None:
            state["termination"] = _stop_process(proc)
        if state["termination"] is None:
            try:
                returncode = proc.wait(timeout=30)
            except subprocess.TimeoutExpired:
                returncode = None
                state["termination"] = memory_guard.TerminationResult(
                    "termination_failed",
                    proc.pid,
                    False,
                    False,
                    (),
                    "proc.wait timeout",
                )
        else:
            returncode = proc.returncode
        sampler_stop.set()
        stdout_thread.join(timeout=5)
        stderr_thread.join(timeout=5)
        rss_thread.join(timeout=5)

    wall_s = round(time.monotonic() - started, 3)
    stdout = (
        bytes(stdout_buffer).decode("utf-8", errors="replace").replace("\r\n", "\n")
    )
    stderr = bytes(stderr_buffer).decode("utf-8", errors="replace")
    timings = metrics.parse_print_timing(stderr)
    if timings["generated_tokens"] is None:
        timings.update(metrics.parse_print_timing(stdout))
    clean_stdout = strip_ansi_text(stdout)
    answer = extract_answer(clean_stdout, user_prompt)
    ttft_valid, ttft_invalid_reason = ttft_validation(
        state["ttft_candidate_ms"],
        returncode=returncode,
        timed_out=state["timed_out"],
        guard_stopped=state["guard_stop"],
        completion_tokens=timings["generated_tokens"],
        answer=answer,
    )
    ttft_ms = state["ttft_candidate_ms"] if ttft_valid else None
    after = memory_guard.collect_memory()
    post_sample_ok = after.ok
    observability_warning = [] if after.ok else list(after.errors)

    artifacts.write_text("stdout.txt", stdout)
    artifacts.write_text("stderr.txt", stderr)
    artifacts.write_text("answer.txt", answer + "\n")

    termination = state["termination"]
    termination_failed = termination is not None and termination.status == "termination_failed"
    stop_requested = bool(
        state["guard_stop"] or state["timed_out"] or state["external_signal"]
    )
    failure_reason = None
    if termination_failed:
        status = "failed"
        failure_reason = "termination_failed"
    elif state["guard_stop"]:
        status = "guard_interrupted"
    elif state["timed_out"]:
        status = "timeout"
    elif state["external_signal"]:
        status = "interrupted"
    elif returncode != 0:
        status = "failed"
        failure_reason = "nonzero_exit"
    elif termination is not None and not stop_requested:
        status = "data_integrity_error"
        failure_reason = "termination_without_stop_request"
    else:
        status = "completed_valid"

    stop_reason_value = metrics.classify_stop(
        returncode=returncode,
        generated_tokens=timings["generated_tokens"],
        max_output_tokens=config.MAX_OUTPUT_TOKENS,
        timed_out=state["timed_out"],
        guard_stopped=state["guard_stop"],
    )
    quality = evaluation.evaluate_answer(
        answer,
        rubric=evaluation.DEFAULT_RUBRIC,
        question_id=run["question_id"],
        execution_validity=(status == "completed_valid"),
        stop_reason=stop_reason_value,
        completion_tokens=timings["generated_tokens"],
        prompt_id=run["prompt_id"],
        evidence_texts=[chunk.text for chunk in item["evidence"]],
    )

    result = {
        "run_id": run["id"],
        "started_at_utc": utc_now(),
        "model_key": spec.key,
        "model_sha256": spec.expected_sha256,
        "context_size": run["context_size"],
        "prompt_id": run["prompt_id"],
        "question_id": run["question_id"],
        "top_k": run["top_k"],
        "eval_version": evaluation.EVAL_VERSION,
        "rubric_sha256": evaluation.rubric_sha256(),
        "prompt_sha256": prompts.prompt_sha256(
            prompts.render_chatml(system_prompt, user_prompt)
        ),
        "system_prompt_sha256": prompts.prompt_sha256(system_prompt),
        "user_prompt_sha256": prompts.prompt_sha256(user_prompt),
        "command": command,
        "env": sorted(LLAMA_ENV),
        "params": {
            "max_output_tokens": config.MAX_OUTPUT_TOKENS,
            "temperature": config.TEMPERATURE,
            "top_p": config.TOP_P,
            "seed": config.SEED,
            "threads": config.THREADS,
            "batch_size": config.BATCH_SIZE,
            "context_size": run["context_size"],
            "timeout_s": config.GENERATION_TIMEOUT_S,
        },
        "exit_code": returncode,
        "status": status,
        "failure_reason": failure_reason,
        "stop_reason": stop_reason_value,
        "guard": {
            "stop_reason": state["guard_reason"],
            "violations": state["guard_violations"],
            "pre_sample_ok": state["pre_sample_ok"],
            "post_sample_ok": post_sample_ok,
            "observability_warning": observability_warning,
            "stop_requested": stop_requested,
            "external_signal": state["external_signal"],
            "termination": termination.to_dict() if termination is not None else None,
            "samples": guard_samples,
            "baseline": baseline.to_dict(),
        },
        "wall_s": wall_s,
        "ttft_ms": ttft_ms,
        "ttft_candidate_ms": state["ttft_candidate_ms"],
        "ttft_method": state["ttft_method"] if ttft_valid else None,
        "ttft_invalid_reason": ttft_invalid_reason,
        "ttft_minus_prefill_ms": (
            round(ttft_ms - timings["prompt_eval_ms"], 3)
            if ttft_ms is not None and timings["prompt_eval_ms"] is not None
            else None
        ),
        "first_stdout_ms": state["first_stdout_ms"],
        "prompt_tokens": timings["prompt_tokens"],
        "completion_tokens": timings["generated_tokens"],
        "prompt_eval_ms": timings["prompt_eval_ms"],
        "eval_ms": timings["eval_ms"],
        "prompt_tokens_per_s": timings["prompt_tokens_per_s"],
        "generation_tokens_per_s": timings["generation_tokens_per_s"],
        "timings_source": "stderr_print_timing",
        "peak_rss_kb": peak["rss_kb"],
        "swap_before_mb": baseline.swap_used_mb,
        "swap_after_mb": after.sample.swap_used_mb if after.sample is not None else None,
        "swap_delta_mb": (
            round(
                (after.sample.swap_used_mb or 0.0) - (baseline.swap_used_mb or 0.0),
                2,
            )
            if after.sample is not None and baseline.swap_used_mb is not None
            else None
        ),
        "memory_before": baseline.to_dict(),
        "memory_after": after.sample.to_dict() if after.sample is not None else None,
        "answer": answer,
        "answer_chars": len(answer),
        "quality": quality,
        "artifacts": {
            "command": str((artifacts.run_dir / "command.txt").relative_to(config.PROJECT_ROOT)),
            "stdout": str((artifacts.run_dir / "stdout.txt").relative_to(config.PROJECT_ROOT)),
            "stderr": str((artifacts.run_dir / "stderr.txt").relative_to(config.PROJECT_ROOT)),
            "answer": str((artifacts.run_dir / "answer.txt").relative_to(config.PROJECT_ROOT)),
            "metrics": str((artifacts.run_dir / "metrics.json").relative_to(config.PROJECT_ROOT)),
        },
    }
    artifacts.write_text(
        "metrics.json",
        json.dumps(result, ensure_ascii=False, indent=2) + "\n",
    )
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Day29 M3 smoke tests (real model runs)")
    parser.add_argument("--approved", action="store_true", help="confirm M3 smoke approval")
    parser.add_argument("--list", action="store_true", help="list planned smoke runs")
    parser.add_argument("--only", action="append", default=[], help="run only these ids")
    args = parser.parse_args(argv)

    if args.list:
        for run in SMOKE_RUNS:
            print(
                f"{run['id']} {run['model_key']} ctx={run['context_size']} "
                f"{run['prompt_id']} {run['question_id']}"
            )
        return 0

    if not args.approved:
        print(
            "REFUSED: real model execution requires explicit --approved",
            file=sys.stderr,
        )
        return 2

    selected = [run for run in SMOKE_RUNS if not args.only or run["id"] in args.only]
    if not selected:
        print("no smoke runs selected", file=sys.stderr)
        return 2

    verifications = [models.verify_model(spec) for spec in config.MODEL_SPECS]
    blocked = [item for item in verifications if item.status != models.STATUS_VERIFIED]
    if blocked:
        for item in blocked:
            print(
                f"[BLOCKED] {item.spec.key}: {item.blocked_reason or item.unknown_reason}",
                file=sys.stderr,
            )
        return 5

    run_dir = config.RESULTS_DIR / f"m3_smoke_{utc_stamp()}"
    if run_dir.exists():
        print(f"refusing to overwrite existing run dir: {run_dir}", file=sys.stderr)
        return 2

    preflight = memory_guard.preflight()
    if not preflight["ok"]:
        print(json.dumps(preflight, ensure_ascii=False, indent=2))
        print("preflight failed; no model was started", file=sys.stderr)
        return 4
    config.ensure_writable(run_dir.parent)
    safeio.ensure_dir(run_dir, root=config.PROJECT_ROOT)
    safeio.atomic_write_json(run_dir / "preflight.json", preflight, root=run_dir)

    evidence_cache: dict[int, dict] = {}
    questions = {item["id"]: item for item in experiment.load_control_questions()}

    results: list[dict] = []
    jsonl = run_dir / "runs.jsonl"
    for run in selected:
        print(f"[smoke] {run['id']} {run['model_key']} ctx={run['context_size']} {run['prompt_id']}")
        if run["top_k"] not in evidence_cache:
            evidence_cache[run["top_k"]] = experiment.load_evidence(
                top_k=run["top_k"]
            )
        result = run_one(run, evidence_cache[run["top_k"]], questions, run_dir)
        results.append(result)
        safeio.append_text(
            jsonl, json.dumps(result, ensure_ascii=False) + "\n", root=run_dir
        )
        print(
            f"[smoke] {run['id']} exit={result['exit_code']} "
            f"stop={result['stop_reason']} ttft_ms={result['ttft_ms']} "
            f"prompt_tokens={result['prompt_tokens']} "
            f"completion_tokens={result['completion_tokens']} "
            f"tps={result['generation_tokens_per_s']} "
            f"rss_kb={result['peak_rss_kb']}"
        )
        if result.get("status") != "completed_valid":
            print(
                f"[smoke] stopping sequence: status={result.get('status')} "
                f"reason={result.get('failure_reason') or result['guard']['stop_reason']}",
                file=sys.stderr,
            )
            break

    summary = {
        "schema_version": "day29-m3-smoke",
        "run_dir": str(run_dir.relative_to(config.PROJECT_ROOT)),
        "started_at_utc": results[0]["started_at_utc"] if results else None,
        "finished_at_utc": utc_now(),
        "eval_version": evaluation.EVAL_VERSION,
        "rubric_sha256": evaluation.rubric_sha256(),
        "runs_total": len(results),
        "runs_planned": len(selected),
        "guarded": True,
        "preflight": preflight,
        "runs": results,
        "checks": {},
    }
    prompt_tokens = {
        item["run_id"]: item["prompt_tokens"]
        for item in results
        if item["prompt_tokens"] is not None
    }
    if "S5" in prompt_tokens and "S3" in prompt_tokens:
        summary["checks"]["p2_has_more_prompt_tokens_than_p1"] = (
            prompt_tokens["S3"] > prompt_tokens["S5"]
        )
    if "S2" in prompt_tokens and "S4" in prompt_tokens:
        summary["checks"]["q4_q8_prompt_tokens_equal"] = (
            prompt_tokens["S2"] == prompt_tokens["S4"]
        )
    summary["checks"]["ttft_ge_prefill_all"] = all(
        item["ttft_ms"] is not None
        and item["prompt_eval_ms"] is not None
        and item["ttft_ms"] >= item["prompt_eval_ms"]
        for item in results
    )
    summary["all_exit_zero"] = all(item["exit_code"] == 0 for item in results)
    summary["any_guard_stop"] = any(item["guard"]["stop_reason"] for item in results)
    summary["statuses"] = {
        status: sum(1 for item in results if item.get("status") == status)
        for status in (
            "completed_valid",
            "guard_interrupted",
            "timeout",
            "failed",
            "interrupted",
            "data_integrity_error",
        )
    }
    summary["termination_failed_attempts"] = sum(
        1
        for item in results
        if ((item.get("guard") or {}).get("termination") or {}).get("status")
        == "termination_failed"
    )
    safeio.atomic_write_json(run_dir / "summary.json", summary, root=run_dir)
    print(f"[smoke] wrote {run_dir}")
    return 0 if all(item.get("status") == "completed_valid" for item in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
