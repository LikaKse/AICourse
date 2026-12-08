import dataclasses
import json
import unittest
from pathlib import Path

import day26_core as c
from day26_core import (
    A_RSS_LIMIT_BYTES,
    B_RSS_LIMIT_BYTES,
    EXPECTED_MODEL_A_REVISION,
    EXPECTED_MODEL_A_SHA256,
    EXPECTED_MODEL_B_REVISION,
    EXPECTED_MODEL_B_SHA256,
    EXPECTED_MODEL_FILE_SPECS,
    A_CONTEXT_RUNS,
    B_CONTEXT_RUNS,
    GateResult,
    evaluate_b3,
    temporal_metric_errors,
)


def valid_row(
    run_id,
    *,
    role="A",
    rss=None,
    status="completed",
    experiment_status="success",
    experiment_type="cli",
    boot="boot-1",
):
    b1 = 100.0
    b2 = 110.0
    b3 = 120.0
    revision = EXPECTED_MODEL_A_REVISION if role == "A" else EXPECTED_MODEL_B_REVISION
    sha = EXPECTED_MODEL_A_SHA256 if role == "A" else EXPECTED_MODEL_B_SHA256
    limit = A_RSS_LIMIT_BYTES if role == "A" else B_RSS_LIMIT_BYTES
    spec = c.RUN_SPECS.get(run_id, {
        "run_kind": "context",
        "prompt_id": "context_sweep",
        "prompt_sha256": c.CONTEXT_SWEEP_PROMPT_SHA256,
        "context_size": 4096,
        "runtime_build": c.EXPECTED_RUNTIME_PROVENANCE["runtime_build"],
        "runtime_commit": c.EXPECTED_RUNTIME_PROVENANCE["runtime_commit"],
        "model_quantization": c.EXPECTED_MODEL_QUANTIZATION,
    })
    return {
        "run_id": run_id,
        "experiment_type": experiment_type,
        "run_kind": spec["run_kind"],
        "status": status,
        "experiment_status": experiment_status,
        "stop_reason": None,
        "requires_reboot": False,
        "next_runs_blocked_reason": None,
        "model_id": "qwen2.5-1.5b-q4_k_m" if role == "A" else "qwen2.5-7b-q4_k_m",
        "model_revision": revision,
        "model_file_sha256": sha,
        "model_files": [dict(item) for item in EXPECTED_MODEL_FILE_SPECS[role]],
        "model_quantization": spec["model_quantization"],
        "runtime_name": "llama.cpp",
        "runtime_version": "b13044",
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
        "prompt_tokens_per_sec": 100.0,
        "generation_tokens_per_sec": 20.0,
        "total_time_s": 5.0,
        "operational_rss_limit_exceeded": False,
        "limit_exceeded": False,
        "rss_scope": "cli_process",
        "rss_peak_source": "time -l",
        "rss_peak_bytes": (limit - 1) if rss is None else rss,
        "b1_boot_id": boot,
        "b2_boot_id": boot,
        "b3_boot_id": boot,
        "b1_id": "b1_boot-1",
        "b2_id": f"b2_{run_id}",
        "b3_id": f"b3_{run_id}",
        "b2_run_id": run_id,
        "b3_run_id": run_id,
        "b2_timestamp": "2026-12-07T00:00:00Z",
        "b1_timestamp": "2026-12-06T23:59:59Z",
        "run_started_at": "2026-12-07T00:00:01Z",
        "run_finished_at": "2026-12-07T00:00:02Z",
        "b3_timestamp": "2026-12-07T00:00:03Z",
        "b1_swap_used_mb": b1,
        "b2_swap_used_mb": b2,
        "b3_swap_used_mb": b3,
        "b2_swap_delta_mb": 10.0,
        "b3_swap_delta_mb": 10.0,
        "b3_swap_abs_delta_mb": 10.0,
        "swap_free_mb": 1024,
        "memory_pressure": "normal",
        "thermal_state": "normal",
        "thermal_throttled": False,
        "b3_status": "restored",
        "b3_restored": True,
        "llm_processes_remaining": 0,
        "cli_prompt_eval_ms": 1000,
        "server_ttft_ms": None,
        "prompt_eval_time_s": 1.0,
        "generation_time_s": 3.0,
        "server_rss_operational_bytes": None,
        "server_process_rss_peak_bytes": None,
        "comparison_valid": False,
        "comparison_reason": "not_computed",
        "notes": None,
    }


