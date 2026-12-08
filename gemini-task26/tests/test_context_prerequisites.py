import unittest

from day26_core import (
    B_8192_PREVIOUS_RSS_LIMIT_BYTES,
    RUN_SPECS,
    context_predecessor,
    _context_prerequisite_error,
    context_run_error,
    row_fingerprint,
)
from tests.test_safety_limits import a_rows, valid_row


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
        seal = dict(
            reserve,
            record_type="seal",
            result_sha256=row_fingerprint(row),
            status=row["status"],
            experiment_status=row["experiment_status"],
        )
        publish = dict(
            reserve,
            record_type="publish",
            result_sha256=row_fingerprint(row),
            result_file_sha256="0" * 64,
            jsonl_line_sha256="0" * 64,
            out_dir="/tmp/day26-test-out",
            status=row["status"],
            experiment_status=row["experiment_status"],
        )
        registry.extend([reserve, seal, publish])
    return registry


class ContextPrerequisiteTest(unittest.TestCase):
    def test_run_id_and_context_are_bound(self):
        self.assertIsNone(context_run_error("A", "a_ctx_8192", 8192))
        self.assertEqual(
            context_run_error("A", "manual", 8192),
            "unknown_run_id_for_role",
        )
        self.assertEqual(
            context_run_error("A", "a_ctx_8192", 4096),
            "context_size_mismatch",
        )
        self.assertEqual(
            context_run_error("B", "a_ctx_8192", 8192),
            "unknown_run_id_for_role",
        )
        self.assertEqual(
            context_run_error("B", "b_ctx_2048", 4096),
            "context_size_mismatch",
        )
        self.assertEqual(context_predecessor("A", "a_ctx_8192"), "a_ctx_4096")
        self.assertEqual(context_predecessor("B", "b_ctx_8192"), "b_ctx_4096")

    def test_current_prompt_id_is_rejected_before_predecessor(self):
        self.assertEqual(
            context_run_error(
                "A",
                "a_ctx_4096",
                4096,
                prompt_id="manual",
            ),
            "prompt_id_mismatch",
        )
        self.assertEqual(
            context_run_error(
                "B",
                "b_ctx_4096",
                4096,
                prompt_id="manual",
            ),
            "prompt_id_mismatch",
        )
        self.assertEqual(
            context_run_error(
                "A",
                "a_ctx_4096",
                4096,
                experiment_type="server",
            ),
            "experiment_type_mismatch",
        )
        self.assertIsNone(
            context_run_error(
                "A",
                "a_ctx_4096",
                4096,
                prompt_id="context_sweep",
                experiment_type="cli",
            )
        )

    def test_predecessor_must_be_successful_same_boot_and_model(self):
        predecessor = valid_row("a_ctx_4096")
        registry = registry_for([predecessor])
        self.assertIsNone(
            _context_prerequisite_error(
                [predecessor],
                role="A",
                run_id="a_ctx_8192",
                context_size=8192,
                model_id="qwen2.5-1.5b-q4_k_m",
                boot_id="boot-1",
                registry_rows=registry,
            )
        )
        self.assertIn(
            "context_predecessor",
            _context_prerequisite_error(
                [],
                role="A",
                run_id="a_ctx_8192",
                context_size=8192,
                model_id="qwen2.5-1.5b-q4_k_m",
                boot_id="boot-1",
                registry_rows=registry,
            ),
        )
        wrong_boot = dict(predecessor, b1_boot_id="boot-2")
        self.assertIn(
            "context_predecessor",
            _context_prerequisite_error(
                [wrong_boot],
                role="A",
                run_id="a_ctx_8192",
                context_size=8192,
                model_id="qwen2.5-1.5b-q4_k_m",
                boot_id="boot-1",
                registry_rows=registry,
            ),
        )
        wrong_model = dict(predecessor, model_id="other")
        self.assertIn(
            "context_predecessor",
            _context_prerequisite_error(
                [wrong_model],
                role="A",
                run_id="a_ctx_8192",
                context_size=8192,
                model_id="qwen2.5-1.5b-q4_k_m",
                boot_id="boot-1",
                registry_rows=registry,
            ),
        )
        wrong_revision = dict(predecessor, model_revision="other")
        self.assertIn(
            "context_predecessor",
            _context_prerequisite_error(
                [wrong_revision],
                role="A",
                run_id="a_ctx_8192",
                context_size=8192,
                model_id="qwen2.5-1.5b-q4_k_m",
                boot_id="boot-1",
                registry_rows=registry,
            ),
        )
        over_rss = dict(predecessor, rss_peak_bytes=4 * 1024**3)
        self.assertIn(
            "context_predecessor",
            _context_prerequisite_error(
                [over_rss],
                role="A",
                run_id="a_ctx_8192",
                context_size=8192,
                model_id="qwen2.5-1.5b-q4_k_m",
                boot_id="boot-1",
                registry_rows=registry,
            ),
        )
        no_b3 = dict(predecessor, b3_restored=False)
        self.assertIn(
            "context_predecessor",
            _context_prerequisite_error(
                [no_b3],
                role="A",
                run_id="a_ctx_8192",
                context_size=8192,
                model_id="qwen2.5-1.5b-q4_k_m",
                boot_id="boot-1",
                registry_rows=registry,
            ),
        )
        wrong_context = dict(predecessor, context_size=512)
        self.assertIn(
            "context_predecessor_context_mismatch",
            _context_prerequisite_error(
                [wrong_context],
                role="A",
                run_id="a_ctx_8192",
                context_size=8192,
                model_id="qwen2.5-1.5b-q4_k_m",
                boot_id="boot-1",
                registry_rows=registry,
            ),
        )
        wrong_prompt = dict(predecessor, prompt_id="manual")
        self.assertIn(
            "context_predecessor_prompt_mismatch",
            _context_prerequisite_error(
                [wrong_prompt],
                role="A",
                run_id="a_ctx_8192",
                context_size=8192,
                model_id="qwen2.5-1.5b-q4_k_m",
                boot_id="boot-1",
                registry_rows=registry,
            ),
        )

    def test_b8192_requires_b4096_under_8gb(self):
        predecessor = valid_row("b_ctx_4096", role="B", rss=7 * 1024**3)
        prerequisites = a_rows() + [valid_row("a_ctx_8192")]
        registry = registry_for(prerequisites + [predecessor])
        self.assertIsNone(
            _context_prerequisite_error(
                prerequisites + [predecessor],
                role="B",
                run_id="b_ctx_8192",
                context_size=8192,
                model_id="qwen2.5-7b-q4_k_m",
                boot_id="boot-1",
                registry_rows=registry,
            )
        )
        self.assertEqual(
            _context_prerequisite_error(
                [predecessor],
                role="B",
                run_id="b_ctx_8192",
                context_size=8192,
                model_id="qwen2.5-7b-q4_k_m",
                boot_id="boot-1",
                registry_rows=registry,
            ),
            "a_prerequisite_duplicate_or_missing:a_cold_short",
        )
        self.assertEqual(
            _context_prerequisite_error(
                a_rows() + [predecessor],
                role="B",
                run_id="b_ctx_8192",
                context_size=8192,
                model_id="qwen2.5-7b-q4_k_m",
                boot_id="boot-1",
                registry_rows=registry,
            ),
            "a8192_prerequisites_missing",
        )
        over_8gb = dict(predecessor, rss_peak_bytes=B_8192_PREVIOUS_RSS_LIMIT_BYTES)
        self.assertIn(
            "context_predecessor",
            _context_prerequisite_error(
                prerequisites + [over_8gb],
                role="B",
                run_id="b_ctx_8192",
                context_size=8192,
                model_id="qwen2.5-7b-q4_k_m",
                boot_id="boot-1",
                registry_rows=registry,
            ),
        )

    def test_registry_binding_is_required_for_predecessors(self):
        predecessor = valid_row("a_ctx_4096")
        registry = registry_for([predecessor])
        self.assertIn(
            "registry_reserve_count",
            _context_prerequisite_error(
                [predecessor],
                role="A",
                run_id="a_ctx_8192",
                context_size=8192,
                model_id="qwen2.5-1.5b-q4_k_m",
                boot_id="boot-1",
                registry_rows=[],
            ),
        )
        reserve_only = [
            item for item in registry if item.get("record_type") == "reserve"
        ]
        self.assertIn(
            "registry_result_not_sealed",
            _context_prerequisite_error(
                [predecessor],
                role="A",
                run_id="a_ctx_8192",
                context_size=8192,
                model_id="qwen2.5-1.5b-q4_k_m",
                boot_id="boot-1",
                registry_rows=reserve_only,
            ),
        )
        changed = dict(predecessor, notes="forged")
        self.assertIn(
            "registry_result_not_sealed",
            _context_prerequisite_error(
                [changed],
                role="A",
                run_id="a_ctx_8192",
                context_size=8192,
                model_id="qwen2.5-1.5b-q4_k_m",
                boot_id="boot-1",
                registry_rows=registry,
            ),
        )
        aborted = dict(predecessor)
        aborted.update(
            status="aborted",
            experiment_status="failed_aborted",
            stop_reason="monitor_failed",
            requires_reboot=True,
            b3_status="unavailable",
            b3_restored=False,
            b3_id=None,
            b3_run_id=None,
            b3_timestamp=None,
        )
        self.assertIn(
            "context_predecessor",
            _context_prerequisite_error(
                [aborted],
                role="A",
                run_id="a_ctx_8192",
                context_size=8192,
                model_id="qwen2.5-1.5b-q4_k_m",
                boot_id="boot-1",
                registry_rows=registry_for([aborted]),
            ),
        )

    def test_repeated_run_is_rejected(self):
        predecessor = valid_row("a_ctx_4096")
        current = valid_row("a_ctx_8192")
        self.assertIn(
            "run_already_exists",
            _context_prerequisite_error(
                [predecessor, current],
                role="A",
                run_id="a_ctx_8192",
                context_size=8192,
                model_id="qwen2.5-1.5b-q4_k_m",
                boot_id="boot-1",
            ),
        )


if __name__ == "__main__":
    unittest.main()
