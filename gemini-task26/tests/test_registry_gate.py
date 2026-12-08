import hashlib
import json
import tempfile
import unittest
from pathlib import Path

import day26_core as core
from day26_core import row_fingerprint
from scripts.summarize_results import _summarize, summarize as public_summarize
from scripts.run_experiment import write_result  # noqa: E402
from day26_tokenizer import sha256_file  # noqa: E402
from tests.test_safety_limits import (
    a_rows,
    b_rows,
    registry_for,
    valid_row,
)


class RegistryGateTest(unittest.TestCase):
    def complete_rows(self):
        return (
            a_rows()
            + [valid_row("a_ctx_8192")]
            + [valid_row("b_ctx_2048", role="B"), valid_row("b_ctx_4096", role="B", rss=7 * 1024**3)]
            + [valid_row("b_ctx_8192", role="B")]
        )

    def test_all_gate_functions_require_registry(self):
        rows = self.complete_rows()
        a = rows[:8]
        a8192 = rows[8]
        b = rows[9:11]
        gates = [
            (core._gate_a, (a,)),
            (core._gate_a8192, (a, a8192)),
            (core._gate_b, (a, a8192, b)),
            (core._gate_b8192, (a, a8192, b, rows[11])),
        ]
        for func, args in gates:
            with self.subTest(func=func.__name__):
                self.assertFalse(func(*args).passed)
                self.assertTrue(
                    func(*args, registry_rows=registry_for(rows)).passed
                )

    def test_summary_requires_registry(self):
        rows = self.complete_rows()
        self.assertEqual(_summarize(rows)["success"], 0)
        self.assertEqual(
            _summarize(rows, registry_rows=registry_for(rows))["success"], 12
        )

    def test_public_gate_and_summary_reject_registry_argument(self):
        rows = self.complete_rows()
        with self.assertRaises(TypeError):
            core.gate_a(rows[:8], registry_rows=registry_for(rows))
        with self.assertRaises(TypeError):
            public_summarize(rows, registry_rows=registry_for(rows))
        with self.assertRaises(TypeError):
            core.context_prerequisite_error(
                rows,
                role="A",
                run_id="a_ctx_8192",
                context_size=8192,
                model_id="qwen2.5-1.5b-q4_k_m",
                boot_id="boot-1",
                registry_rows=registry_for(rows),
            )
        self.assertFalse(core.gate_a(rows[:8]).passed)
        self.assertEqual(public_summarize(rows)["success"], 0)

    def test_reserve_without_seal_is_rejected(self):
        rows = self.complete_rows()
        reserve_only = [
            item
            for item in registry_for(rows)
            if item["record_type"] == "reserve"
        ]
        self.assertFalse(
            core._gate_a(rows[:8], registry_rows=reserve_only).passed
        )
        self.assertEqual(
            _summarize(rows, registry_rows=reserve_only)["success"], 0
        )

    def test_wrong_result_sha_is_rejected(self):
        rows = self.complete_rows()
        registry = registry_for(rows)
        for item in registry:
            if item["record_type"] == "seal" and item["run_id"] == "a_ctx_512":
                item["result_sha256"] = "0" * 64
        self.assertFalse(
            core._gate_a(rows[:8], registry_rows=registry).passed
        )
        self.assertEqual(
            _summarize(rows, registry_rows=registry)["success"], 0
        )

    def test_fake_seal_is_rejected(self):
        rows = self.complete_rows()
        registry = [
            item for item in registry_for(rows)
            if not (
                item["record_type"] == "seal"
                and item["run_id"] == "a_ctx_512"
            )
        ]
        registry.append(
            {
                "record_type": "seal",
                "run_id": "a_ctx_512",
                "result_sha256": "f" * 64,
                "status": "completed",
                "experiment_status": "success",
            }
        )
        self.assertFalse(
            core._gate_a(rows[:8], registry_rows=registry).passed
        )
        self.assertEqual(
            _summarize(rows, registry_rows=registry)["success"], 0
        )

    def test_gate_requires_complete_publication(self):
        rows = a_rows()
        sealed_only = [
            row for row in registry_for(rows)
            if row["record_type"] != "publish"
        ]
        self.assertFalse(
            core._gate_a(
                rows,
                registry_rows=sealed_only,
                verify_publication=True,
            ).passed
        )
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out"
            for row in rows:
                write_result(out_dir=out, run_id=row["run_id"], result=row)
            registry = []
            for row in rows:
                base = registry_for([row])
                reserve = next(item for item in base if item["record_type"] == "reserve")
                seal = next(item for item in base if item["record_type"] == "seal")
                line = (
                    json.dumps(
                        row,
                        ensure_ascii=False,
                        sort_keys=True,
                        allow_nan=False,
                    )
                    + "\n"
                )
                publish = dict(
                    reserve,
                    record_type="publish",
                    result_sha256=row_fingerprint(row),
                    result_file_sha256=sha256_file(
                        out / row["run_id"] / "result.json"
                    ),
                    jsonl_line_sha256=hashlib.sha256(
                        line.encode("utf-8")
                    ).hexdigest(),
                    out_dir=str(out.resolve()),
                    status=row["status"],
                    experiment_status=row["experiment_status"],
                )
                registry.extend([reserve, seal, publish])
            self.assertTrue(
                core._gate_a(
                    rows,
                    registry_rows=registry,
                    verify_publication=True,
                ).passed
            )
            bad_result = [dict(item) for item in registry]
            for item in bad_result:
                if item["record_type"] == "publish":
                    item["result_file_sha256"] = "0" * 64
                    break
            self.assertFalse(
                core._gate_a(
                    rows, registry_rows=bad_result, verify_publication=True
                ).passed
            )
            bad_line = [dict(item) for item in registry]
            for item in bad_line:
                if item["record_type"] == "publish":
                    item["jsonl_line_sha256"] = "0" * 64
                    break
            self.assertFalse(
                core._gate_a(
                    rows, registry_rows=bad_line, verify_publication=True
                ).passed
            )
            with (out / "runs.jsonl").open("a", encoding="utf-8") as handle:
                handle.write("not-json\n")
            self.assertFalse(
                core._gate_a(
                    rows, registry_rows=registry, verify_publication=True
                ).passed
            )
            (out / "runs.jsonl").unlink()
            self.assertFalse(
                core._gate_a(
                    rows, registry_rows=registry, verify_publication=True
                ).passed
            )

    def test_modified_row_after_seal_is_rejected(self):
        rows = self.complete_rows()
        registry = registry_for(rows)
        modified = [dict(row) for row in rows]
        modified[4]["notes"] = "changed-after-seal"
        self.assertFalse(
            core._gate_a(modified[:8], registry_rows=registry).passed
        )
        self.assertEqual(
            _summarize(modified, registry_rows=registry)["success"], 0
        )


if __name__ == "__main__":
    unittest.main()
