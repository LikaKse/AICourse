from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import config
import experiment
import models


class ExperimentTest(unittest.TestCase):
    def test_control_questions(self) -> None:
        questions = experiment.load_control_questions()
        self.assertEqual(len(questions), 10)
        self.assertEqual(len({item["id"] for item in questions}), 10)
        for item in questions:
            self.assertIn("required_facts", item)
            self.assertIn("forbidden", item)

    def test_evidence_from_day28(self) -> None:
        evidence = experiment.load_evidence()
        self.assertEqual(len(evidence), 15)
        for item in evidence.values():
            self.assertEqual(len(item["evidence"]), 5)
            self.assertEqual(
                [chunk.label for chunk in item["evidence"]],
                ["S1", "S2", "S3", "S4", "S5"],
            )

    def test_evidence_is_identical_across_configs(self) -> None:
        evidence = experiment.load_evidence()
        first = next(iter(evidence))
        matrix = experiment.build_matrix()
        rendered = set()
        for item in matrix:
            prompt = experiment.prompts.build_prompt(
                item["prompt_id"],
                evidence[first]["question"],
                evidence[first]["evidence"],
            )
            user = experiment.prompts.build_user_prompt(
                evidence[first]["question"], evidence[first]["evidence"]
            )
            self.assertIn(user, prompt)
            rendered.add(user)
        self.assertEqual(len(rendered), 1)

    def test_matrix_order_is_deterministic(self) -> None:
        first = experiment.build_matrix()
        second = experiment.build_matrix()
        self.assertEqual(first, second)
        sizes = [config.MODEL_SPECS_BY_KEY[item["model_key"]].expected_size for item in first]
        self.assertEqual(sizes, sorted(sizes))

    def test_manifest_payload(self) -> None:
        verifications = [
            models.ModelVerification(spec=spec, status=models.STATUS_VERIFIED)
            for spec in config.MODEL_SPECS
        ]
        manifest = experiment.build_manifest(verifications)
        self.assertEqual(manifest["overall_status"], models.STATUS_VERIFIED)
        self.assertTrue(manifest["m2_ready"])
        self.assertEqual(manifest["matrix"]["planned_runs"], 120)
        self.assertEqual(len(manifest["models"]), 3)

    def test_manifest_is_blocked_when_any_model_is_blocked(self) -> None:
        verifications = [
            models.ModelVerification(spec=spec, status=models.STATUS_VERIFIED)
            for spec in config.MODEL_SPECS
        ]
        verifications[-1].status = models.STATUS_BLOCKED
        manifest = experiment.build_manifest(verifications)
        self.assertEqual(manifest["overall_status"], models.STATUS_BLOCKED)
        self.assertFalse(manifest["m2_ready"])

    def test_write_manifest_stays_in_project(self) -> None:
        with tempfile.TemporaryDirectory(dir=config.PROJECT_ROOT) as tmp:
            target = Path(tmp) / "manifest.json"
            verifications = [
                models.ModelVerification(spec=spec, status=models.STATUS_VERIFIED)
                for spec in config.MODEL_SPECS
            ]
            written = experiment.write_manifest(
                experiment.build_manifest(verifications), target
            )
            self.assertEqual(written, target.resolve())
            payload = json.loads(target.read_text(encoding="utf-8"))
            self.assertEqual(payload["schema_version"], "day29-m2-model-manifest")
        with self.assertRaises(PermissionError):
            experiment.write_manifest({}, config.DAY28_ROOT / "manifest.json")

    def test_matrix_cli(self) -> None:
        self.assertEqual(experiment.main(["--matrix"]), 0)

    def test_preflight_report_keeps_failure_exit_code(self) -> None:
        failed = {"ok": False, "checks": [], "violations": ["observability"]}
        with mock.patch.object(experiment.memory_guard, "preflight", return_value=failed):
            self.assertEqual(experiment.main(["--preflight", "--report"]), 4)

    def test_preflight_report_passes_when_ok(self) -> None:
        ok = {"ok": True, "checks": [], "violations": []}
        with mock.patch.object(experiment.memory_guard, "preflight", return_value=ok):
            self.assertEqual(experiment.main(["--preflight", "--report"]), 0)


if __name__ == "__main__":
    unittest.main()
