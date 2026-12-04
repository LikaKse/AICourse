import json
import tempfile
import unittest
from pathlib import Path

from relevance_gate import (
    ThresholdArtifactError,
    evaluate_gate,
    load_thresholds,
)
from tests.fakes import evidence, thresholds


class RelevanceGateTest(unittest.TestCase):
    def test_boundary_scores(self):
        question = "Краткосрочная память"
        for score, expected in ((0.799999, False), (0.8, True), (0.800001, True)):
            decision = evaluate_gate(
                question,
                [evidence("Краткосрочная память хранит историю", score=score)],
                thresholds(cosine=0.8, anchor=0.0, min_chunks=1),
            )
            self.assertEqual(decision.passed, expected, score)

    def test_min_supporting_chunks_boundary(self):
        items = [
            evidence("Краткосрочная память хранит историю", score=0.9, rank=1),
            evidence("Краткосрочная память хранит историю", score=0.85, rank=2),
            evidence("Краткосрочная память хранит историю", score=0.5, rank=3),
        ]
        decision = evaluate_gate(
            "Краткосрочная память",
            items,
            thresholds(cosine=0.8, anchor=0.0, min_chunks=2),
        )
        self.assertTrue(decision.passed)
        self.assertEqual(decision.support_count, 2)

    def test_nan_score_fails_closed(self):
        decision = evaluate_gate(
            "Краткосрочная память",
            [evidence("Краткосрочная память", score=float("nan"))],
            thresholds(cosine=0.8, anchor=0.0, min_chunks=1),
        )
        self.assertFalse(decision.passed)

    def test_empty_context_fails(self):
        decision = evaluate_gate(
            "Краткосрочная память",
            [],
            thresholds(cosine=0.8, anchor=0.0, min_chunks=1),
        )
        self.assertFalse(decision.passed)
        self.assertEqual(decision.reason, "empty_context")

    def test_missing_threshold_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ThresholdArtifactError):
                load_thresholds(Path(tmp) / "missing.json")

    def test_bad_threshold_values_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "threshold.json"
            path.write_text(json.dumps({
                "schema_version": "day24-threshold-v1",
                "cosine_threshold": 1.5,
                "anchor_threshold": 0.1,
                "min_supporting_chunks": 1,
                "calibration_dataset_sha256": "a",
                "calibration_results_sha256": "b",
            }), encoding="utf-8")
            with self.assertRaises(ThresholdArtifactError):
                load_thresholds(path)


if __name__ == "__main__":
    unittest.main()
