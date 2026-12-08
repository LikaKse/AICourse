"""Offline demonstration: schema, context overflow, B3, tokenizer and gates."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from day26_core import (  # noqa: E402
    A_RSS_LIMIT_BYTES,
    EXPECTED_MODEL_A_REVISION,
    EXPECTED_MODEL_A_SHA256,
    EXPECTED_MODEL_FILE_SPECS,
    RUN_SPECS,
    check_context,
    row_fingerprint,
    comparison_valid,
    evaluate_b3,
    _gate_a,
    make_context_overflow_result,
    output_token_comparable,
)
from run_experiment import make_not_run_result  # noqa: E402


def valid_a_row(run_id: str) -> dict:
    spec = RUN_SPECS[run_id]
    return {
        "run_id": run_id,
        "experiment_type": "cli",
        "run_kind": spec["run_kind"],
        "status": "completed",
        "experiment_status": "success",
        "stop_reason": None,
        "requires_reboot": False,
        "next_runs_blocked_reason": None,
        "model_id": "qwen2.5-1.5b-q4_k_m",
        "model_revision": EXPECTED_MODEL_A_REVISION,
        "model_file_sha256": EXPECTED_MODEL_A_SHA256,
        "model_files": [dict(item) for item in EXPECTED_MODEL_FILE_SPECS["A"]],
        "model_quantization": spec["model_quantization"],
        "runtime_name": spec["runtime_name"],
        "runtime_version": spec["runtime_version"],
        "runtime_build": spec["runtime_build"],
        "runtime_commit": spec["runtime_commit"],
        "prompt_id": spec["prompt_id"],
        "prompt_sha256": spec["prompt_sha256"],
        "context_size": spec["context_size"],
        "prompt_tokens_actual": 100,
        "output_tokens_target": 64,
        "output_tokens_actual": 64,
        "reserve_tokens": 64,
        "context_overflow_risk": False,
        "threads": 4,
        "batch_size": 512,
        "seed": 42,
        "temperature": 0.0,
        "top_p": 1.0,
        "load_time_s": 1.5,
        "cli_prompt_eval_ms": 1000,
        "server_ttft_ms": None,
        "prompt_eval_time_s": 1.0,
        "prompt_tokens_per_sec": 100.0,
        "generation_time_s": 3.0,
        "generation_tokens_per_sec": 21.33,
        "total_time_s": 5.5,
        "rss_peak_bytes": A_RSS_LIMIT_BYTES - 1,
        "rss_peak_source": "time -l",
        "rss_scope": "cli_process",
        "server_rss_operational_bytes": None,
        "server_process_rss_peak_bytes": None,
        "operational_rss_limit_exceeded": False,
        "limit_exceeded": False,
        "b1_boot_id": "boot-demo",
        "b2_boot_id": "boot-demo",
        "b3_boot_id": "boot-demo",
        "b1_id": "b1_demo",
        "b2_id": f"b2_{run_id}",
        "b3_id": f"b3_{run_id}",
        "b2_run_id": run_id,
        "b3_run_id": run_id,
        "b2_timestamp": "2026-12-07T00:00:00Z",
        "b1_timestamp": "2026-12-06T23:59:59Z",
        "run_started_at": "2026-12-07T00:00:01Z",
        "run_finished_at": "2026-12-07T00:00:02Z",
        "b3_timestamp": "2026-12-07T00:00:03Z",
        "b1_swap_used_mb": 100.0,
        "b2_swap_used_mb": 110.0,
        "b3_swap_used_mb": 120.0,
        "b2_swap_delta_mb": 10.0,
        "b3_swap_delta_mb": 10.0,
        "b3_swap_abs_delta_mb": 10.0,
        "swap_free_mb": 1024.0,
        "memory_pressure": "normal",
        "thermal_state": "normal",
        "thermal_throttled": False,
        "b3_status": "restored",
        "b3_restored": True,
        "llm_processes_remaining": 0,
        "comparison_valid": False,
        "comparison_reason": "not_computed",
        "notes": None,
    }


def registry_for(rows):
    registry = []
    for row in rows:
        spec = RUN_SPECS[row["run_id"]]
        reserve = {
            "record_type": "reserve",
            "run_id": row["run_id"],
            "boot_id": row["b1_boot_id"],
            "role": spec["role"],
            "model_id": spec["model_id"],
            "model_revision": spec["model_revision"],
            "model_quantization": spec["model_quantization"],
            "context_size": spec["context_size"],
            "prompt_id": spec["prompt_id"],
            "prompt_sha256": spec["prompt_sha256"],
            "experiment_type": "cli",
            "run_kind": spec["run_kind"],
        }
        registry.append(reserve)
        fingerprint = row_fingerprint(row)
        registry.append(
            dict(
                reserve,
                record_type="seal",
                result_sha256=fingerprint,
                status=row["status"],
                experiment_status=row["experiment_status"],
            )
        )
        registry.append(
            dict(
                reserve,
                record_type="publish",
                result_sha256=fingerprint,
                result_file_sha256="0" * 64,
                jsonl_line_sha256="0" * 64,
                out_dir="/tmp/day26-test-out",
                status=row["status"],
                experiment_status=row["experiment_status"],
            )
        )
    return registry


def main() -> int:
    overflow = check_context(
        prompt_tokens_actual=500,
        output_tokens_target=128,
        reserve_tokens=64,
        context_size=512,
    )
    overflow_row = make_context_overflow_result(
        experiment_type="cli",
        prompt_tokens_actual=500,
        output_tokens_target=128,
        reserve_tokens=64,
        context_size=512,
    )
    tokenizer_not_run = make_not_run_result(
        run_id="a_ctx_512",
        experiment_type="cli",
        stop_reason="tokenizer_unavailable",
        prompt_id="context_sweep",
        context_size=512,
        output_tokens_target=64,
        reserve_tokens=32,
    )
    b3 = evaluate_b3(
        b2_swap_used_mb=700,
        b3_swap_used_mb=760,
        swap_free_mb=800,
        memory_pressure_ok=True,
        memory_pressure_critical=False,
        llm_processes_remaining=0,
        swap_growth_after_stop_mb=0,
    )
    demo_rows = [
        valid_a_row(name)
        for name in (
            "a_cold_short",
            "a_warm_short",
            "a_medium",
            "a_long",
            "a_ctx_512",
            "a_ctx_1024",
            "a_ctx_2048",
            "a_ctx_4096",
        )
    ]
    gate = _gate_a(demo_rows, registry_rows=registry_for(demo_rows))
    result = {
        "overflow_check": overflow,
        "not_run_row": overflow_row,
        "tokenizer_not_run_row": tokenizer_not_run,
        "b3": b3,
        "gate_a_demo": gate.to_dict(),
        "output_tokens_comparable": output_token_comparable(100, 104),
        "comparison_demo": comparison_valid(
            dict(demo_rows[0], output_tokens_actual=100),
            dict(demo_rows[1], output_tokens_actual=104),
            b2_previous_swap_used_mb=700,
            b2_current_swap_used_mb=710,
        ),
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