def a_rows():
    return [
        valid_row(name)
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


def b_rows():
    return [valid_row("b_ctx_2048", role="B"), valid_row("b_ctx_4096", role="B")]


def registry_for(rows):
    registry = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        spec = c.RUN_SPECS.get(row.get("run_id"))
        if spec is None or row.get("status") not in {"completed", "aborted"}:
            continue
        reserve = {
            "record_type": "reserve",
            "run_id": row["run_id"],
            "boot_id": row.get("b1_boot_id"),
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
        try:
            fingerprint = c.row_fingerprint(row)
        except (TypeError, ValueError):
            continue
        seal = dict(
            reserve,
            record_type="seal",
            result_sha256=fingerprint,
            status=row.get("status"),
            experiment_status=row.get("experiment_status"),
        )
        publish = dict(
            reserve,
            record_type="publish",
            result_sha256=fingerprint,
            result_file_sha256="0" * 64,
            jsonl_line_sha256="0" * 64,
            out_dir="/tmp/day26-test-out",
            status=row.get("status"),
            experiment_status=row.get("experiment_status"),
        )
        registry.extend([reserve, seal, publish])
    return registry


def gate_a(rows, **kwargs):
    kwargs.setdefault("registry_rows", registry_for(rows))
    return c._gate_a(rows, **kwargs)


def gate_a8192(a_rows, a8192_row, **kwargs):
    rows = list(a_rows) + ([a8192_row] if isinstance(a8192_row, dict) else [])
    kwargs.setdefault("registry_rows", registry_for(rows))
    return c._gate_a8192(a_rows, a8192_row, **kwargs)


def gate_b(a_rows, a8192_row, b_rows, **kwargs):
    rows = list(a_rows) + ([a8192_row] if isinstance(a8192_row, dict) else [])
    rows += list(b_rows)
    kwargs.setdefault("registry_rows", registry_for(rows))
    return c._gate_b(a_rows, a8192_row, b_rows, **kwargs)


def gate_b8192(a_rows, a8192_row, b_rows, b8192_row, **kwargs):
    rows = list(a_rows) + ([a8192_row] if isinstance(a8192_row, dict) else [])
    rows += list(b_rows)
    rows += ([b8192_row] if isinstance(b8192_row, dict) else [])
    kwargs.setdefault("registry_rows", registry_for(rows))
    return c._gate_b8192(a_rows, a8192_row, b_rows, b8192_row, **kwargs)


class SafetyLimitsTest(unittest.TestCase):
    def test_b3_restored(self):
        result = evaluate_b3(
            b2_swap_used_mb=700,
            b3_swap_used_mb=760,
            swap_free_mb=800,
            memory_pressure_ok=True,
            memory_pressure_critical=False,
            llm_processes_remaining=0,
            swap_growth_after_stop_mb=0,
        )
        self.assertEqual(result["b3_status"], "restored")
        self.assertEqual(result["b3_swap_abs_delta_mb"], 60)
        self.assertFalse(result["requires_reboot"])

    def test_b3_not_restored_unavailable_and_negative(self):
        result = evaluate_b3(
            b2_swap_used_mb=700,
            b3_swap_used_mb=1100,
            swap_free_mb=400,
            memory_pressure_ok=False,
            memory_pressure_critical=True,
            llm_processes_remaining=1,
            swap_growth_after_stop_mb=100,
        )
        self.assertEqual(result["b3_status"], "not_restored")
        self.assertTrue(result["requires_reboot"])
        unavailable = evaluate_b3(
            b2_swap_used_mb=700,
            b3_swap_used_mb=None,
            swap_free_mb=None,
            memory_pressure_ok=None,
            memory_pressure_critical=None,
            llm_processes_remaining=None,
            swap_growth_after_stop_mb=None,
            unavailable=True,
        )
        self.assertEqual(unavailable["b3_status"], "unavailable")
        self.assertTrue(unavailable["requires_reboot"])
        negative = evaluate_b3(
            b2_swap_used_mb=-100,
            b3_swap_used_mb=-90,
            swap_free_mb=800,
            memory_pressure_ok=True,
            memory_pressure_critical=False,
            llm_processes_remaining=0,
            swap_growth_after_stop_mb=0,
        )
        self.assertEqual(negative["b3_status"], "unavailable")

    def test_gate_a_passes(self):
        gate = gate_a(a_rows())
        self.assertTrue(gate.passed, gate)
        self.assertEqual(gate.gate, "A")
        self.assertTrue(gate.dataset_fingerprint)

    def test_gate_a_requires_fixed_run_set(self):
        self.assertFalse(gate_a([]).passed)
        self.assertFalse(gate_a(a_rows()[:-1]).passed)
        extra = a_rows() + [valid_row("a_ctx_8192")]
        self.assertFalse(gate_a(extra).passed)
        with self.assertRaises(TypeError):
            gate_a([], mandatory_run_ids=())
        with self.assertRaises(TypeError):
            gate_a([], mandatory_run_ids=None)

    def test_gate_b_requires_fixed_run_set(self):
        a_gate = gate_a(a_rows())
        a8192 = valid_row("a_ctx_8192")
        self.assertTrue(gate_a8192(a_rows(), a8192).passed)
        with self.assertRaises(TypeError):
            gate_b(a_rows(), a8192, [], required_run_ids=())
        with self.assertRaises(TypeError):
            gate_b(a_rows(), a8192, [], required_run_ids=None)

    def test_gate_a_rejects_duplicate_run_id(self):
        rows = a_rows()
        rows.append(dict(rows[0]))
        self.assertFalse(gate_a(rows).passed)

    def test_gate_a_rejects_reused_b2_b3(self):
        rows = a_rows()
        rows[1]["b2_id"] = rows[0]["b2_id"]
        self.assertFalse(gate_a(rows).passed)
        rows = a_rows()
        rows[1]["b3_id"] = rows[0]["b3_id"]
        self.assertFalse(gate_a(rows).passed)

    def test_gate_a_rejects_wrong_snapshot_run_and_boot(self):
        rows = a_rows()
        rows[0]["b2_run_id"] = "other"
        self.assertFalse(gate_a(rows).passed)
        rows = a_rows()
        rows[0]["b3_boot_id"] = "other-boot"
        self.assertFalse(gate_a(rows).passed)
        rows = a_rows()
        rows[0]["b1_boot_id"] = "boot-2"
        rows[0]["b2_boot_id"] = "boot-2"
        rows[0]["b3_boot_id"] = "boot-2"
        self.assertFalse(gate_a(rows).passed)

    def test_gate_a_rejects_snapshot_order_and_naive_timestamp(self):
        rows = a_rows()
        rows[0]["b2_timestamp"] = "2026-12-07T00:00:04Z"
        self.assertFalse(gate_a(rows).passed)
        rows = a_rows()
        rows[0]["b1_timestamp"] = "2026-12-07T00:00:01Z"
        self.assertFalse(gate_a(rows).passed)
        rows = a_rows()
        rows[0]["b1_timestamp"] = "2026-12-06T23:59:59"
        self.assertFalse(gate_a(rows).passed)

    def test_gate_a_rejects_fake_derived_swap(self):
        rows = a_rows()
        rows[0]["b2_swap_delta_mb"] = 0.0
        self.assertFalse(gate_a(rows).passed)
        rows = a_rows()
        rows[0]["b3_swap_abs_delta_mb"] = 0.0
        self.assertFalse(gate_a(rows).passed)

    def test_gate_a_rejects_negative_raw_swap(self):
        for field in ("b1_swap_used_mb", "b2_swap_used_mb", "b3_swap_used_mb"):
            rows = a_rows()
            rows[0][field] = -1
            self.assertFalse(gate_a(rows).passed)
        rows = a_rows()
        rows[0]["b1_swap_used_mb"] = float("nan")
        self.assertFalse(gate_a(rows).passed)
        rows = a_rows()
        rows[0]["b1_swap_used_mb"] = float("inf")
        self.assertFalse(gate_a(rows).passed)

    def test_gate_a_rejects_fake_rss_source_or_scope(self):
        rows = a_rows()
        rows[0]["rss_peak_source"] = "ps"
        self.assertFalse(gate_a(rows).passed)
        rows = a_rows()
        rows[0]["rss_scope"] = "server_operational"
        self.assertFalse(gate_a(rows).passed)
        rows = a_rows()
        rows[0]["rss_peak_bytes"] = None
        self.assertFalse(gate_a(rows).passed)

    def test_gate_a_rejects_contradictory_success(self):
        rows = a_rows()
        rows[0]["requires_reboot"] = True
        self.assertFalse(gate_a(rows).passed)
        rows = a_rows()
        rows[0]["stop_reason"] = "something"
        self.assertFalse(gate_a(rows).passed)

    def test_gate_a_rejects_wrong_model_revision_and_hash(self):
        rows = a_rows()
        rows[0]["model_revision"] = "other"
        self.assertFalse(gate_a(rows).passed)
        rows = a_rows()
        rows[0]["model_file_sha256"] = "0" * 64
        self.assertFalse(gate_a(rows).passed)

    def test_gate_a_fails_on_b3_or_missing_run(self):
        rows = a_rows()
        rows[-1]["b3_status"] = "not_restored"
        rows[-1]["b3_restored"] = False
        self.assertFalse(gate_a(rows).passed)
        self.assertFalse(gate_a(rows[:-1]).passed)

    def test_gate_a_fails_on_server_metric_for_cli(self):
        rows = a_rows()
        rows[0]["server_ttft_ms"] = 10
        self.assertFalse(gate_a(rows).passed)

    def test_gate_a_fails_on_limit(self):
        rows = a_rows()
        rows[0]["limit_exceeded"] = True
        self.assertFalse(gate_a(rows).passed)

    def test_gate_a8192_requires_a4096_and_same_boot(self):
        a4096 = valid_row("a_ctx_4096")
        a8192 = valid_row("a_ctx_8192")
        self.assertTrue(gate_a8192(a_rows(), a8192).passed)
        bad_a_rows = a_rows()
        bad_a_rows[-1]["limit_exceeded"] = True
        self.assertFalse(gate_a8192(bad_a_rows, a8192).passed)
        wrong_boot = dict(a8192, b1_boot_id="boot-2", b2_boot_id="boot-2", b3_boot_id="boot-2")
        self.assertFalse(gate_a8192(a_rows(), wrong_boot).passed)
        wrong_model = dict(a8192, model_id="qwen2.5-7b-q4_k_m")
        self.assertFalse(gate_a8192(a_rows(), wrong_model).passed)

    def test_gate_b_requires_real_raw_rows(self):
        a_gate = gate_a(a_rows())
        a8192 = valid_row("a_ctx_8192")
        self.assertTrue(gate_b(a_rows(), a8192, b_rows()).passed)
        with self.assertRaises(TypeError):
            gate_b([], a8192, b_rows(), gate_a_result=a_gate)
        with self.assertRaises(TypeError):
            gate_b([], a8192, b_rows(), gate_a8192_result=a_gate)
        # A forged report cannot be substituted for raw A rows.
        forged = dataclasses.replace(a_gate, passed=True)
        self.assertFalse(gate_b([forged], a8192, b_rows()).passed)

    def test_gate_b_rejects_cross_boot_and_wrong_model(self):
        a8192 = valid_row("a_ctx_8192")
        wrong_boot = b_rows()
        for row in wrong_boot:
            row["b1_boot_id"] = row["b2_boot_id"] = row["b3_boot_id"] = "boot-2"
        self.assertFalse(gate_b(a_rows(), a8192, wrong_boot).passed)
        wrong_model = b_rows()
        wrong_model[0]["model_id"] = "qwen2.5-1.5b-q4_k_m"
        self.assertFalse(gate_b(a_rows(), a8192, wrong_model).passed)

    def test_gate_b_rejects_duplicate_b2_b3(self):
        a8192 = valid_row("a_ctx_8192")
        rows = b_rows()
        rows[1]["b2_id"] = rows[0]["b2_id"]
        self.assertFalse(gate_b(a_rows(), a8192, rows).passed)
        rows = b_rows()
        rows[1]["b3_id"] = rows[0]["b3_id"]
        self.assertFalse(gate_b(a_rows(), a8192, rows).passed)

    def test_gate_b8192_requires_b4096_and_same_boot(self):
        a8192 = valid_row("a_ctx_8192")
        b4096 = valid_row("b_ctx_4096", role="B", rss=7 * 1024**3)
        b2048 = valid_row("b_ctx_2048", role="B")
        b8192 = valid_row("b_ctx_8192", role="B", rss=5 * 1024**3)
        self.assertTrue(gate_b8192(a_rows(), a8192, [b2048, b4096], b8192).passed)
        bad_b4096 = dict(b4096, rss_peak_bytes=8 * 1024**3)
        self.assertFalse(
            gate_b8192(a_rows(), a8192, [b2048, bad_b4096], b8192).passed
        )
        wrong_boot = dict(b8192, b1_boot_id="boot-2", b2_boot_id="boot-2", b3_boot_id="boot-2")
        self.assertFalse(
            gate_b8192(a_rows(), a8192, [b2048, b4096], wrong_boot).passed
        )
        self.assertFalse(gate_b8192(a_rows(), a8192, [b2048, b4096], dict(b8192, b2_id=b4096["b2_id"])).passed)

    def test_gate_fingerprint_changes_with_snapshot(self):
        first = gate_a(a_rows())
        rows = a_rows()
        rows[0]["b2_id"] = "changed_b2"
        second = gate_a(rows)
        self.assertNotEqual(first.dataset_fingerprint, second.dataset_fingerprint)

    def test_gate_a8192_prerequisite_fingerprint_is_specific(self):
        a8192 = valid_row("a_ctx_8192")
        gate = gate_a8192(a_rows(), a8192)
        self.assertEqual(gate.prerequisite_run_id, "a_ctx_4096")
        self.assertTrue(gate.prerequisite_fingerprint)
        self.assertNotEqual(
            gate.prerequisite_fingerprint,
            gate.dataset_fingerprint,
        )

    def test_every_run_id_has_full_semantic_identity(self):
        from day26_core import ALLOWED_RUN_IDS, validate_result_row

        for run_id in ALLOWED_RUN_IDS:
            role = "B" if run_id.startswith("b_") else "A"
            row = valid_row(run_id, role=role)
            with self.subTest(run_id=run_id):
                self.assertEqual(validate_result_row(row), [])
                for field, value in (
                    ("prompt_id", "wrong"),
                    ("context_size", 1),
                    ("run_kind", "wrong"),
                    ("model_quantization", "Q8_0"),
                    ("prompt_sha256", "0" * 64),
                    ("runtime_name", "wrong"),
                    ("runtime_version", "wrong"),
                    ("runtime_build", "wrong"),
                    ("runtime_commit", "wrong"),
                ):
                    mutated = dict(row)
                    mutated[field] = value
                    self.assertNotEqual(
                        validate_result_row(mutated),
                        [],
                        f"{run_id} accepted mutated {field}",
                    )

    def test_gate_rejects_validator_invalid_rows(self):
        rows = a_rows()
        rows[-1]["context_size"] = 512
        self.assertFalse(gate_a(rows).passed)
        rows = a_rows()
        rows[-1]["prompt_id"] = "manual"
        self.assertFalse(gate_a(rows).passed)
        rows = a_rows()
        rows[-1]["model_files"] = [{"name": "fake", "size_bytes": 1, "sha256": "b" * 64}]
        self.assertFalse(gate_a(rows).passed)
        rows = a_rows()
        rows[-1]["model_id"] = "qwen2.5-7b-q4_k_m"
        self.assertFalse(gate_a(rows).passed)
        rows = a_rows()
        rows[-1]["model_revision"] = "0" * 40
        self.assertFalse(gate_a(rows).passed)
        rows = a_rows()
        rows[-1]["model_file_sha256"] = "0" * 64
        self.assertFalse(gate_a(rows).passed)
        rows = a_rows()
        rows[-1]["run_id"] = "extra_run"
        self.assertFalse(gate_a(rows).passed)
        rows = a_rows()
        rows[0]["b3_id"] = rows[1]["b2_id"]
        self.assertFalse(gate_a(rows).passed)

        a8192 = dict(valid_row("a_ctx_8192"), context_size=512)
        self.assertFalse(gate_a8192(a_rows(), a8192).passed)

        b = b_rows()
        b[0]["context_size"] = 4096
        self.assertFalse(gate_b(a_rows(), valid_row("a_ctx_8192"), b).passed)
        b = b_rows()
        b[0]["model_files"] = [{"name": "fake", "size_bytes": 1, "sha256": "b" * 64}]
        self.assertFalse(gate_b(a_rows(), valid_row("a_ctx_8192"), b).passed)
        a = a_rows()
        b = b_rows()
        b[0]["b2_id"] = a[-1]["b3_id"]
        self.assertFalse(gate_b(a, valid_row("a_ctx_8192"), b).passed)

        b8192 = dict(valid_row("b_ctx_8192", role="B"), context_size=512)
        self.assertFalse(
            gate_b8192(
                a_rows(),
                valid_row("a_ctx_8192"),
                b_rows(),
                b8192,
            ).passed
        )

    def test_gate_result_is_advisory_only(self):
        gate = gate_a(a_rows())
        with self.assertRaises(TypeError):
            gate_b([], None, b_rows(), gate_a_result=gate)
        fake = object.__new__(GateResult)
        for name, value in gate.__dict__.items():
            object.__setattr__(fake, name, value)
        self.assertEqual(fake.passed, True)
        # Forged report has no effect on a gate call that takes raw rows.
        self.assertFalse(gate_b([fake], None, b_rows()).passed)

    def test_temporal_metric_applicability(self):
        row = valid_row("x")
        self.assertEqual(temporal_metric_errors(row), [])
        server = valid_row("s", experiment_type="server")
        server["cli_prompt_eval_ms"] = None
        server["server_ttft_ms"] = 1000
        self.assertEqual(temporal_metric_errors(server), [])
        bench = valid_row("b", experiment_type="bench")
        bench["cli_prompt_eval_ms"] = None
        bench["server_ttft_ms"] = None
        self.assertEqual(temporal_metric_errors(bench), [])
        bad_cli = valid_row("bad")
        bad_cli["cli_prompt_eval_ms"] = None
        self.assertIn("cli_prompt_eval_ms", temporal_metric_errors(bad_cli))

    def test_model_metadata_hashes_are_fixed(self):
        config = json.loads(
            (Path(__file__).resolve().parent.parent / "config" / "models.json").read_text()
        )
        self.assertEqual(
            config["models"][0]["files"][0]["sha256"],
            "6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e",
        )
        b_files = config["models"][1]["files"]
        self.assertEqual(len(b_files), 2)
        self.assertEqual(sum(item["size_bytes"] for item in b_files), 4683073632)


if __name__ == "__main__":
    unittest.main()
