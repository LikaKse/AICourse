import json
import tempfile
import unittest
from pathlib import Path

import settings
from experiment import ExperimentConfig, load_control, load_traps, load_results, run_experiment
from guards import validate_calibration_artifacts, validate_trap_audit
from llm_client import ExtractiveFakeLLM
from relevance_gate import load_thresholds
from task21_reader import Task21Reader, load_e5_embedder


class OfflineE2ETest(unittest.TestCase):
    @unittest.skipUnless(
        settings.TASK21_DB.is_file()
        and settings.TRAP_AUDIT.is_file()
        and settings.CALIBRATION_AUDIT.is_file()
        and settings.THRESHOLD_PATH.is_file()
        and settings.CALIBRATION_RESULTS_PATH.is_file()
        and settings.TASK21_CACHE.is_dir(),
        "offline E2E prerequisites not found",
    )
    def test_all_15_questions_and_artifacts(self):
        trap_audit = json.loads(settings.TRAP_AUDIT.read_text(encoding="utf-8"))
        calibration_audit = json.loads(
            settings.CALIBRATION_AUDIT.read_text(encoding="utf-8")
        )
        calibration_results = json.loads(
            settings.CALIBRATION_RESULTS_PATH.read_text(encoding="utf-8")
        )
        thresholds = load_thresholds(settings.THRESHOLD_PATH)
        reader = Task21Reader(settings.TASK21_DB)
        try:
            before = reader.sha256()
            validate_trap_audit(trap_audit, reader)
            validate_calibration_artifacts(
                calibration_audit=calibration_audit,
                thresholds=thresholds,
                reader=reader,
            )
            embedder = load_e5_embedder(local_files_only=True)
            with tempfile.TemporaryDirectory() as tmp:
                run_dir, summary = run_experiment(
                    control_questions=load_control(),
                    traps=load_traps(),
                    reader=reader,
                    embedder=embedder,
                    llm=ExtractiveFakeLLM(),
                    config=ExperimentConfig(
                        run_id="e2e",
                        results_dir=Path(tmp),
                    ),
                    thresholds=thresholds,
                    trap_audit=trap_audit,
                    calibration_audit=calibration_audit,
                    calibration_results=calibration_results,
                )
                self.assertTrue((run_dir / "answers.jsonl").is_file())
                self.assertTrue((run_dir / "quote_verification.jsonl").is_file())
                self.assertTrue((run_dir / "claim_audit.jsonl").is_file())
                self.assertTrue((run_dir / "metrics_control.json").is_file())
                self.assertTrue((run_dir / "metrics_traps.json").is_file())
                self.assertTrue((run_dir / "report.md").is_file())
                results = load_results(run_dir)
                self.assertEqual(len([r for r in results if r.question_set == "control"]), 10)
                self.assertEqual(len([r for r in results if r.question_set == "trap"]), 5)
                for result in results:
                    for quote in result.envelope.quotes:
                        self.assertTrue(quote.verification.matched)
                        self.assertIn(
                            quote.verification.coordinate_space,
                            {"ws-v1"},
                        )
                self.assertEqual(summary["semantic_status"], "pending")
                self.assertIsNone(summary["fully_supported_answer_rate"])
            after = reader.sha256()
            self.assertEqual(before, after)
        finally:
            reader.close()


if __name__ == "__main__":
    unittest.main()
