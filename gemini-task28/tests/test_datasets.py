from __future__ import annotations

import unittest

import settings
from datasets import (
    DatasetError,
    load_bundle,
    load_control,
    load_traps,
    sha256_file,
)


class DatasetTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.bundle = load_bundle()

    def test_control_count_and_ids(self) -> None:
        self.assertEqual(len(self.bundle.control), settings.EXPECTED_CONTROL_COUNT)
        ids = [item.id for item in self.bundle.control]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertIn("q01_mcp_servers", ids)
        self.assertIn("q10_model_payload", ids)

    def test_trap_count_and_ids(self) -> None:
        self.assertEqual(len(self.bundle.traps), settings.EXPECTED_TRAP_COUNT)
        ids = [item.id for item in self.bundle.traps]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertIn("t01_http_429", ids)
        self.assertIn("t05_catalog_limit", ids)

    def test_control_and_traps_are_disjoint(self) -> None:
        self.assertFalse(
            {item.id for item in self.bundle.control}
            & {item.id for item in self.bundle.traps}
        )

    def test_dataset_sha_is_fixed(self) -> None:
        self.assertEqual(
            self.bundle.control_sha256,
            sha256_file(settings.TASK22_CONTROL_DATASET),
        )
        self.assertEqual(
            self.bundle.trap_sha256,
            sha256_file(settings.TASK24_TRAP_DATASET),
        )

    def test_control_has_evaluation_fields(self) -> None:
        for question in self.bundle.control:
            self.assertTrue(question.expected_answer)
            self.assertTrue(question.expected_source)
            self.assertTrue(question.evidence_groups)
            self.assertTrue(question.required_facts)

    def test_traps_require_abstention(self) -> None:
        for trap in self.bundle.traps:
            self.assertTrue(trap.expected_abstained)
            self.assertTrue(trap.correct_refusal)
            self.assertTrue(trap.forbidden_claims)

    def test_dataset_files_are_not_modified_by_loading(self) -> None:
        before = (
            sha256_file(settings.TASK22_CONTROL_DATASET),
            sha256_file(settings.TASK24_TRAP_DATASET),
        )
        load_control()
        load_traps()
        after = (
            sha256_file(settings.TASK22_CONTROL_DATASET),
            sha256_file(settings.TASK24_TRAP_DATASET),
        )
        self.assertEqual(before, after)

    def test_missing_dataset_is_rejected(self) -> None:
        with self.assertRaises(DatasetError):
            load_control("/definitely/missing.json")


if __name__ == "__main__":
    unittest.main()
