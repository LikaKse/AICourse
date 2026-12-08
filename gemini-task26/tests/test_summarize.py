import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from summarize_results import coerce_row, read_rows, _summarize  # noqa: E402
from day26_core import empty_result  # noqa: E402
from tests.test_safety_limits import valid_row as safety_valid_row  # noqa: E402
from tests.test_safety_limits import a_rows, b_rows, registry_for  # noqa: E402


def summarize(rows, **kwargs):
    kwargs.setdefault("registry_rows", registry_for(rows))
    return _summarize(rows, **kwargs)


def not_run(run_id: str) -> dict:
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


class SummarizeTest(unittest.TestCase):
    def test_valid_rows_counted(self):
        summary = summarize([not_run("a_ctx_512"), not_run("a_ctx_1024")])
        self.assertEqual(summary["runs_total"], 2)
        self.assertEqual(summary["valid_runs"], 2)
        self.assertEqual(summary["invalid_runs"], 0)
        self.assertEqual(summary["not_run"], 2)

    def test_invalid_rows_not_in_success_stats(self):
        bad_success = safety_valid_row("a_ctx_4096")
        bad_success["stop_reason"] = "boom"
        bad_success["requires_reboot"] = True
        summary = summarize([not_run("a_ctx_1024"), bad_success])
        self.assertEqual(summary["valid_runs"], 1)
        self.assertEqual(summary["invalid_runs"], 1)
        self.assertEqual(summary["success"], 0)
        self.assertIn("success_with_stop_reason", summary["invalid_details"][0]["errors"])

    def test_safety_invalid_success_not_counted(self):
        cases = [
            lambda row: row.update(b3_status="unavailable", b3_restored=False),
            lambda row: row.update(b3_restored=False),
            lambda row: row.update(b1_swap_used_mb=-1.0),
            lambda row: row.update(server_ttft_ms=10.0),
            lambda row: row.update(comparison_valid=True),
            lambda row: row.update(model_id="other"),
            lambda row: row.update(model_revision="other"),
        ]
        for mutate in cases:
            row = safety_valid_row("a_ctx_4096")
            mutate(row)
            with self.subTest(row=row):
                summary = summarize([row])
                self.assertEqual(summary["success"], 0)
                self.assertEqual(summary["invalid_runs"], 1)

    def test_duplicate_run_id_is_invalid_and_not_double_counted(self):
        summary = summarize([not_run("a_ctx_512"), not_run("a_ctx_512")])
        self.assertEqual(summary["runs_total"], 2)
        self.assertEqual(summary["valid_runs"], 1)
        self.assertEqual(summary["invalid_runs"], 1)
        self.assertEqual(summary["duplicate_run_ids"], ["a_ctx_512"])

    def test_dataset_gate_failure_excludes_rows(self):
        rows = a_rows()
        self.assertEqual(summarize(rows)["valid_runs"], len(rows))
        rows[1]["b2_id"] = rows[0]["b2_id"]
        summary = summarize(rows)
        self.assertEqual(summary["valid_runs"], 0)
        self.assertEqual(summary["success"], 0)
        self.assertEqual(summary["invalid_runs"], len(rows))

    def test_b_requires_a_and_a8192_prerequisites(self):
        b_only = summarize(b_rows())
        self.assertEqual(b_only["success"], 0)
        self.assertEqual(b_only["invalid_runs"], len(b_rows()))

        a_plus_b = summarize(a_rows() + b_rows())
        self.assertEqual(a_plus_b["success"], len(a_rows()))

        broken_a = a_rows()
        broken_a[0]["stop_reason"] = "boom"
        broken_a[0]["requires_reboot"] = True
        a_failed_b = summarize(broken_a + b_rows())
        self.assertEqual(a_failed_b["success"], 0)
        self.assertEqual(a_failed_b["invalid_runs"], 10)

        complete = summarize(
            a_rows() + [safety_valid_row("a_ctx_8192")] + b_rows()
        )
        self.assertEqual(complete["invalid_runs"], 0)
        self.assertEqual(complete["success"], 11)

    def test_extra_run_id_is_not_success(self):
        extra = safety_valid_row("a_ctx_4096")
        extra["run_id"] = "extra_run"
        summary = summarize([extra])
        self.assertEqual(summary["success"], 0)
        self.assertEqual(summary["invalid_runs"], 1)

    def test_a8192_without_a_dataset_is_invalid(self):
        summary = summarize([safety_valid_row("a_ctx_8192")])
        self.assertEqual(summary["success"], 0)
        self.assertEqual(summary["invalid_runs"], 1)

    def test_read_jsonl(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "runs.jsonl"
            path.write_text(
                json.dumps(not_run("a")) + "\n" + json.dumps(not_run("b")) + "\n",
                encoding="utf-8",
            )
            rows = read_rows(path)
            self.assertEqual([row["run_id"] for row in rows], ["a", "b"])

    def test_csv_coercion_keeps_empty_as_none(self):
        row = coerce_row(
            {
                "run_id": "a",
                "experiment_type": "cli",
                "status": "NOT RUN",
                "experiment_status": "not_run",
                "requires_reboot": "false",
                "context_overflow_risk": "true",
                "context_size": "512",
                "rss_peak_bytes": "",
            }
        )
        self.assertIs(row["requires_reboot"], False)
        self.assertIs(row["context_overflow_risk"], True)
        self.assertEqual(row["context_size"], 512)
        self.assertIsNone(row["rss_peak_bytes"])


if __name__ == "__main__":
    unittest.main()
