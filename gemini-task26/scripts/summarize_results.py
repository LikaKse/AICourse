"""Offline summary of Day26 results with strict validation.

Невалидные записи и дубликаты run_id не попадают в успешную статистику.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from day26_core import (  # noqa: E402
    B_REQUIRED_RUNS,
    MANDATORY_A_RUNS,
    _gate_a,
    _gate_a8192,
    _gate_b,
    _gate_b8192,
    load_trusted_registry_rows,
    validate_result_row,
)

BOOL_FIELDS = {
    "requires_reboot",
    "context_overflow_risk",
    "thermal_throttled",
    "b3_restored",
    "operational_rss_limit_exceeded",
    "limit_exceeded",
    "comparison_valid",
}
INT_FIELDS = {
    "context_size",
    "prompt_tokens_actual",
    "output_tokens_target",
    "output_tokens_actual",
    "reserve_tokens",
    "threads",
    "batch_size",
    "seed",
    "rss_peak_bytes",
    "llm_processes_remaining",
}
FLOAT_FIELDS = {
    "temperature",
    "top_p",
    "load_time_s",
    "cli_prompt_eval_ms",
    "server_ttft_ms",
    "prompt_eval_time_s",
    "prompt_tokens_per_sec",
    "generation_time_s",
    "generation_tokens_per_sec",
    "total_time_s",
    "b1_swap_used_mb",
    "b2_swap_used_mb",
    "b3_swap_used_mb",
    "b2_swap_delta_mb",
    "b3_swap_delta_mb",
    "b3_swap_abs_delta_mb",
    "swap_free_mb",
}


def coerce_row(row: dict[str, Any]) -> dict[str, Any]:
    """CSV приходит строками; привести только известные типы, null не в 0."""
    result = dict(row)
    required_strings = {"run_id", "experiment_type", "status", "experiment_status"}
    for name, value in list(result.items()):
        if isinstance(value, str) and value.strip() == "" and name not in required_strings:
            result[name] = None
    for name in BOOL_FIELDS:
        value = result.get(name)
        if isinstance(value, str):
            lowered = value.strip().lower()
            if lowered == "":
                result[name] = None
            elif lowered in {"true", "1"}:
                result[name] = True
            elif lowered in {"false", "0"}:
                result[name] = False
    for name in INT_FIELDS:
        value = result.get(name)
        if isinstance(value, str):
            text = value.strip()
            if text == "":
                result[name] = None
            elif text.lstrip("-").isdigit():
                result[name] = int(text)
    for name in FLOAT_FIELDS:
        value = result.get(name)
        if isinstance(value, str):
            text = value.strip()
            if text == "":
                result[name] = None
            else:
                try:
                    result[name] = float(text)
                except ValueError:
                    pass
    return result


def read_rows(path: Path) -> list[dict[str, Any]]:
    if path.suffix.lower() == ".json":
        payload = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(payload, list):
            rows = payload
        elif isinstance(payload, dict) and isinstance(payload.get("runs"), list):
            rows = payload["runs"]
        else:
            rows = [payload]
        return [row for row in rows if isinstance(row, dict)]
    if path.suffix.lower() == ".jsonl":
        rows = []
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            parsed = json.loads(line)
            if not isinstance(parsed, dict):
                raise ValueError("jsonl row is not an object")
            rows.append(parsed)
        return rows
    with path.open(encoding="utf-8") as handle:
        return [coerce_row(row) for row in csv.DictReader(handle)]


def validate_rows(
    rows: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    invalid: list[dict[str, Any]] = []
    valid: list[dict[str, Any]] = []
    seen: dict[str, int] = {}
    duplicates: list[str] = []
    for index, row in enumerate(rows):
        errors = validate_result_row(row)
        run_id = row.get("run_id")
        if isinstance(run_id, str) and run_id:
            if run_id in seen:
                duplicates.append(run_id)
                errors = list(errors) + ["duplicate_run_id"]
            else:
                seen[run_id] = index
        if errors:
            invalid.append(
                {
                    "index": index,
                    "run_id": run_id,
                    "errors": sorted(set(errors)),
                }
            )
        else:
            valid.append(row)
    return valid, invalid, sorted(set(duplicates))


def apply_dataset_gates(
    rows: list[dict[str, Any]],
    *,
    registry_rows: list[dict[str, Any]] | None = None,
    verify_publication: bool = False,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Exclude rows that fail Gate A/B or registry reserve+seal checks."""
    gated = [
        row
        for row in rows
        if row.get("status") in {"completed", "aborted"}
    ]
    by_id = {row.get("run_id"): row for row in gated}
    failed: dict[str, list[str]] = {}

    def mark(run_ids: list[str] | tuple[str, ...], reason: str) -> None:
        for run_id in run_ids:
            if run_id in by_id:
                failed.setdefault(run_id, []).append(reason)

    a_present = [run_id for run_id in MANDATORY_A_RUNS if run_id in by_id]
    a_complete = len(a_present) == len(MANDATORY_A_RUNS)
    b_present = [
        run_id
        for run_id in (*B_REQUIRED_RUNS, "b_ctx_8192")
        if run_id in by_id
    ]
    a8192_run_id = "a_ctx_8192" if "a_ctx_8192" in by_id else None
    if not a_complete and a8192_run_id:
        mark([a8192_run_id], "a_prerequisites_missing")
    if a_present and not a_complete:
        mark(a_present, "a_dataset_incomplete")
        if a8192_run_id:
            mark([a8192_run_id], "a_dataset_incomplete")
    a_gate = None
    if a_complete:
        a_rows = [by_id[run_id] for run_id in MANDATORY_A_RUNS]
        a_gate = _gate_a(a_rows, registry_rows=registry_rows, verify_publication=verify_publication)
        if not a_gate.passed:
            dataset_error = list(a_gate.errors.get("dataset", ()))
            for run_id in MANDATORY_A_RUNS:
                errors = list(a_gate.errors.get(run_id, ()))
                if dataset_error:
                    errors = dataset_error + errors
                failed[run_id] = errors or ["a_gate_failed"]
            mark(b_present, "a_gate_failed")
            if a8192_run_id:
                mark([a8192_run_id], "a_gate_failed")
    if b_present and not a_complete:
        mark(b_present, "a_prerequisites_missing")
    if a_gate is not None and a_gate.passed:
        a8192 = by_id.get("a_ctx_8192")
        a8192_ok = False
        if a8192 is None:
            mark(b_present, "a8192_prerequisites_missing")
        else:
            a8192_gate = _gate_a8192(
                [by_id[run_id] for run_id in MANDATORY_A_RUNS],
                a8192,
                registry_rows=registry_rows,
                verify_publication=verify_publication,
            )
            if not a8192_gate.passed:
                failed["a_ctx_8192"] = list(
                    a8192_gate.errors.get("a_ctx_8192", ("gate_a8192_failed",))
                )
                mark(b_present, "a8192_gate_failed")
            else:
                a8192_ok = True
        if a8192_ok:
            b_rows = [by_id[item] for item in B_REQUIRED_RUNS if item in by_id]
            b_ok = False
            if len(b_rows) == len(B_REQUIRED_RUNS):
                b_gate = _gate_b(
                    [by_id[run_id] for run_id in MANDATORY_A_RUNS],
                    a8192,
                    b_rows,
                    registry_rows=registry_rows,
                    verify_publication=verify_publication,
                )
                if b_gate.passed:
                    b_ok = True
                else:
                    for run_id in B_REQUIRED_RUNS:
                        errors = list(b_gate.errors.get(run_id, ()))
                        if errors:
                            failed[run_id] = errors
            if b_present and not b_ok:
                mark(b_present, "b_prerequisites_missing")
            b8192 = by_id.get("b_ctx_8192")
            if b8192 is not None:
                if not b_ok:
                    failed["b_ctx_8192"] = ["b_prerequisites_missing"]
                else:
                    b8192_gate = _gate_b8192(
                        [by_id[run_id] for run_id in MANDATORY_A_RUNS],
                        a8192,
                        [by_id[item] for item in B_REQUIRED_RUNS],
                        b8192,
                        registry_rows=registry_rows,
                        verify_publication=verify_publication,
                    )
                    if not b8192_gate.passed:
                        failed["b_ctx_8192"] = list(
                            b8192_gate.errors.get(
                                "b_ctx_8192", ("gate_b8192_failed",)
                            )
                        )

    valid: list[dict[str, Any]] = []
    invalid: list[dict[str, Any]] = []
    for index, row in enumerate(rows):
        run_id = row.get("run_id")
        if run_id in failed:
            invalid.append(
                {
                    "index": index,
                    "run_id": run_id,
                    "errors": sorted(set(failed[run_id])),
                }
            )
        else:
            valid.append(row)
    return valid, invalid


