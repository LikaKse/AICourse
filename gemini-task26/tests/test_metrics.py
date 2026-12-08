import json
import tempfile
import unittest
from pathlib import Path

from day26_core import (
    RESULT_FIELDS,
    append_jsonl,
    check_context,
    comparison_valid,
    compute_metrics,
    empty_result,
    make_context_overflow_result,
    output_token_comparable,
    swap_metrics,
    validate_result_row,
)
from tests.test_safety_limits import valid_row as safety_valid_row


def not_run_row(run_id: str) -> dict:
    row = empty_result()
    row.update(
        {
            "run_id": run_id,
            "experiment_type": "cli",
            "status": "NOT RUN",
            "experiment_status": "not_run",
            "stop_reason": "context_overflow_prevented",
            "requires_reboot": False,
            "context_overflow_risk": True,
            "comparison_valid": False,
            "comparison_reason": "not_run",
            "notes": "context_overflow_prevented",
        }
    )
    return row


class MetricsTest(unittest.TestCase):
    def test_rates(self):
        metrics = compute_metrics(
            load_time_s=1.2,
            cli_prompt_eval_ms=1000,
            server_ttft_ms=None,
            prompt_eval_time_s=2.0,
            prompt_tokens_actual=200,
            generation_time_s=4.0,
            generation_tokens_actual=80,
            total_time_s=7.2,
        )
        self.assertEqual(metrics["prompt_tokens_per_sec"], 100.0)
        self.assertEqual(metrics["generation_tokens_per_sec"], 20.0)
        self.assertIsNone(metrics["server_ttft_ms"])

    def test_metrics_missing_values_are_null(self):
        metrics = compute_metrics(
            load_time_s=None,
            cli_prompt_eval_ms=None,
            server_ttft_ms=None,
            prompt_eval_time_s=None,
            prompt_tokens_actual=None,
            generation_time_s=None,
            generation_tokens_actual=None,
            total_time_s=None,
        )
        self.assertTrue(all(value is None for value in metrics.values()))

    def test_context_fits(self):
        check = check_context(
            prompt_tokens_actual=300,
            output_tokens_target=128,
            reserve_tokens=64,
            context_size=512,
        )
        self.assertTrue(check["fits"])
        self.assertFalse(check["context_overflow_risk"])

    def test_context_overflow_is_not_run(self):
        result = make_context_overflow_result(
            experiment_type="cli",
            prompt_tokens_actual=500,
            output_tokens_target=128,
            reserve_tokens=64,
            context_size=512,
        )
        self.assertEqual(result["status"], "NOT RUN")
        self.assertEqual(result["experiment_status"], "not_run")
        self.assertEqual(result["stop_reason"], "context_overflow_prevented")
        self.assertTrue(result["context_overflow_risk"])
        self.assertFalse(result["requires_reboot"])
        self.assertIsNone(result["b2_id"])
        self.assertIsNone(result["b3_id"])

    def test_swap_delta_formulas(self):
        result = swap_metrics(
            b1_swap_used_mb=100.0,
            b2_swap_used_mb=150.0,
            b3_swap_used_mb=180.0,
        )
        self.assertEqual(result["b2_swap_delta_mb"], 50.0)
        self.assertEqual(result["b3_swap_delta_mb"], 30.0)
        self.assertEqual(result["b3_swap_abs_delta_mb"], 30.0)

    def test_output_tokens_tolerance(self):
        self.assertTrue(output_token_comparable(100, 105))
        self.assertFalse(output_token_comparable(100, 106))

    def test_comparison_valid(self):
        base = {
            "model_id": "m",
            "model_revision": "r",
            "model_file_sha256": "h",
            "model_quantization": "Q4_K_M",
            "runtime_name": "llama.cpp",
            "runtime_version": "b13044",
            "runtime_build": "x64",
            "runtime_commit": "c",
            "threads": 4,
            "batch_size": 512,
            "seed": 42,
            "temperature": 0.0,
            "top_p": 1.0,
            "experiment_type": "cli",
            "prompt_id": "context_sweep",
            "output_tokens_actual": 100,
            "thermal_throttled": False,
            "memory_pressure": "normal",
        }
        current = dict(base, output_tokens_actual=104)
        valid, reason = comparison_valid(
            base,
            current,
            b2_previous_swap_used_mb=700,
            b2_current_swap_used_mb=710,
        )
        self.assertTrue(valid)
        self.assertIsNone(reason)

    def _comparison_base(self):
        return {
            "model_id": "m",
            "model_revision": "r",
            "model_file_sha256": "h",
            "model_quantization": "Q4_K_M",
            "runtime_name": "llama.cpp",
            "runtime_version": "b13044",
            "runtime_build": "x64",
            "runtime_commit": "c",
            "threads": 4,
            "batch_size": 512,
            "seed": 42,
            "temperature": 0.0,
            "top_p": 1.0,
            "experiment_type": "cli",
            "prompt_id": "context_sweep",
            "output_tokens_actual": 100,
            "memory_pressure": "normal",
            "thermal_throttled": False,
        }

    def test_comparison_rejects_different_model_and_thermal(self):
        base = self._comparison_base()
        other = dict(base, model_id="b")
        valid, reason = comparison_valid(
            base,
            other,
            b2_previous_swap_used_mb=700,
            b2_current_swap_used_mb=700,
        )
        self.assertFalse(valid)
        self.assertIn("different_model", reason)
        hot = dict(base, thermal_throttled=True)
        valid, reason = comparison_valid(
            base,
            hot,
            b2_previous_swap_used_mb=700,
            b2_current_swap_used_mb=700,
        )
        self.assertFalse(valid)
        self.assertIn("thermal_throttling", reason)

    def test_comparison_missing_required_field(self):
        base = self._comparison_base()
        missing = dict(base)
        missing["model_id"] = None
        valid, reason = comparison_valid(
            base,
            missing,
            b2_previous_swap_used_mb=700,
            b2_current_swap_used_mb=700,
        )
        self.assertFalse(valid)
        self.assertEqual(reason, "missing_required_field")

    def test_schema_has_required_fields(self):
        for field in (
            "run_id",
            "status",
            "experiment_status",
            "context_overflow_risk",
            "reserve_tokens",
            "operational_rss_limit_exceeded",
            "limit_exceeded",
            "prompt_id",
            "prompt_sha256",
            "model_revision",
            "runtime_commit",
            "b1_boot_id",
            "b2_boot_id",
            "b3_boot_id",
            "b2_run_id",
            "b3_run_id",
            "server_ttft_ms",
            "cli_prompt_eval_ms",
            "comparison_valid",
        ):
            self.assertIn(field, RESULT_FIELDS)

    def test_append_only_jsonl(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "runs.jsonl"
            base = not_run_row("a_ctx_512")
            append_jsonl(path, base)
            append_jsonl(path, dict(base, run_id="a_ctx_1024"))
            self.assertEqual(len(path.read_text().splitlines()), 2)
            self.assertEqual(
                [json.loads(line)["run_id"] for line in path.read_text().splitlines()],
                ["a_ctx_512", "a_ctx_1024"],
            )

    def test_append_rejects_duplicate_run_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "runs.jsonl"
            base = not_run_row("a_ctx_512")
            append_jsonl(path, base)
            with self.assertRaises(ValueError):
                append_jsonl(path, base)
            self.assertEqual(len(path.read_text().splitlines()), 1)

    def test_append_rejects_contradictory_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "runs.jsonl"
            row = safety_valid_row("a_ctx_512")
            row["stop_reason"] = "boom"
            row["requires_reboot"] = True
            with self.assertRaises(ValueError):
                append_jsonl(path, row)
            self.assertFalse(path.exists())

    def test_append_rejects_partial_existing_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "runs.jsonl"
            path.write_text('{"run_id": "old"}', encoding="utf-8")
            with self.assertRaises(ValueError):
                append_jsonl(path, not_run_row("a_ctx_1024"))

    def test_append_rejects_safety_invalid_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "runs.jsonl"
            for mutate in (
                lambda row: row.update(b3_status="unavailable", b3_restored=False),
                lambda row: row.update(server_ttft_ms=123.0),
                lambda row: row.update(b1_swap_used_mb=-100.0),
                lambda row: row.update(comparison_valid=True),
            ):
                row = safety_valid_row("a_ctx_4096")
                mutate(row)
                with self.subTest(row=row):
                    with self.assertRaises(ValueError):
                        append_jsonl(path, row)

    def test_aborted_with_unavailable_b3_is_valid(self):
        row = safety_valid_row("a_ctx_4096")
        row.update(
            {
                "status": "aborted",
                "experiment_status": "failed_aborted",
                "stop_reason": "cleanup_unconfirmed",
                "requires_reboot": True,
                "b3_id": None,
                "b3_run_id": None,
                "b3_status": "unavailable",
                "b3_restored": False,
                "b3_timestamp": None,
            }
        )
        self.assertEqual(validate_result_row(row), [])

    def test_append_rejects_same_or_reused_snapshot_ids(self):
        from day26_core import validate_result_row

        row = safety_valid_row("a_ctx_4096")
        row["b3_id"] = row["b2_id"]
        self.assertIn("b2_equals_b3", validate_result_row(row))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "runs.jsonl"
            first = safety_valid_row("a_ctx_4096")
            append_jsonl(path, first)
            second = safety_valid_row("a_ctx_512")
            second["b2_id"] = first["b2_id"]
            with self.assertRaises(ValueError):
                append_jsonl(path, second)
            third = safety_valid_row("a_ctx_1024")
            third["b3_id"] = first["b2_id"]
            with self.assertRaises(ValueError):
                append_jsonl(path, third)

    def test_schema_fields_match_result_fields(self):
        schema = json.loads(
            (Path(__file__).resolve().parent.parent / "config" / "measurement_schema.json").read_text()
        )
        self.assertEqual(list(schema["properties"]), list(RESULT_FIELDS))
        self.assertEqual(schema["required"], list(RESULT_FIELDS))
        self.assertFalse(schema["additionalProperties"])
        self.assertIn("$schema", schema)

    def test_context_rejects_invalid_types_and_values(self):
        for kwargs in (
            dict(prompt_tokens_actual=0, output_tokens_target=1, reserve_tokens=0, context_size=10),
            dict(prompt_tokens_actual=True, output_tokens_target=1, reserve_tokens=0, context_size=10),
            dict(prompt_tokens_actual=1, output_tokens_target=0, reserve_tokens=0, context_size=10),
            dict(prompt_tokens_actual=1, output_tokens_target=1, reserve_tokens=-1, context_size=10),
            dict(prompt_tokens_actual=1, output_tokens_target=1, reserve_tokens=0, context_size=0),
            dict(prompt_tokens_actual=1.5, output_tokens_target=1, reserve_tokens=0, context_size=10),
        ):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(ValueError):
                    check_context(**kwargs)

    def test_context_overflow_result_for_server(self):
        result = make_context_overflow_result(
            experiment_type="server",
            prompt_tokens_actual=500,
            output_tokens_target=128,
            reserve_tokens=64,
            context_size=512,
        )
        self.assertEqual(result["experiment_type"], "server")
        self.assertEqual(result["status"], "NOT RUN")

    def test_comparison_uses_raw_b2_when_not_passed(self):
        base = self._comparison_base()
        base["b2_swap_used_mb"] = 700.0
        current = dict(base, output_tokens_actual=104, b2_swap_used_mb=710.0)
        valid, reason = comparison_valid(base, current)
        self.assertTrue(valid, reason)

    def test_comparison_rejects_wrong_types(self):
        base = self._comparison_base()
        bad = dict(base, threads=True)
        valid, reason = comparison_valid(
            base, bad, b2_previous_swap_used_mb=700, b2_current_swap_used_mb=700
        )
        self.assertFalse(valid)
        self.assertEqual(reason, "missing_required_field")


if __name__ == "__main__":
    unittest.main()
