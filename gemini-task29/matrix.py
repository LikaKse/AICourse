"""Day29 M3 full matrix planner and runner.

120 planned cells (3 models x 2 contexts x 2 prompts x 10 questions).
Because SMALL model tokenization is heavier, a few SmolLM2 1024/P2 cells do
not fit the context even with top-1 evidence; those cells are marked
``context_overflow`` and are not generated (explicit skip, no truncation).

Generation is allowed only in ``--run --approved`` mode.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import secrets
import signal
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import config
import evaluation
import experiment
import memory_guard
import models
import prompts
import safeio
import smoke

CONTEXT_TOP_K = {1024: 1, 2048: 3}
# q03/q04 required facts appear only in the top-5 evidence slice.  This is an
# explicit per-question floor, not a silent fallback.
QUESTION_TOP_K = {
    "q03_task_errors": 5,
    "q04_fetched_at": 5,
}
TOKENIZER_SAFETY = 0
PLAN_SCHEMA = "day29-m3-plan"
PLAN_VERSION = "day29-m4.9"
HISTORICAL_PLAN_PATH = config.RESULTS_DIR / "m3_plan.json"
# Legacy name retained for diagnostics.  It is never an implicit run input.
PLAN_PATH = HISTORICAL_PLAN_PATH
RUN_META_SCHEMA = "day29-m3-run-meta"
TOKENIZER_ENV = {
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


class PlanValidationError(ValueError):
    """Refuse an ambiguous or incompatible M4.9 matrix plan."""


def is_historical_result_path(path: str | Path) -> bool:
    """True for the legacy plan or any artifact inside a historical run dir."""

    try:
        target = Path(path).expanduser().resolve()
        results = config.RESULTS_DIR.resolve()
        relative = target.relative_to(results)
    except (OSError, ValueError):
        return False
    if target == HISTORICAL_PLAN_PATH.resolve():
        return True
    if not relative.parts:
        return False
    top = relative.parts[0]
    return top.startswith(("m3_matrix_", "m3_smoke_", "emergency_"))


def _sha256_text(value: object, label: str) -> str:
    if (
        not isinstance(value, str)
        or len(value) != 64
        or any(char not in "0123456789abcdef" for char in value)
    ):
        raise PlanValidationError(f"{label} must be a lowercase 64-hex SHA-256")
    return value


def _manifest_plan_sha256(path: Path) -> str | None:
    manifest_path = path.with_name("manifest.json")
    if not manifest_path.is_file():
        return None
    try:
        payload = json.loads(
            safeio.read_text(manifest_path, root=config.PROJECT_ROOT)
        )
    except (OSError, safeio.UnsafePathError, json.JSONDecodeError) as exc:
        raise PlanValidationError(
            f"cannot read plan manifest {manifest_path}: {exc}"
        ) from exc
    if not isinstance(payload, dict):
        raise PlanValidationError(f"plan manifest is not an object: {manifest_path}")
    declared_plan = payload.get("plan_path")
    if declared_plan:
        declared = (config.PROJECT_ROOT / str(declared_plan)).resolve()
        if declared != path:
            raise PlanValidationError(
                f"manifest plan_path does not match selected plan: {declared_plan}"
            )
    value = payload.get("plan_sha256")
    if value is None:
        raise PlanValidationError(
            f"plan manifest has no plan_sha256: {manifest_path}"
        )
    return _sha256_text(value, "manifest plan_sha256")


def expected_plan_sha256(path: Path, explicit: str | None = None) -> str:
    """Return the manifest SHA; an optional explicit SHA must agree with it."""

    manifest_value = _manifest_plan_sha256(path)
    if manifest_value is None:
        raise PlanValidationError(
            "sibling manifest.json is required for --run/--resume"
        )
    if explicit is not None:
        explicit_value = _sha256_text(explicit, "--plan-sha256")
        if manifest_value != explicit_value:
            raise PlanValidationError(
                "explicit --plan-sha256 conflicts with manifest plan_sha256"
            )
        return explicit_value
    return manifest_value


def validate_plan(plan: dict) -> None:
    """Fail-closed structural and configuration compatibility validation."""

    errors: list[str] = []
    add = errors.append

    if not isinstance(plan, dict):
        raise PlanValidationError("plan must be a JSON object")
    if plan.get("schema_version") != PLAN_SCHEMA:
        add(f"schema_version must be {PLAN_SCHEMA!r}")
    if plan.get("plan_version") != PLAN_VERSION:
        add(f"plan_version must be {PLAN_VERSION!r}")
    if plan.get("max_output_tokens") != config.MAX_OUTPUT_TOKENS:
        add(f"max_output_tokens must be {config.MAX_OUTPUT_TOKENS}")
    if plan.get("output_reserve") != config.MAX_OUTPUT_TOKENS:
        add(f"output_reserve must be {config.MAX_OUTPUT_TOKENS}")

    cells = plan.get("cells")
    if not isinstance(cells, list):
        raise PlanValidationError("plan.cells must be a list")

    try:
        questions = experiment.load_control_questions()
        matrix = experiment.build_matrix()
    except Exception as exc:
        raise PlanValidationError(
            f"cannot load plan compatibility inputs: {exc}"
        ) from exc
    expected: dict[str, dict] = {}
    for item in matrix:
        for question in questions:
            run_id = f"{item['config_id']}_{question['id']}"
            expected[run_id] = {
                "config_id": item["config_id"],
                "model_key": item["model_key"],
                "context_size": item["context_size"],
                "prompt_id": item["prompt_id"],
                "question_id": question["id"],
            }

    seen: set[str] = set()
    for index, cell in enumerate(cells):
        if not isinstance(cell, dict):
            add(f"cell[{index}] is not an object")
            continue
        run_id = cell.get("run_id")
        if not isinstance(run_id, str) or not run_id:
            add(f"cell[{index}] has no run_id")
            continue
        if run_id in seen:
            add(f"duplicate run_id {run_id}")
        seen.add(run_id)
        wanted = expected.get(run_id)
        if wanted is None:
            add(f"unexpected run_id {run_id}")
            continue
        for key, value in wanted.items():
            if cell.get(key) != value:
                add(f"{run_id}: {key} mismatch")
        context_size = cell.get("context_size")
        question_id = cell.get("question_id")
        if context_size not in CONTEXT_TOP_K:
            add(f"{run_id}: unsupported context_size {context_size!r}")
            continue
        try:
            top_k = top_k_for(context_size, str(question_id))
        except KeyError:
            add(f"{run_id}: unknown question_id")
            continue
        if cell.get("top_k") != top_k:
            add(f"{run_id}: top_k must be {top_k}")

        prompt_tokens = cell.get("prompt_tokens")
        if not isinstance(prompt_tokens, int) or prompt_tokens <= 0:
            add(f"{run_id}: prompt_tokens must be a positive integer")
            continue
        if cell.get("prompt_tokens_measured") != prompt_tokens:
            add(f"{run_id}: prompt_tokens_measured mismatch")
        reserve = cell.get("output_reserve")
        if reserve != config.MAX_OUTPUT_TOKENS:
            add(f"{run_id}: output_reserve must be {config.MAX_OUTPUT_TOKENS}")
            continue
        budget = context_size - reserve - TOKENIZER_SAFETY
        if cell.get("prompt_budget") != budget:
            add(f"{run_id}: prompt_budget mismatch")
        if cell.get("total_required") != prompt_tokens + reserve:
            add(f"{run_id}: total_required mismatch")
        overflow = prompt_tokens > budget
        status = cell.get("status")
        if status not in {"planned", "context_overflow"}:
            add(f"{run_id}: invalid status {status!r}")
            continue
        if (status == "context_overflow") != overflow:
            add(f"{run_id}: status/overflow mismatch")
        if (cell.get("reason") is not None) != overflow:
            add(f"{run_id}: reason/overflow mismatch")
        try:
            _sha256_text(cell.get("prompt_sha256"), f"{run_id} prompt_sha256")
        except PlanValidationError as exc:
            add(str(exc))

    if set(expected) != seen:
        missing = sorted(set(expected) - seen)
        extra = sorted(seen - set(expected))
        if missing:
            add(f"missing cells: {', '.join(missing[:5])}")
        if extra:
            add(f"extra cells: {', '.join(extra[:5])}")

    planned = sum(
        1
        for cell in cells
        if isinstance(cell, dict) and cell.get("status") == "planned"
    )
    overflow = sum(
        1
        for cell in cells
        if isinstance(cell, dict) and cell.get("status") == "context_overflow"
    )
    wanted_counts = {
        "cells": len(cells),
        "planned": planned,
        "context_overflow": overflow,
    }
    if plan.get("counts") != wanted_counts:
        add(f"counts mismatch: {plan.get('counts')!r} != {wanted_counts!r}")

    model_sha = plan.get("model_sha256")
    if not isinstance(model_sha, dict):
        add("model_sha256 must be an object")
    else:
        for spec in config.MODEL_SPECS:
            if model_sha.get(spec.key) != spec.expected_sha256:
                add(f"model_sha256 mismatch for {spec.key}")
        expected_keys = {spec.key for spec in config.MODEL_SPECS}
        if set(model_sha) != expected_keys:
            add("model_sha256 keys do not match configured models")

    tokenizer = plan.get("tokenizer")
    if not isinstance(tokenizer, dict):
        add("tokenizer must be an object")
    else:
        try:
            _sha256_text(tokenizer.get("sha256"), "tokenizer.sha256")
        except PlanValidationError as exc:
            add(str(exc))
        if tokenizer.get("sha256") != config.LLAMA_TOKENIZE_SHA256:
            add("tokenizer.sha256 does not match pinned tokenizer")
        if tokenizer.get("build") != config.RUNTIME_BUILD:
            add("tokenizer.build does not match pinned runtime")
        if tokenizer.get("commit") != config.RUNTIME_COMMIT:
            add("tokenizer.commit does not match pinned runtime")

    if plan.get("context_top_k") != {str(k): v for k, v in CONTEXT_TOP_K.items()}:
        add("context_top_k does not match configuration")
    if plan.get("question_top_k") != dict(QUESTION_TOP_K):
        add("question_top_k does not match configuration")

    if errors:
        raise PlanValidationError("; ".join(errors))


def load_verified_plan(
    path: str | Path, explicit_sha256: str | None = None
) -> tuple[dict, str]:
    """Load a plan only after file SHA, structure and config validation."""

    target = Path(path).expanduser().resolve()
    if is_historical_result_path(target):
        raise PlanValidationError(
            f"refusing historical plan as run input: {target}"
        )
    if not target.is_file():
        raise PlanValidationError(f"plan not found: {target}")
    expected = expected_plan_sha256(target, explicit_sha256)
    try:
        raw = safeio.read_bytes(target, root=config.PROJECT_ROOT)
    except (OSError, safeio.UnsafePathError) as exc:
        raise PlanValidationError(f"cannot securely read plan: {exc}") from exc
    actual = hashlib.sha256(raw).hexdigest()
    if actual != expected:
        raise PlanValidationError(
            f"plan SHA-256 mismatch: expected {expected}, got {actual}"
        )
    try:
        plan = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PlanValidationError(f"cannot parse plan: {exc}") from exc
    validate_plan(plan)
    return plan, actual


def tokenizer_key(model_key: str) -> str:
    return "smollm" if model_key.startswith("smollm") else "qwen"


def top_k_for(context_size: int, question_id: str) -> int:
    return max(CONTEXT_TOP_K[context_size], QUESTION_TOP_K.get(question_id, 0))


def build_prompt_text(evidence: dict, question_id: str, prompt_id: str) -> str:
    item = evidence[question_id]
    question = evaluation.local_question(question_id, item["question"])
    return prompts.build_prompt(prompt_id, question, item["evidence"])


def count_tokens(model_path: Path, text: str, work_dir: Path) -> int:
    work_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", suffix=".txt", dir=work_dir, delete=False
    ) as handle:
        handle.write(text)
        path = Path(handle.name)
    try:
        proc = subprocess.run(
            [
                str(config.LLAMA_TOKENIZE),
                "-m",
                str(model_path),
                "-f",
                str(path),
                "--ids",
            ],
            capture_output=True,
            text=True,
            timeout=120,
            env=dict(TOKENIZER_ENV),
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(
                f"llama-tokenize exit={proc.returncode}: {proc.stderr[-300:]}"
            )
        payload = json.loads(proc.stdout)
        if not isinstance(payload, list):
            raise RuntimeError("llama-tokenize returned non-list JSON")
        return len(payload)
    finally:
        path.unlink(missing_ok=True)


def _tokenizer_models() -> dict[str, Path]:
    return {
        "smollm": config.MODEL_SPECS_BY_KEY["smollm2-360m-instruct-q4_k_m"].local_path,
        "qwen": config.MODEL_SPECS_BY_KEY["qwen2.5-0.5b-instruct-q4_k_m"].local_path,
    }


def build_plan(work_dir: Path) -> dict:
    """Measure prompts with both tokenizers and mark overflowing cells."""

    questions = experiment.load_control_questions()
    evidence = {
        top_k: experiment.load_evidence(top_k=top_k)
        for top_k in {*CONTEXT_TOP_K.values(), *QUESTION_TOP_K.values()}
    }
    tokenizer_paths = _tokenizer_models()
    cache: dict[tuple[str, str], int] = {}
    counts: dict[tuple[str, str, int, str], dict] = {}
    prompt_hashes: dict[tuple[str, int, str], str] = {}

    scan = memory_guard.scan_llama_processes()
    if not scan.ok:
        raise RuntimeError(f"refusing to plan: process scan failed: {scan.error}")
    if scan.processes:
        raise RuntimeError("refusing to plan while a llama process is active")
    preflight = memory_guard.preflight(process_scan=scan)
    if not preflight["ok"]:
        raise RuntimeError(f"preflight failed before planning: {preflight['violations']}")

    for question in questions:
        qid = question["id"]
        for context_size in CONTEXT_TOP_K:
            top_k = top_k_for(context_size, qid)
            for prompt_id in config.PROMPT_IDS:
                text = build_prompt_text(evidence[top_k], qid, prompt_id)
                prompt_hashes[(qid, context_size, prompt_id)] = prompts.prompt_sha256(text)
                for name, path in tokenizer_paths.items():
                    key = (name, text)
                    if key not in cache:
                        cache[key] = count_tokens(path, text, work_dir)
                    counts[(qid, prompt_id, context_size, name)] = cache[key]
        check = memory_guard.preflight()
        if not check["ok"]:
            raise RuntimeError(
                "guard failed during planning: "
                f"{check['violations']}; {check['sample_errors']}"
            )

    cells: list[dict] = []
    matrix = experiment.build_matrix()
    model_order = [spec.key for spec in sorted(config.MODEL_SPECS, key=lambda s: s.expected_size)]
    ordered_matrix = sorted(
        matrix,
        key=lambda item: (
            model_order.index(item["model_key"]),
            item["context_size"],
            item["prompt_id"],
        ),
    )
    for item in ordered_matrix:
        context_size = item["context_size"]
        budget = context_size - config.MAX_OUTPUT_TOKENS - TOKENIZER_SAFETY
        name = tokenizer_key(item["model_key"])
        for question in questions:
            qid = question["id"]
            top_k = top_k_for(context_size, qid)
            prompt_tokens = counts[(qid, item["prompt_id"], context_size, name)]
            overflow = prompt_tokens > budget
            cells.append(
                {
                    "run_id": f"{item['config_id']}_{qid}",
                    "config_id": item["config_id"],
                    "model_key": item["model_key"],
                    "context_size": context_size,
                    "prompt_id": item["prompt_id"],
                    "question_id": qid,
                    "top_k": top_k,
                    "prompt_sha256": prompt_hashes[
                        (qid, context_size, item["prompt_id"])
                    ],
                    "tokenizer": name,
                    "prompt_tokens": prompt_tokens,
                    "prompt_tokens_measured": prompt_tokens,
                    "output_reserve": config.MAX_OUTPUT_TOKENS,
                    "total_required": prompt_tokens + config.MAX_OUTPUT_TOKENS,
                    "prompt_budget": budget,
                    "context_overflow": overflow,
                    "status": "context_overflow" if overflow else "planned",
                    "reason": (
                        f"prompt {prompt_tokens} > budget {budget}"
                        if overflow
                        else None
                    ),
                }
            )

    return {
        "schema_version": "day29-m3-plan",
        "plan_version": "day29-m4.9",
        "created_at_utc": utc_now(),
        "eval_version": evaluation.EVAL_VERSION,
        "rubric_sha256": evaluation.rubric_sha256(),
        "context_top_k": {str(k): v for k, v in CONTEXT_TOP_K.items()},
        "question_top_k": dict(QUESTION_TOP_K),
        "max_output_tokens": config.MAX_OUTPUT_TOKENS,
        "output_reserve": config.MAX_OUTPUT_TOKENS,
        "tokenizer_safety": TOKENIZER_SAFETY,
        "tokenizer": {
            "path": str(config.LLAMA_TOKENIZE),
            "sha256": models.sha256_file(config.LLAMA_TOKENIZE),
            "build": config.RUNTIME_BUILD,
            "commit": config.RUNTIME_COMMIT,
            "command": [
                str(config.LLAMA_TOKENIZE), "-m", "<model.gguf>",
                "-f", "<prompt.txt>", "--ids",
            ],
        },
        "model_sha256": {
            spec.key: models.sha256_file(spec.local_path) for spec in config.MODEL_SPECS
        },
        "cells": cells,
        "counts": {
            "cells": len(cells),
            "planned": sum(1 for cell in cells if cell["status"] == "planned"),
            "context_overflow": sum(
                1 for cell in cells if cell["status"] == "context_overflow"
            ),
        },
    }


def write_plan(plan: dict, path: Path) -> Path:
    """Write a plan only to a new, explicit, non-historical target."""

    if is_historical_result_path(path):
        raise PermissionError(
            f"refusing to overwrite historical artifact: {Path(path).resolve()}"
        )
    target = config.ensure_writable(path)
    if target.exists():
        raise PermissionError(f"refusing to overwrite existing plan: {target}")
    try:
        safeio.exclusive_write_json(target, plan, root=config.PROJECT_ROOT)
    except FileExistsError as exc:
        raise PermissionError(
            f"refusing to overwrite existing plan: {target}"
        ) from exc
    return target


def load_plan(path: Path) -> dict:
    target = Path(path).expanduser().resolve()
    plan = json.loads(safeio.read_text(target, root=config.PROJECT_ROOT))
    if plan.get("schema_version") != PLAN_SCHEMA:
        raise ValueError("unexpected plan schema")
    return plan


def refresh_plan_statuses(plan: dict) -> dict:
    """Recompute budgets/statuses from stored token counts (no tokenizer run)."""

    plan["tokenizer_safety"] = TOKENIZER_SAFETY
    for cell in plan["cells"]:
        budget = (
            cell["context_size"] - config.MAX_OUTPUT_TOKENS - TOKENIZER_SAFETY
        )
        measured = cell["prompt_tokens_measured"]
        cell["prompt_budget"] = budget
        if measured > budget:
            cell["status"] = "context_overflow"
            cell["reason"] = f"prompt {measured} > budget {budget}"
        else:
            cell["status"] = "planned"
            cell["reason"] = None
    plan["counts"] = {
        "cells": len(plan["cells"]),
        "planned": sum(1 for cell in plan["cells"] if cell["status"] == "planned"),
        "context_overflow": sum(
            1 for cell in plan["cells"] if cell["status"] == "context_overflow"
        ),
    }
    return plan


CELL_STATUSES = (
    "completed_valid",
    "guard_interrupted",
    "timeout",
    "failed",
    "interrupted",
    "context_overflow",
    "not_started",
    "data_integrity_error",
)


def _median(values: list[float]) -> float | None:
    return round(statistics.median(values), 3) if values else None


def _atomic_write_json(
    path: Path, payload: dict, *, root: Path | None = None
) -> None:
    target = config.ensure_writable(path)
    safeio.atomic_write_json(
        target, payload, root=root or config.PROJECT_ROOT
    )


def plan_sha256(plan: dict) -> str:
    canonical = json.dumps(plan, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _read_jsonl_strict(
    path: Path, *, root: Path | None = None
) -> list[dict]:
    rows: list[dict] = []
    seen: set[str] = set()
    if not path.is_file():
        raise ValueError(f"missing {path}")
    try:
        text = safeio.read_text(path, root=root or path.parent)
    except (OSError, safeio.UnsafePathError) as exc:
        raise ValueError(f"cannot securely read {path}: {exc}") from exc
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        try:
            payload = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{path}:{number}: invalid JSON: {exc}") from exc
        if not isinstance(payload, dict) or not payload.get("run_id"):
            raise ValueError(f"{path}:{number}: missing run_id")
        run_id = payload["run_id"]
        if run_id in seen:
            raise ValueError(f"{path}:{number}: duplicate run_id {run_id}")
        seen.add(run_id)
        rows.append(payload)
    return rows


def _inspect_artifacts(base: Path) -> dict:
    required = ("metrics.json", "answer.txt", "stdout.txt", "stderr.txt")
    files = {name: (base / name) for name in required}
    missing = [name for name, path in files.items() if not path.is_file()]
    metrics = None
    metrics_error = None
    if "metrics.json" not in missing:
        try:
            metrics = json.loads(files["metrics.json"].read_text(encoding="utf-8"))
            if not isinstance(metrics, dict):
                metrics_error = "metrics.json is not an object"
        except (OSError, json.JSONDecodeError) as exc:
            metrics_error = str(exc)
    answer_path = files["answer.txt"]
    answer = None
    if answer_path.is_file():
        answer = answer_path.read_text(encoding="utf-8")
    return {
        "base": str(base),
        "missing": missing,
        "metrics": metrics,
        "metrics_error": metrics_error,
        "answer_text": answer,
        "complete": not missing and metrics_error is None,
    }


def _artifact_problem(inspect: dict) -> str | None:
    if inspect["missing"]:
        return "missing_artifact"
    if inspect["metrics_error"] is not None:
        return "invalid_metrics"
    metrics = inspect["metrics"] or {}
    answer = inspect["answer_text"]
    if answer is None:
        return "missing_artifact"
    metrics_answer = metrics.get("answer")
    answer_chars = metrics.get("answer_chars")
    if answer == "\n" or answer == "":
        if answer_chars != 0:
            return "answer_metrics_mismatch"
        if metrics_answer not in (None, ""):
            return "answer_metrics_mismatch"
    elif answer_chars != len(answer.rstrip("\n")):
        return "answer_metrics_mismatch"
    if metrics.get("status") in {"failed", "data_integrity_error"}:
        return "metrics_status_failed"
    return None


IDENTITY_KEYS = ("config_id", "model_key", "context_size", "prompt_id", "question_id")


def _identity(run: dict) -> tuple:
    return (
        run.get("model_key"),
        run.get("context_size"),
        run.get("prompt_id"),
        run.get("question_id"),
    )


def identity_problem(
    row: dict, cell: dict, *, plan_sha256: str | None = None
) -> str | None:
    """Return a reason when a resume row is not a complete plan identity."""

    missing = [
        key
        for key in IDENTITY_KEYS
        if key not in row or row[key] is None or row[key] == ""
    ]
    if missing:
        return "missing identity field(s): " + ", ".join(missing)
    if row.get("run_id") != cell.get("run_id"):
        return "run_id mismatch"
    mismatched = [
        key for key in IDENTITY_KEYS if row[key] != cell.get(key)
    ]
    if mismatched:
        return "identity mismatch: " + ", ".join(mismatched)
    if plan_sha256 is not None:
        if row.get("plan_sha256") != plan_sha256:
            return "plan_sha256 mismatch"
    if cell.get("prompt_sha256") is not None:
        if row.get("prompt_sha256") != cell.get("prompt_sha256"):
            return "prompt_sha256 mismatch"
    return None


def _attempt_status(run: dict, run_dir: Path, cell: dict) -> str:
    if run.get("status") == "context_overflow":
        return "context_overflow"

    guard = run.get("guard") or {}
    stop_reason = guard.get("stop_reason")
    termination = guard.get("termination") or {}
    term_status = termination.get("status")
    stop_requested = bool(guard.get("stop_requested", stop_reason is not None))
    pre_ok = guard.get("pre_sample_ok", True)
    explicit = run.get("status")

    if explicit == "data_integrity_error":
        return "data_integrity_error"
    if term_status == "termination_failed":
        if stop_requested or stop_reason:
            return "failed"
        return "data_integrity_error"
    # Historical rows used ``completed`` for every attempt, including guard
    # stops.  They are interpreted, not rewritten: a guard stop is an
    # interrupted attempt, not a contradiction.
    if explicit == "completed_valid" and stop_reason:
        return "data_integrity_error"
    if explicit in {"guard_interrupted", "interrupted"} and term_status == "termination_failed":
        return "data_integrity_error"
    if stop_requested and explicit == "completed_valid":
        return "data_integrity_error"

    if stop_reason:
        if term_status in {"terminated", "already_exited"} or term_status is None:
            return "guard_interrupted"
        return "failed"
    if run.get("timed_out") or explicit == "timeout":
        if term_status in {"terminated", "already_exited"} or term_status is None:
            return "timeout"
        return "failed"
    if guard.get("external_signal") or explicit == "interrupted":
        if term_status in {"terminated", "already_exited"} or term_status is None:
            return "interrupted"
        return "failed"
    if run.get("exit_code") != 0 or explicit == "failed" or not pre_ok:
        return "failed"
    if termination and not stop_requested:
        return "data_integrity_error"

    inspect = _inspect_artifacts(
        run_dir / str(run.get("config_id") or cell["config_id"]) / run["run_id"]
    )
    problem = _artifact_problem(inspect)
    if problem == "answer_metrics_mismatch":
        return "data_integrity_error"
    if problem is not None:
        return "failed"
    return "completed_valid"


RUN_CRITICAL_NAMES = (
    "runs.jsonl",
    "progress.json",
    "run_meta.json",
    "preflight.json",
    "stopped.json",
    "summary.json",
    "plan.json",
)


def assert_run_files_safe(run_dir: Path) -> None:
    """Reject symlink/directory critical run files before any operation."""

    for name in RUN_CRITICAL_NAMES:
        try:
            safeio.assert_safe_path(
                run_dir / name, root=run_dir, reject_hardlink=True
            )
        except safeio.UnsafePathError as exc:
            raise ValueError(f"unsafe run file {name}: {exc}") from exc


UNBOUND_ARTIFACT_NAMES = ("answer.txt", "metrics.json")
ARTIFACT_NAMES = ("answer.txt", "metrics.json", "stdout.txt", "stderr.txt")


def assert_cell_artifacts_safe(cell: dict, run_dir: Path) -> None:
    base = run_dir / cell["config_id"] / cell["run_id"]
    safeio.assert_safe_dir(base.parent, root=run_dir)
    safeio.assert_safe_dir(base, root=run_dir)
    for name in ARTIFACT_NAMES:
        safeio.assert_safe_path(base / name, root=run_dir, reject_hardlink=True)


def unbound_artifact_problem(
    cell: dict, attempts: list[dict], run_dir: Path
) -> str | None:
    """Detect completed-looking artifacts with no corresponding journal row."""

    if attempts:
        return None
    base = run_dir / cell["config_id"] / cell["run_id"]
    found = [name for name in UNBOUND_ARTIFACT_NAMES if (base / name).is_file()]
    if found:
        return "artifacts without journal row: " + ", ".join(found)
    return None


def cell_status(cell: dict, attempts: list[dict], run_dir: Path) -> str:
    statuses = [_attempt_status(run, run_dir, cell) for run in attempts]
    if "data_integrity_error" in statuses:
        return "data_integrity_error"
    if cell.get("status") != "context_overflow" and "context_overflow" in statuses:
        return "data_integrity_error"

    base = run_dir / cell["config_id"] / cell["run_id"]
    runtime_attempts = [
        run for run in attempts if run.get("status") != "context_overflow"
    ]
    has_runtime_evidence = bool(runtime_attempts) or base.exists()

    if cell.get("status") == "context_overflow":
        if has_runtime_evidence:
            return "data_integrity_error"
        return "context_overflow"

    valid = [run for run, status in zip(attempts, statuses) if status == "completed_valid"]
    if valid:
        identities = {_identity(run) for run in valid}
        if len(identities) > 1:
            return "data_integrity_error"
        return "completed_valid"

    for status in ("guard_interrupted", "timeout", "interrupted", "failed"):
        if status in statuses:
            return status
    if base.exists():
        return "interrupted"
    return "not_started"


def attempts_summary(rows: list[dict], run_dir: Path, plan: dict) -> dict:
    cells = {cell["run_id"]: cell for cell in plan["cells"]}
    by_id: dict[str, list[dict]] = {}
    for row in rows:
        by_id.setdefault(row["run_id"], []).append(row)

    counts = {status: 0 for status in CELL_STATUSES}
    for cell in plan["cells"]:
        counts[cell_status(cell, by_id.get(cell["run_id"], []), run_dir)] += 1

    attempt_counts = {
        "total": 0,
        "completed_valid": 0,
        "guard_interrupted": 0,
        "timeout": 0,
        "failed": 0,
        "interrupted": 0,
        "context_overflow_rows": 0,
        "termination_failed": 0,
    }
    for row in rows:
        if row.get("status") == "context_overflow":
            attempt_counts["context_overflow_rows"] += 1
            continue
        attempt_counts["total"] += 1
        status = _attempt_status(row, run_dir, cells[row["run_id"]])
        if status in attempt_counts:
            attempt_counts[status] += 1
        termination = (row.get("guard") or {}).get("termination") or {}
        if termination.get("status") == "termination_failed":
            attempt_counts["termination_failed"] += 1

    return {
        "cells": counts,
        "attempts": attempt_counts,
        "termination_failed_attempts": attempt_counts["termination_failed"],
    }


def _progress_payload(plan: dict, rows: list[dict], run_dir: Path, last_run_id: str | None) -> dict:
    summary = attempts_summary(rows, run_dir, plan)
    return {
        "schema_version": "day29-m3-progress",
        "updated_at_utc": utc_now(),
        "plan_sha256": plan_sha256(plan),
        "cells_total": len(plan["cells"]),
        "cells": summary["cells"],
        "attempts": summary["attempts"],
        "termination_failed_attempts": summary["termination_failed_attempts"],
        "last_run_id": last_run_id,
    }


def write_progress(run_dir: Path, plan: dict, rows: list[dict], last_run_id: str | None) -> None:
    """Write a derived progress cache.

    ``runs.jsonl`` plus validated artifacts are authoritative.  Resume never
    trusts ``progress.json`` and regenerates it; a corrupt progress file is
    therefore not an authoritative checkpoint.
    """

    _atomic_write_json(
        run_dir / "progress.json",
        _progress_payload(plan, rows, run_dir, last_run_id),
        root=run_dir,
    )


def _quality_value(quality: dict, key: str, default=None):
    return quality[key] if key in quality else default


def _compat_metadata(run: dict) -> dict:
    quality = run.get("quality") or {}
    return {
        "eval_version": quality.get("eval_version"),
        "rubric_sha256": run.get("rubric_sha256"),
        "model_key": run.get("model_key"),
        "context_size": run.get("context_size"),
        "prompt_id": run.get("prompt_id"),
        "system_prompt_sha256": run.get("system_prompt_sha256"),
    }


def _is_completed_run(run: dict) -> bool:
    status = run.get("status", "completed")
    if status not in {"completed", "completed_valid"}:
        return False
    guard = run.get("guard") or {}
    return not guard.get("stop_reason")


def aggregate(runs: list[dict]) -> dict:
    completed = [run for run in runs if _is_completed_run(run)]
    by_config: dict[str, dict] = {}
    seen_meta: dict[str, dict] = {}
    seen_prompt: dict[tuple[str, object], str] = {}
    for run in completed:
        config_id = run["config_id"]
        current_meta = _compat_metadata(run)
        previous = seen_meta.setdefault(config_id, {})
        for key, value in current_meta.items():
            if value is None:
                continue
            if previous.get(key) is not None and previous[key] != value:
                raise ValueError(
                    f"refusing to aggregate incompatible {key} in {config_id}: "
                    f"{previous[key]!r} vs {value!r}"
                )
            previous[key] = value

        prompt_sha = run.get("prompt_sha256")
        if prompt_sha is not None:
            prompt_key = (config_id, run.get("question_id"))
            previous_prompt = seen_prompt.get(prompt_key)
            if previous_prompt is not None and previous_prompt != prompt_sha:
                raise ValueError(
                    f"refusing to aggregate incompatible prompt_sha256 in "
                    f"{config_id}/{run.get('question_id')}: "
                    f"{previous_prompt!r} vs {prompt_sha!r}"
                )
            seen_prompt[prompt_key] = prompt_sha

        bucket = by_config.setdefault(
            config_id,
            {
                "config_id": config_id,
                "model_key": run["model_key"],
                "context_size": run["context_size"],
                "prompt_id": run["prompt_id"],
                "runs": 0,
                "execution_valid": 0,
                "factual_correct": 0,
                "correct_legacy": 0,
                "quality_usable": 0,
                "quality_complete": 0,
                "quality_evaluated": 0,
                "quality_not_computed": 0,
                "abstention_correct": 0,
                "copy_suspected": 0,
                "truncated": 0,
                "citation_failure": 0,
                "needs_manual_review": 0,
                "ttft_ms": [],
                "generation_tokens_per_s": [],
                "peak_rss_kb": [],
                "prompt_tokens": [],
            },
        )
        bucket["runs"] += 1
        quality = run.get("quality") or {}
        bucket["execution_valid"] += 1 if quality.get("execution_validity") else 0
        bucket["factual_correct"] += (
            1
            if quality.get("factual_correctness", quality.get("is_correct"))
            else 0
        )
        bucket["correct_legacy"] += 1 if quality.get("is_correct") else 0
        if "quality_usable" not in quality:
            bucket["quality_not_computed"] += 1
        else:
            bucket["quality_evaluated"] += 1
            bucket["quality_usable"] += 1 if quality["quality_usable"] else 0
            bucket["quality_complete"] += (
                1 if quality.get("quality_complete") else 0
            )
        bucket["abstention_correct"] += 1 if quality.get("abstention_correct") else 0
        bucket["copy_suspected"] += 1 if quality.get("evidence_copy_suspected") else 0
        bucket["truncated"] += 1 if quality.get("truncation") else 0
        bucket["citation_failure"] += 1 if quality.get("citation_compliance") is False else 0
        bucket["needs_manual_review"] += 1 if quality.get("needs_manual_review") else 0
        if run.get("ttft_ms") is not None:
            bucket["ttft_ms"].append(run["ttft_ms"])
        if run.get("generation_tokens_per_s") is not None:
            bucket["generation_tokens_per_s"].append(run["generation_tokens_per_s"])
        if run.get("peak_rss_kb") is not None:
            bucket["peak_rss_kb"].append(run["peak_rss_kb"])
        if run.get("prompt_tokens") is not None:
            bucket["prompt_tokens"].append(run["prompt_tokens"])

    for bucket in by_config.values():
        bucket["accuracy"] = (
            round(bucket["quality_usable"] / bucket["quality_evaluated"], 4)
            if bucket["quality_evaluated"]
            else None
        )
        bucket["factual_accuracy"] = round(
            bucket["factual_correct"] / bucket["runs"], 4
        )
        bucket["accuracy_legacy"] = round(
            bucket["correct_legacy"] / bucket["runs"], 4
        )
        bucket["ttft_ms_median"] = _median(bucket["ttft_ms"])
        bucket["tokens_per_s_median"] = _median(bucket["generation_tokens_per_s"])
        bucket["peak_rss_mib_median"] = round(
            _median(bucket["peak_rss_kb"]) / 1024 if bucket["peak_rss_kb"] else 0, 1
        )
        bucket["prompt_tokens_median"] = _median(bucket["prompt_tokens"])
        for key in ("ttft_ms", "generation_tokens_per_s", "peak_rss_kb", "prompt_tokens"):
            bucket.pop(key)

    quality_not_computed = sum(
        1 for run in completed if "quality_usable" not in (run.get("quality") or {})
    )
    quality_usable = sum(
        1
        for run in completed
        if (run.get("quality") or {}).get("quality_usable") is True
    )
    quality_complete = sum(
        1
        for run in completed
        if (run.get("quality") or {}).get("quality_complete") is True
    )
    quality_evaluated = sum(
        1 for run in completed if "quality_usable" in (run.get("quality") or {})
    )

    return {
        "execution_valid": len(completed),
        "factual_correct": sum(
            1
            for run in completed
            if (run.get("quality") or {}).get(
                "factual_correctness", (run.get("quality") or {}).get("is_correct")
            )
        ),
        "quality_usable": quality_usable,
        "quality_complete": quality_complete,
        "quality_evaluated": quality_evaluated,
        "quality_not_computed": quality_not_computed,
        "abstention_correct": sum(
            1
            for run in completed
            if (run.get("quality") or {}).get("abstention_correct")
        ),
        "copy_suspected": sum(
            1
            for run in completed
            if (run.get("quality") or {}).get("evidence_copy_suspected")
        ),
        "truncated": sum(
            1 for run in completed if (run.get("quality") or {}).get("truncation")
        ),
        "citation_failure": sum(
            1
            for run in completed
            if (run.get("quality") or {}).get("citation_compliance") is False
        ),
        "needs_manual_review": sum(
            1
            for run in completed
            if (run.get("quality") or {}).get("needs_manual_review")
        ),
        "by_config": list(by_config.values()),
        "accuracy": (
            round(quality_usable / quality_evaluated, 4)
            if quality_evaluated
            else None
        ),
        "factual_accuracy": round(
            sum(
                1
                for run in completed
                if (run.get("quality") or {}).get(
                    "factual_correctness", (run.get("quality") or {}).get("is_correct")
                )
            )
            / len(completed),
            4,
        )
        if completed
        else None,
        "accuracy_legacy": round(
            sum(1 for run in completed if (run.get("quality") or {}).get("is_correct"))
            / len(completed),
            4,
        )
        if completed
        else None,
    }


class RunLock:
    """Exclusive advisory lock for one run directory; never unlinks the file."""

    def __init__(self, run_dir: Path, root: Path) -> None:
        self.path = run_dir / ".m4.lock"
        self.root = root
        self.fd: int | None = None

    def acquire(self) -> bool:
        if self.fd is not None:
            return True
        try:
            self.fd = safeio.open_lock(self.path, root=self.root)
        except (OSError, safeio.UnsafePathError, BlockingIOError):
            self.fd = None
            return False
        return True

    def release(self) -> None:
        if self.fd is not None:
            safeio.release_lock(self.fd)
            self.fd = None


_FRESH_LEFTOVER_NAMES = {".m4.lock", "plan.json", "preflight.json"}


def _fresh_dir_adoptable(run_dir: Path) -> bool:
    """A crash before run_meta.json is the only safe leftover to adopt.

    ``run_meta.json`` is written after ``plan.json`` and before any cell can
    run, so a directory without it never executed the matrix.  Allowing a fresh
    run to adopt such a directory removes the permanent timestamp wedge without
    accepting a partially executed run.
    """

    try:
        entries = list(os.scandir(run_dir))
    except OSError:
        return False
    for entry in entries:
        if entry.name in {"run_meta.json", "runs.jsonl"}:
            return False
        if entry.name not in _FRESH_LEFTOVER_NAMES:
            return False
        if entry.is_symlink() or not entry.is_file(follow_symlinks=False):
            return False
    return True


def _resume_evidence_path(run_dir: Path, stem: str) -> Path:
    """Unique resume evidence name that still starts with the UTC stamp."""

    return run_dir / (
        f"{stem}_{utc_stamp()}_{os.getpid()}_{secrets.token_hex(4)}.json"
    )


def run_matrix(
    plan: dict,
    run_dir: Path,
    resume: bool = False,
    stop_event: threading.Event | None = None,
    source_plan_sha256: str | None = None,
) -> int:
    """Acquire the run-directory lock, then execute the matrix body."""

    run_dir = config.ensure_writable(run_dir)
    if resume:
        if not run_dir.is_dir():
            print(f"resume refused: missing {run_dir}", file=sys.stderr)
            return 2
        if not (run_dir / "plan.json").is_file() or not (
            run_dir / "run_meta.json"
        ).is_file():
            print(
                f"resume refused: missing plan binding in {run_dir}",
                file=sys.stderr,
            )
            return 2
        try:
            assert_run_files_safe(run_dir)
        except ValueError as exc:
            print(f"resume refused: {exc}", file=sys.stderr)
            return 2
        lock = RunLock(run_dir, config.PROJECT_ROOT)
        try:
            if not lock.acquire():
                print(
                    f"resume refused: run directory is locked: {run_dir}",
                    file=sys.stderr,
                )
                return 2
            return _run_matrix_locked(
                plan,
                run_dir,
                resume=True,
                stop_event=stop_event,
                source_plan_sha256=source_plan_sha256,
                lock_holder=lock,
            )
        finally:
            lock.release()

    holder = RunLock(run_dir, config.PROJECT_ROOT)
    try:
        return _run_matrix_locked(
            plan,
            run_dir,
            resume=False,
            stop_event=stop_event,
            source_plan_sha256=source_plan_sha256,
            lock_holder=holder,
        )
    finally:
        holder.release()


def _run_matrix_locked(
    plan: dict,
    run_dir: Path,
    resume: bool = False,
    stop_event: threading.Event | None = None,
    source_plan_sha256: str | None = None,
    lock_holder: RunLock | None = None,
) -> int:
    run_dir = config.ensure_writable(run_dir)
    if not isinstance(plan, dict):
        print("refused invalid plan: plan must be an object", file=sys.stderr)
        return 2
    if source_plan_sha256 is not None:
        source_plan_sha256 = _sha256_text(
            source_plan_sha256, "source_plan_sha256"
        )
    if plan.get("schema_version") == PLAN_SCHEMA:
        try:
            validate_plan(plan)
        except PlanValidationError as exc:
            print(f"refused invalid plan: {exc}", file=sys.stderr)
            return 2
    plan_digest = plan_sha256(plan)

    if run_dir.exists() and not resume:
        if not _fresh_dir_adoptable(run_dir):
            print(f"refusing to overwrite {run_dir}", file=sys.stderr)
            return 2

    if resume:
        try:
            assert_run_files_safe(run_dir)
            for cell in plan["cells"]:
                assert_cell_artifacts_safe(cell, run_dir)
        except (ValueError, safeio.UnsafePathError) as exc:
            print(f"resume refused: {exc}", file=sys.stderr)
            return 2

    jsonl = run_dir / "runs.jsonl"
    plan_path = run_dir / "plan.json"
    run_meta_path = run_dir / "run_meta.json"
    existing: list[dict] = []
    if resume:
        try:
            existing = _read_jsonl_strict(jsonl, root=run_dir)
        except ValueError as exc:
            print(f"resume refused: {exc}", file=sys.stderr)
            return 2
        if not plan_path.is_file():
            print(f"resume refused: missing {plan_path}", file=sys.stderr)
            return 2
        if not run_meta_path.is_file():
            print(
                f"resume refused: missing plan binding {run_meta_path}",
                file=sys.stderr,
            )
            return 2
        try:
            stored_plan = json.loads(
                safeio.read_text(plan_path, root=run_dir)
            )
        except (OSError, safeio.UnsafePathError, json.JSONDecodeError) as exc:
            print(f"resume refused: invalid plan.json: {exc}", file=sys.stderr)
            return 2
        try:
            run_meta = json.loads(
                safeio.read_text(run_meta_path, root=run_dir)
            )
        except (OSError, safeio.UnsafePathError, json.JSONDecodeError) as exc:
            print(f"resume refused: invalid run_meta.json: {exc}", file=sys.stderr)
            return 2
        if not isinstance(run_meta, dict) or run_meta.get(
            "schema_version"
        ) != RUN_META_SCHEMA:
            print("resume refused: invalid run_meta schema", file=sys.stderr)
            return 2
        if plan_sha256(stored_plan) != plan_digest:
            print("resume refused: plan hash mismatch", file=sys.stderr)
            return 2
        if run_meta.get("plan_sha256") != plan_digest:
            print("resume refused: run_meta plan hash mismatch", file=sys.stderr)
            return 2
        if run_meta.get("plan_file_sha256") != safeio.sha256_file(
            plan_path, root=run_dir
        ):
            print("resume refused: run_meta plan file hash mismatch", file=sys.stderr)
            return 2
        if run_meta.get("plan_version") != plan.get("plan_version"):
            print("resume refused: run_meta plan version mismatch", file=sys.stderr)
            return 2
        if (
            source_plan_sha256 is not None
            and run_meta.get("source_plan_sha256") != source_plan_sha256
        ):
            print("resume refused: source plan hash mismatch", file=sys.stderr)
            return 2

    cells_by_id = {cell["run_id"]: cell for cell in plan["cells"]}
    for row in existing:
        run_id = row.get("run_id")
        if run_id not in cells_by_id:
            print(f"resume refused: unknown run_id {run_id}", file=sys.stderr)
            return 2
        cell = cells_by_id[run_id]
        problem = identity_problem(row, cell, plan_sha256=plan_digest)
        if problem is not None:
            print(
                f"resume refused: data_integrity_error for {run_id}: {problem}",
                file=sys.stderr,
            )
            return 2

    if resume:
        for cell in plan["cells"]:
            attempts = [row for row in existing if row["run_id"] == cell["run_id"]]
            problem = unbound_artifact_problem(cell, attempts, run_dir)
            if problem is not None:
                print(
                    f"resume refused: data_integrity_error for "
                    f"{cell['run_id']}: {problem}",
                    file=sys.stderr,
                )
                return 2

    verifications = [models.verify_model(spec) for spec in config.MODEL_SPECS]
    blocked = [item for item in verifications if item.status != models.STATUS_VERIFIED]
    if blocked:
        for item in blocked:
            print(f"[BLOCKED] {item.spec.key}: {item.blocked_reason}", file=sys.stderr)
        return 5

    actual_sha = {item.spec.key: item.local_sha256 for item in verifications}
    for key, expected in plan.get("model_sha256", {}).items():
        if actual_sha.get(key) != expected:
            print(f"model SHA changed since planning: {key}", file=sys.stderr)
            return 5

    try:
        preflight = memory_guard.preflight()
    except Exception as exc:
        print(
            f"preflight exception; no model was started: "
            f"{type(exc).__name__}: {exc}",
            file=sys.stderr,
        )
        return 4
    if not preflight["ok"]:
        print(json.dumps(preflight, ensure_ascii=False, indent=2))
        print("preflight failed; no model was started", file=sys.stderr)
        return 4

    if resume:
        # All bindings and rows were validated above; only now touch the run dir.
        if not (run_dir / "preflight.json").exists():
            _atomic_write_json(
                run_dir / "preflight.json", preflight, root=run_dir
            )
        _atomic_write_json(
            run_dir / "resume_meta.json",
            {
                "schema_version": "day29-m3-resume-meta",
                "resumed_at_utc": utc_now(),
                "plan_sha256": plan_digest,
                "plan_file_sha256": safeio.sha256_file(plan_path, root=run_dir),
                "source_plan_sha256": run_meta.get("source_plan_sha256"),
                "pid": os.getpid(),
                "argv": sys.argv,
            },
            root=run_dir,
        )
    else:
        if run_dir.exists():
            if not _fresh_dir_adoptable(run_dir):
                print(f"refusing to overwrite {run_dir}", file=sys.stderr)
                return 2
        else:
            try:
                safeio.ensure_dir(run_dir.parent, root=config.PROJECT_ROOT)
                run_dir.mkdir(mode=0o700)
            except FileExistsError:
                if not _fresh_dir_adoptable(run_dir):
                    print(f"refusing to overwrite {run_dir}", file=sys.stderr)
                    return 2
        if lock_holder is None:
            lock_holder = RunLock(run_dir, config.PROJECT_ROOT)
        if not lock_holder.acquire():
            print(
                f"refused: could not lock run directory: {run_dir}",
                file=sys.stderr,
            )
            return 2
        # The lock is now held.  Re-check under the lock: a concurrent fresh
        # owner may have initialised (or adopted) this directory first.
        if not _fresh_dir_adoptable(run_dir):
            print(f"refusing to overwrite {run_dir}", file=sys.stderr)
            return 2
        try:
            assert_run_files_safe(run_dir)
        except ValueError as exc:
            print(f"refused: {exc}", file=sys.stderr)
            return 2
        _atomic_write_json(plan_path, plan, root=run_dir)
        plan_file_sha = safeio.sha256_file(plan_path, root=run_dir)
        _atomic_write_json(
            run_meta_path,
            {
                "schema_version": RUN_META_SCHEMA,
                "created_at_utc": utc_now(),
                "plan_sha256": plan_digest,
                "plan_file_sha256": plan_file_sha,
                "source_plan_sha256": source_plan_sha256,
                "plan_version": plan.get("plan_version"),
            },
            root=run_dir,
        )
        _atomic_write_json(
            run_dir / "preflight.json", preflight, root=run_dir
        )

    rows = list(existing)
    questions = {item["id"]: item for item in experiment.load_control_questions()}
    evidence_cache = {
        top_k: experiment.load_evidence(top_k=top_k)
        for top_k in {*CONTEXT_TOP_K.values(), *QUESTION_TOP_K.values()}
    }
    stopped_reason = None
    pending_exception: BaseException | None = None
    pending_keyboard_interrupt = False
    started_at = utc_now()

    for cell in plan["cells"]:
        attempts = [row for row in rows if row["run_id"] == cell["run_id"]]
        status = cell_status(cell, attempts, run_dir)
        if status == "completed_valid":
            continue
        if status == "data_integrity_error":
            stopped_reason = {
                "stage": "data_integrity_error",
                "run_id": cell["run_id"],
                "reason": "contradictory plan/attempt/artifact evidence",
            }
            break
        if cell["status"] != "planned":
            if attempts:
                continue
            if resume:
                # Do not synthesize historical overflow rows (for example
                # C04_q02) while resuming an existing run.  The plan still
                # classifies the cell as context_overflow; the journal stays
                # as it was.
                continue
            record = {
                "run_id": cell["run_id"],
                "config_id": cell["config_id"],
                "model_key": cell["model_key"],
                "context_size": cell["context_size"],
                "prompt_id": cell["prompt_id"],
                "question_id": cell["question_id"],
                "top_k": cell["top_k"],
                "status": "context_overflow",
                "prompt_tokens_measured": cell["prompt_tokens_measured"],
                "prompt_budget": cell["prompt_budget"],
                "prompt_sha256": cell["prompt_sha256"],
                "plan_sha256": plan_digest,
                "reason": cell["reason"],
            }
            rows.append(record)
            safeio.append_text(
                jsonl,
                json.dumps(record, ensure_ascii=False) + "\n",
                root=run_dir,
            )
            write_progress(run_dir, plan, rows, record["run_id"])
            continue

        if stop_event is not None and stop_event.is_set():
            stopped_reason = {
                "stage": "external_signal",
                "signal": "SIGTERM",
                "run_id": cell["run_id"],
            }
            break

        # Full start-phase guard immediately before every potential launch.
        try:
            check = memory_guard.preflight()
        except KeyboardInterrupt:
            pending_keyboard_interrupt = True
            stopped_reason = {
                "stage": "sigint",
                "run_id": cell["run_id"],
                "config_id": cell["config_id"],
                "reason": "KeyboardInterrupt during preflight",
            }
            break
        except Exception as exc:
            pending_exception = exc
            stopped_reason = {
                "stage": "preflight_exception",
                "run_id": cell["run_id"],
                "config_id": cell["config_id"],
                "error_type": type(exc).__name__,
                "reason": str(exc),
            }
            break
        if not check["ok"]:
            stopped_reason = {
                "stage": "preflight",
                "run_id": cell["run_id"],
                "config_id": cell["config_id"],
                "violations": check["violations"],
                "checks": check["checks"],
            }
            break

        evidence = evidence_cache[cell["top_k"]]
        print(
            f"[matrix] {cell['run_id']} {cell['model_key']} "
            f"ctx={cell['context_size']} {cell['prompt_id']} top{cell['top_k']} "
            f"prompt_tokens_plan={cell['prompt_tokens_measured']}",
            flush=True,
        )
        try:
            result = smoke.run_one(
                {
                    "id": cell["run_id"],
                    "model_key": cell["model_key"],
                    "context_size": cell["context_size"],
                    "prompt_id": cell["prompt_id"],
                    "question_id": cell["question_id"],
                    "top_k": cell["top_k"],
                },
                evidence,
                questions,
                run_dir / cell["config_id"],
                stop_event=stop_event,
                root=run_dir,
            )
        except KeyboardInterrupt:
            pending_keyboard_interrupt = True
            stopped_reason = {
                "stage": "sigint",
                "run_id": cell["run_id"],
                "config_id": cell["config_id"],
                "reason": "KeyboardInterrupt during cell execution",
            }
            break
        result["config_id"] = cell["config_id"]
        result["attempt"] = len(attempts) + 1
        result["plan_sha256"] = plan_digest
        result["status"] = _attempt_status(result, run_dir, cell)
        rows.append(result)
        safeio.append_text(
            jsonl, json.dumps(result, ensure_ascii=False) + "\n", root=run_dir
        )
        write_progress(run_dir, plan, rows, cell["run_id"])

        if result["status"] != "completed_valid":
            guard = result.get("guard") or {}
            termination = guard.get("termination") or {}
            external = bool(guard.get("external_signal")) or (
                stop_event is not None and stop_event.is_set()
            )
            stopped_reason = {
                "stage": "external_signal" if external else result["status"],
                "run_id": cell["run_id"],
                "reason": result.get("failure_reason")
                or guard.get("stop_reason")
                or result["status"],
                "termination": termination,
            }
            break

    cell_summary = attempts_summary(rows, run_dir, plan)
    valid_by_id: dict[str, dict] = {}
    for row in rows:
        if row.get("status") == "context_overflow":
            continue
        if _attempt_status(row, run_dir, cells_by_id[row["run_id"]]) == "completed_valid":
            valid_by_id.setdefault(row["run_id"], row)
    valid_rows = list(valid_by_id.values())
    metrics = aggregate(valid_rows)
    summary = {
        "schema_version": "day29-m3-matrix.v2",
        "eval_version": evaluation.EVAL_VERSION,
        "rubric_sha256": evaluation.rubric_sha256(),
        "plan_sha256": plan_digest,
        "context_top_k": {str(k): v for k, v in CONTEXT_TOP_K.items()},
        "question_top_k": dict(QUESTION_TOP_K),
        "started_at_utc": started_at,
        "finished_at_utc": utc_now(),
        "run_dir": str(run_dir.relative_to(config.PROJECT_ROOT)),
        "cells_total": len(plan["cells"]),
        "planned": plan.get("counts", {}).get(
            "planned", sum(1 for cell in plan["cells"] if cell["status"] == "planned")
        ),
        "completed_valid": cell_summary["cells"]["completed_valid"],
        "quality_evaluated": metrics["quality_evaluated"],
        "quality_usable": metrics["quality_usable"],
        "quality_complete": metrics["quality_complete"],
        "quality_not_computed": metrics["quality_not_computed"],
        "quality_accuracy": metrics["accuracy"],
        "execution_valid": metrics["execution_valid"],
        "factual_correct": metrics["factual_correct"],
        "guard_interrupted": cell_summary["cells"]["guard_interrupted"],
        "timeout": cell_summary["cells"]["timeout"],
        "failed": cell_summary["cells"]["failed"],
        "interrupted": cell_summary["cells"]["interrupted"],
        "context_overflow": cell_summary["cells"]["context_overflow"],
        "not_started": cell_summary["cells"]["not_started"],
        "data_integrity_error": cell_summary["cells"]["data_integrity_error"],
        "attempts": cell_summary["attempts"],
        "termination_failed_attempts": cell_summary["termination_failed_attempts"],
        "guard_stopped": stopped_reason is not None
        and stopped_reason.get("stage") in {"guard", "guard_interrupted"},
        "stopped_reason": stopped_reason,
        "preflight": preflight,
        "metrics": metrics,
        "cells": [
            {"run_id": cell["run_id"], "status": cell_status(
                cell,
                [row for row in rows if row["run_id"] == cell["run_id"]],
                run_dir,
            )}
            for cell in plan["cells"]
        ],
        "runs": rows,
    }
    summary_target = run_dir / "summary.json"
    stopped_target = run_dir / "stopped.json"
    if resume and summary_target.exists():
        # Never overwrite a historical summary on resume.
        summary_target = _resume_evidence_path(run_dir, "summary_resume")
    if resume and stopped_target.exists():
        stopped_target = _resume_evidence_path(run_dir, "stopped_resume")
    if stopped_reason is None or stopped_reason.get("stage") != "external_signal":
        _atomic_write_json(summary_target, summary, root=run_dir)
    _atomic_write_json(stopped_target, stopped_reason or {}, root=run_dir)
    write_progress(run_dir, plan, rows, rows[-1]["run_id"] if rows else None)
    if pending_exception is not None:
        raise pending_exception
    if pending_keyboard_interrupt:
        raise KeyboardInterrupt
    print(
        f"[matrix] completed_valid={summary['completed_valid']} "
        f"overflow={summary['context_overflow']} stopped={stopped_reason}",
        flush=True,
    )
    print(f"[matrix] wrote {run_dir}")
    if stopped_reason is None:
        return 0
    return 130 if stopped_reason.get("stage") == "external_signal" else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Day29 M3 full matrix")
    parser.add_argument(
        "--plan", action="store_true", help="measure prompts and write a plan"
    )
    parser.add_argument(
        "--plan-out",
        type=Path,
        help="explicit output path for --plan/--refresh (never m3_plan.json)",
    )
    parser.add_argument(
        "--plan-path",
        type=Path,
        help="explicit input plan for --run/--resume",
    )
    parser.add_argument(
        "--plan-sha256",
        help="expected SHA-256 of the selected plan file",
    )
    parser.add_argument("--run", action="store_true", help="run planned cells")
    parser.add_argument("--refresh", action="store_true", help="recompute statuses from stored counts")
    parser.add_argument("--approved", action="store_true", help="confirm matrix approval")
    parser.add_argument("--resume", type=Path, help="resume an interrupted run dir")
    args = parser.parse_args(argv)

    if args.plan:
        if args.plan_out is None:
            print(
                "REFUSED: --plan requires explicit --plan-out",
                file=sys.stderr,
            )
            return 2
        if is_historical_result_path(args.plan_out):
            print(
                "REFUSED: --plan-out points at a historical artifact",
                file=sys.stderr,
            )
            return 2
        if args.plan_out.exists():
            print(
                f"REFUSED: --plan-out already exists: {args.plan_out}",
                file=sys.stderr,
            )
            return 2
        probe_dir = config.RESULTS_DIR / "_planning_tmp"
        plan = build_plan(probe_dir)
        try:
            path = write_plan(plan, args.plan_out)
        except (OSError, PermissionError) as exc:
            print(f"REFUSED: cannot write plan: {exc}", file=sys.stderr)
            return 2
        if probe_dir.exists() and not any(probe_dir.iterdir()):
            probe_dir.rmdir()
        print(
            f"[plan] cells={plan['counts']['cells']} "
            f"planned={plan['counts']['planned']} "
            f"overflow={plan['counts']['context_overflow']}"
        )
        for cell in plan["cells"]:
            if cell["status"] != "planned":
                print(
                    f"[plan] SKIP {cell['run_id']} {cell['model_key']} "
                    f"ctx={cell['context_size']} {cell['prompt_id']} "
                    f"({cell['reason']})"
                )
        print(f"[plan] wrote {path}")
        return 0

    if args.refresh:
        if args.plan_path is None:
            print("REFUSED: --refresh requires --plan-path", file=sys.stderr)
            return 2
        if args.plan_out is None:
            print("REFUSED: --refresh requires explicit --plan-out", file=sys.stderr)
            return 2
        if is_historical_result_path(args.plan_path):
            print(
                "REFUSED: --refresh cannot use a historical plan as input",
                file=sys.stderr,
            )
            return 2
        try:
            plan = load_plan(args.plan_path)
            plan = refresh_plan_statuses(plan)
            path = write_plan(plan, args.plan_out)
        except (OSError, ValueError, PermissionError, json.JSONDecodeError) as exc:
            print(f"REFUSED: cannot refresh plan: {exc}", file=sys.stderr)
            return 2
        print(
            f"[plan] refreshed cells={plan['counts']['cells']} "
            f"planned={plan['counts']['planned']} "
            f"overflow={plan['counts']['context_overflow']}"
        )
        for cell in plan["cells"]:
            if cell["status"] != "planned":
                print(
                    f"[plan] SKIP {cell['run_id']} {cell['model_key']} "
                    f"ctx={cell['context_size']} {cell['prompt_id']} "
                    f"({cell['reason']})"
                )
        print(f"[plan] wrote {path}")
        return 0

    if args.run:
        if not args.approved:
            print("REFUSED: --run requires --approved", file=sys.stderr)
            return 2
        if args.plan_path is None:
            print("REFUSED: --run requires explicit --plan-path", file=sys.stderr)
            return 2
        try:
            plan, source_sha = load_verified_plan(
                args.plan_path, args.plan_sha256
            )
        except (PlanValidationError, OSError) as exc:
            print(f"REFUSED: {exc}", file=sys.stderr)
            return 2

        stop_event = threading.Event()

        def _request_stop(signum, frame) -> None:  # noqa: ARG001
            stop_event.set()

        previous_term = signal.signal(signal.SIGTERM, _request_stop)
        previous_int = signal.signal(signal.SIGINT, _request_stop)
        try:
            if args.resume:
                return run_matrix(
                    plan,
                    args.resume,
                    resume=True,
                    stop_event=stop_event,
                    source_plan_sha256=source_sha,
                )
            return run_matrix(
                plan,
                config.RESULTS_DIR / f"m3_matrix_{utc_stamp()}",
                stop_event=stop_event,
                source_plan_sha256=source_sha,
            )
        finally:
            signal.signal(signal.SIGTERM, previous_term)
            signal.signal(signal.SIGINT, previous_int)

    if args.resume:
        print("REFUSED: --resume requires --run", file=sys.stderr)
        return 2

    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
