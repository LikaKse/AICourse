import json
import unittest

import settings
from guards import StaleCalibrationError, validate_calibration_artifacts
from relevance_gate import load_thresholds
from scripts.audit_calibration import load_calibration
from scripts.calibrate_threshold import _confusion
from task21_reader import Task21Reader


class CalibrationTest(unittest.TestCase):
    def test_confusion_matrix(self):
        rows = [
            {
                "label": "answerable",
                "top1": 0.9,
                "anchor_coverage": 0.8,
                "scores": [0.9, 0.88],
            },
            {
                "label": "answerable",
                "top1": 0.6,
                "anchor_coverage": 0.8,
                "scores": [0.6, 0.55],
            },
            {
                "label": "unanswerable",
                "top1": 0.5,
                "anchor_coverage": 0.2,
                "scores": [0.5, 0.4],
            },
            {
                "label": "unanswerable",
                "top1": 0.95,
                "anchor_coverage": 0.9,
                "scores": [0.95, 0.9],
            },
        ]
        metrics = _confusion(rows, 0.8, 0.5, 1)
        self.assertEqual((metrics["tp"], metrics["tn"], metrics["fp"], metrics["fn"]), (1, 1, 1, 1))
        self.assertEqual(metrics["tpr"], 0.5)
        self.assertEqual(metrics["tnr"], 0.5)
        self.assertEqual(metrics["balanced_accuracy"], 0.5)

    @unittest.skipUnless(
        settings.CALIBRATION_DATASET.is_file(), "calibration dataset not found"
    )
    def test_dataset_has_8_plus_8(self):
        questions = load_calibration(settings.CALIBRATION_DATASET)
        self.assertEqual(len(questions), 16)
        self.assertEqual(sum(1 for item in questions if item.label == "answerable"), 8)
        self.assertEqual(sum(1 for item in questions if item.label == "unanswerable"), 8)
        for item in questions:
            self.assertTrue(item.rationale)
            self.assertTrue(item.origin)

    @unittest.skipUnless(
        settings.CALIBRATION_RESULTS_PATH.is_file(), "calibration results not found"
    )
    def test_results_contain_confusion_and_alternatives(self):
        payload = json.loads(
            settings.CALIBRATION_RESULTS_PATH.read_text(encoding="utf-8")
        )
        self.assertEqual(payload["sample_size"]["total"], 16)
        self.assertIn("warning", payload)
        selected = payload["selected"]
        for key in ("tp", "tn", "fp", "fn", "tpr", "tnr", "balanced_accuracy"):
            self.assertIn(key, selected)
        self.assertGreaterEqual(len(payload["alternatives"]), 2)
        self.assertTrue(payload["per_question"])
        for row in payload["per_question"]:
            self.assertIn("gate_passed", row)
            self.assertIn("result", row)
            self.assertIn(row["result"], {"TP", "TN", "FP", "FN"})

    @unittest.skipUnless(
        settings.THRESHOLD_PATH.is_file() and settings.CALIBRATION_DATASET.is_file(),
        "threshold or dataset not found",
    )
    def test_threshold_hashes(self):
        import hashlib

        threshold = json.loads(settings.THRESHOLD_PATH.read_text(encoding="utf-8"))
        dataset_hash = hashlib.sha256(
            settings.CALIBRATION_DATASET.read_bytes()
        ).hexdigest()
        self.assertEqual(threshold["calibration_dataset_sha256"], dataset_hash)
        self.assertEqual(threshold["sample_size"], 16)
        self.assertIn("not a statistical guarantee", threshold["warning"])

    @unittest.skipUnless(
        settings.CALIBRATION_DATASET.is_file(), "calibration dataset not found"
    )
    def test_calibration_ids_disjoint_from_control_traps(self):
        calibration = {item.id for item in load_calibration(settings.CALIBRATION_DATASET)}
        control = {
            item["id"]
            for item in json.loads(
                settings.CONTROL_DATASET.read_text(encoding="utf-8")
            )["questions"]
        }
        traps = {
            item["id"]
            for item in json.loads(
                settings.TRAP_DATASET.read_text(encoding="utf-8")
            )["questions"]
        }
        self.assertFalse(calibration & control)
        self.assertFalse(calibration & traps)

    @unittest.skipUnless(
        settings.TASK21_DB.is_file()
        and settings.CALIBRATION_AUDIT.is_file()
        and settings.THRESHOLD_PATH.is_file()
        and settings.CALIBRATION_RESULTS_PATH.is_file(),
        "calibration artifacts not found",
    )
    def test_calibration_guard_accepts_current(self):
        audit = json.loads(settings.CALIBRATION_AUDIT.read_text(encoding="utf-8"))
        thresholds = load_thresholds(settings.THRESHOLD_PATH)
        reader = Task21Reader(settings.TASK21_DB)
        try:
            result = validate_calibration_artifacts(
                calibration_audit=audit,
                thresholds=thresholds,
                reader=reader,
            )
        finally:
            reader.close()
        self.assertEqual(result["status"], "valid")

    @unittest.skipUnless(
        settings.TASK21_DB.is_file()
        and settings.CALIBRATION_AUDIT.is_file()
        and settings.THRESHOLD_PATH.is_file(),
        "calibration artifacts not found",
    )
    def test_calibration_guard_rejects_changed_hash(self):
        audit = json.loads(settings.CALIBRATION_AUDIT.read_text(encoding="utf-8"))
        audit["dataset_sha256"] = "0" * 64
        thresholds = load_thresholds(settings.THRESHOLD_PATH)
        reader = Task21Reader(settings.TASK21_DB)
        try:
            with self.assertRaises(StaleCalibrationError):
                validate_calibration_artifacts(
                    calibration_audit=audit,
                    thresholds=thresholds,
                    reader=reader,
                )
        finally:
            reader.close()


if __name__ == "__main__":
    unittest.main()
