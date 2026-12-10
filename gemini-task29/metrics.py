"""Measurement helpers for Day29.

Only parsing/aggregation lives here; nothing launches a model.  llama.cpp
b13044 prints measured timings as ``slot print_timing`` lines when started with
``--log-verbosity 4``.
"""

from __future__ import annotations

import re

_LOAD_RE = re.compile(r"load time\s*=\s*([0-9.]+)\s*ms")
_PROMPT_RE = re.compile(
    r"prompt eval time\s*=\s*([0-9.]+)\s*ms\s*/\s*(\d+)\s*tokens"
    r"(?:\s*\(\s*([0-9.]+)\s*ms per token,\s*([0-9.]+)\s*tokens per second\s*\))?"
)
_EVAL_RE = re.compile(
    r"(?<!prompt )eval time\s*=\s*([0-9.]+)\s*ms\s*/\s*(\d+)\s*(runs?|tokens?)"
    r"(?:\s*\(\s*([0-9.]+)\s*ms per token,\s*([0-9.]+)\s*tokens per second\s*\))?"
)
_FREE_PERCENT_RE = re.compile(r"System-wide memory free percentage:\s*(\d+)%")


def parse_print_timing(text: str) -> dict:
    """Parse measured prompt/eval timings from captured llama-cli logs."""

    result: dict = {
        "load_ms": None,
        "prompt_tokens": None,
        "prompt_eval_ms": None,
        "prompt_tokens_per_s": None,
        "generated_tokens": None,
        "eval_ms": None,
        "generation_tokens_per_s": None,
        "total_ms": None,
    }
    load = _LOAD_RE.search(text)
    if load:
        result["load_ms"] = float(load.group(1))

    prompt = _PROMPT_RE.search(text)
    if prompt:
        result["prompt_eval_ms"] = float(prompt.group(1))
        result["prompt_tokens"] = int(prompt.group(2))
        if prompt.group(4):
            result["prompt_tokens_per_s"] = float(prompt.group(4))

    evaluation = _EVAL_RE.search(text)
    if evaluation:
        result["eval_ms"] = float(evaluation.group(1))
        result["generated_tokens"] = int(evaluation.group(2))
        if evaluation.group(5):
            result["generation_tokens_per_s"] = float(evaluation.group(5))

    total = re.search(r"total time\s*=\s*([0-9.]+)\s*ms", text)
    if total:
        result["total_ms"] = float(total.group(1))
    return result


def parse_free_percent(text: str) -> int | None:
    match = _FREE_PERCENT_RE.search(text)
    return int(match.group(1)) if match else None


def classify_stop(
    *,
    returncode: int,
    generated_tokens: int | None,
    max_output_tokens: int,
    timed_out: bool = False,
    guard_stopped: bool = False,
) -> str:
    if guard_stopped:
        return "guard_stop"
    if timed_out:
        return "timeout"
    if returncode != 0:
        return "error"
    if generated_tokens is not None and generated_tokens >= max_output_tokens:
        return "max_tokens"
    return "eos"


def aggregate_quality(runs: list[dict]) -> dict:
    total = len(runs)
    correct = sum(1 for run in runs if run.get("is_correct"))
    return {
        "total": total,
        "correct": correct,
        "accuracy": (correct / total) if total else None,
        "abstained": sum(1 for run in runs if run.get("abstained")),
        "forbidden_hits": sum(1 for run in runs if run.get("forbidden_claims")),
        "truncated": sum(1 for run in runs if run.get("stop_reason") == "max_tokens"),
    }
