import json
import tempfile
import unittest
from pathlib import Path

from day26_core import (
    RESULT_FIELDS,
    build_json_schema,
    validate_result_row,
)
from tests.test_safety_limits import valid_row


class SchemaStrictTest(unittest.TestCase):
    def test_generated_schema_matches_config(self):
        path = Path(__file__).resolve().parent.parent / "config" / "measurement_schema.json"
        stored = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(stored, build_json_schema())
        self.assertEqual(stored["required"], list(RESULT_FIELDS))
        self.assertFalse(stored["additionalProperties"])
        self.assertEqual(list(stored["properties"]), list(RESULT_FIELDS))
        self.assertIn("allOf", stored)

    def test_valid_success_row(self):
        self.assertEqual(validate_result_row(valid_row("a_ctx_4096")), [])

    def test_success_invariants(self):
        cases = [
            lambda row: row.update(b3_status="unavailable", b3_restored=False),
            lambda row: row.update(b3_restored=False),
            lambda row: row.update(server_ttft_ms=10.0),
            lambda row: row.update(b1_swap_used_mb=-1.0),
            lambda row: row.update(b2_swap_used_mb=float("nan")),
            lambda row: row.update(b3_swap_used_mb=float("inf")),
            lambda row: row.update(comparison_valid=True),
            lambda row: row.update(comparison_valid=False, comparison_reason=None),
            lambda row: row.update(model_id="other"),
            lambda row: row.update(model_revision="other"),
            lambda row: row.update(model_file_sha256="0" * 64),
            lambda row: row.update(model_files=[]),
            lambda row: row.update(model_files=[{"name": "x", "size_bytes": 1, "sha256": "bad"}]),
            lambda row: row.update(rss_peak_source="ps"),
            lambda row: row.update(rss_scope="server_operational"),
            lambda row: row.update(rss_peak_bytes=None),
            lambda row: row.update(llm_processes_remaining=1),
            lambda row: row.update(thermal_throttled=True),
            lambda row: row.update(context_overflow_risk=True),
            lambda row: row.update(stop_reason="boom"),
            lambda row: row.update(requires_reboot=True),
        ]
        for mutate in cases:
            row = valid_row("a_ctx_4096")
            mutate(row)
            with self.subTest(row=row):
                self.assertNotEqual(validate_result_row(row), [])

    def _schema_const_errors(self, row):
        schema = build_json_schema()
        errors = []

        def matches(condition):
            if "allOf" in condition:
                return all(matches(item) for item in condition["allOf"])
            if "properties" in condition:
                for name, rule in condition["properties"].items():
                    if name not in row:
                        return False
                    if "const" in rule and row[name] != rule["const"]:
                        return False
                    if "enum" in rule and row[name] not in rule["enum"]:
                        return False
                return True
            return True

        for rule in schema["allOf"]:
            if matches(rule.get("if", {})):
                for name, spec in rule.get("then", {}).get("properties", {}).items():
                    if "const" in spec and row.get(name) != spec["const"]:
                        errors.append(f"schema_const:{name}")
                    if "enum" in spec and row.get(name) not in spec["enum"]:
                        errors.append(f"schema_enum:{name}")
        return errors

    def test_schema_and_python_validator_agree_on_cross_field(self):
        fixtures = []
        valid = valid_row("a_ctx_4096")
        fixtures.append((valid, []))
        bad_context = valid_row("a_ctx_8192")
        bad_context["context_size"] = 512
        fixtures.append((bad_context, ["run_context_size_mismatch"]))
        bad_prompt = valid_row("a_ctx_4096")
        bad_prompt["prompt_id"] = "manual"
        fixtures.append((bad_prompt, ["run_identity_mismatch:prompt_id"]))
        bad_files = valid_row("a_ctx_4096")
        bad_files["model_files"] = [{"name": "fake", "size_bytes": 1, "sha256": "a" * 64}]
        fixtures.append((bad_files, ["model_files_mismatch"]))
        bad_model = valid_row("a_ctx_4096")
        bad_model["model_id"] = "qwen2.5-7b-q4_k_m"
        fixtures.append((bad_model, ["run_model_role_mismatch"]))
        for row, expected in fixtures:
            python_errors = validate_result_row(row)
            schema_errors = self._schema_const_errors(row)
            if expected:
                self.assertTrue(python_errors)
                self.assertTrue(schema_errors)
            else:
                self.assertEqual(python_errors, [])
                self.assertEqual(schema_errors, [])

    def test_run_set_and_model_role_enforcement(self):
        row = valid_row("a_ctx_8192")
        row["context_size"] = 512
        self.assertNotEqual(validate_result_row(row), [])
        row = valid_row("a_ctx_4096")
        row["run_id"] = "extra_run"
        self.assertIn("unexpected_run_id:extra_run", validate_result_row(row))
        row = valid_row("b_ctx_4096", role="B")
        row["model_id"] = "qwen2.5-1.5b-q4_k_m"
        self.assertNotEqual(validate_result_row(row), [])
        row = valid_row("a_ctx_4096")
        row["model_id"] = "qwen2.5-7b-q4_k_m"
        self.assertNotEqual(validate_result_row(row), [])
        row = valid_row("a_ctx_4096")
        row["prompt_id"] = "manual"
        self.assertIn("run_identity_mismatch:prompt_id", validate_result_row(row))
        row = valid_row("b_ctx_2048", role="B")
        row["context_size"] = 8192
        self.assertNotEqual(validate_result_row(row), [])

    def test_derived_swap_must_match(self):
        row = valid_row("a_ctx_4096")
        row["b2_swap_delta_mb"] = 0.0
        self.assertIn("b2_swap_delta_mismatch", validate_result_row(row))

    def test_missing_and_extra_fields(self):
        row = valid_row("a_ctx_4096")
        del row["notes"]
        self.assertTrue(any(item.startswith("missing_field") for item in validate_result_row(row)))
        row = valid_row("a_ctx_4096")
        row["extra"] = 1
        self.assertIn("unexpected_field:extra", validate_result_row(row))

    def test_required_null_rejected(self):
        row = valid_row("a_ctx_4096")
        row["run_id"] = None
        self.assertIn("null_field:run_id", validate_result_row(row))
        row = valid_row("a_ctx_4096")
        row["comparison_valid"] = None
        self.assertIn("null_field:comparison_valid", validate_result_row(row))

    def test_timestamp_timezone_and_format(self):
        row = valid_row("a_ctx_4096")
        row["b1_timestamp"] = "2026-12-06T23:59:59"
        self.assertNotEqual(validate_result_row(row), [])
        row = valid_row("a_ctx_4096")
        row["b1_timestamp"] = "2026-12-07T02:59:59+03:00"
        row["b2_timestamp"] = "2026-12-07T00:00:00Z"
        self.assertEqual(validate_result_row(row), [])

    def test_model_files_structure(self):
        from day26_core import EXPECTED_MODEL_FILE_SPECS

        row = valid_row("a_ctx_4096")
        row["model_files"] = [dict(item) for item in EXPECTED_MODEL_FILE_SPECS["A"]]
        self.assertEqual(validate_result_row(row), [])
        row = valid_row("a_ctx_4096")
        row["model_files"] = [{"name": "m.gguf", "size_bytes": 1, "sha256": "a" * 64}]
        self.assertNotEqual(validate_result_row(row), [])
        row = valid_row("a_ctx_4096")
        row["model_files"] = [
            {"name": "m.gguf", "size_bytes": 1, "sha256": "a" * 64, "extra": 1}
        ]
        self.assertNotEqual(validate_result_row(row), [])


if __name__ == "__main__":
    unittest.main()