def _summarize(
    rows: list[dict[str, Any]],
    *,
    registry_rows: list[dict[str, Any]] | None = None,
    verify_publication: bool = False,
) -> dict[str, Any]:
    valid, invalid, duplicates = validate_rows(rows)
    valid, gate_invalid = apply_dataset_gates(
        valid,
        registry_rows=registry_rows,
        verify_publication=verify_publication,
    )
    invalid.extend(gate_invalid)
    rss_values = [
        row["rss_peak_bytes"]
        for row in valid
        if isinstance(row.get("rss_peak_bytes"), int)
        and not isinstance(row.get("rss_peak_bytes"), bool)
    ]
    return {
        "schema_version": "day26-summary-v2",
        "runs_total": len(rows),
        "valid_runs": len(valid),
        "invalid_runs": len(invalid),
        "duplicate_run_ids": duplicates,
        "invalid_details": invalid,
        "completed": sum(1 for row in valid if row.get("status") == "completed"),
        "aborted": sum(1 for row in valid if row.get("status") == "aborted"),
        "not_run": sum(1 for row in valid if row.get("status") == "NOT RUN"),
        "success": sum(
            1 for row in valid if row.get("experiment_status") == "success"
        ),
        "failed": sum(
            1
            for row in valid
            if row.get("experiment_status")
            not in {None, "", "success", "not_run"}
        ),
        "requires_reboot": sum(
            1 for row in valid if row.get("requires_reboot") is True
        ),
        "rss_peak_max_bytes": max(rss_values) if rss_values else None,
    }


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    return _summarize(
        rows,
        registry_rows=load_trusted_registry_rows(),
        verify_publication=True,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Summarize Day26 results")
    parser.add_argument("path", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if not args.path.is_file():
        print(f"ERROR: results file not found: {args.path}", file=sys.stderr)
        return 2
    try:
        rows = read_rows(args.path)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"ERROR: cannot read results: {exc}", file=sys.stderr)
        return 2
    summary = summarize(rows)
    text = json.dumps(summary, ensure_ascii=False, indent=2)
    if args.out:
        if args.out.exists():
            print(f"ERROR: output exists: {args.out}", file=sys.stderr)
            return 2
        args.out.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if summary["invalid_runs"] == 0 and not summary["duplicate_run_ids"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
