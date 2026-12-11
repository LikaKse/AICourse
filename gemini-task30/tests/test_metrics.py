from __future__ import annotations

import sys
import unittest
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
if str(PROJECT) not in sys.path:
    sys.path.insert(0, str(PROJECT))

import metrics
from cloud_provider import MockCloudProvider
from local_provider import MockLocalProvider
from policy import Request
from router import Router


class MetricsTests(unittest.TestCase):
    def test_counts_privacy_and_cost(self) -> None:
        local = MockLocalProvider(answers={"S01": "Париж."}, default="Не могу ответить.")
        cloud = MockCloudProvider(default="Cloud answer with enough detail. " * 5)
        router = Router(local, cloud, online=True)
        results = [
            router.handle(Request("S01", "Столица Франции?")),
            router.handle(Request("C01", "Сложный вопрос " * 100)),
            router.handle(Request("P01", "email test@example.com", private=True)),
        ]
        summary = metrics.aggregate(results)
        self.assertEqual(summary["total"], 3)
        self.assertEqual(summary["local_final"], 2)
        self.assertEqual(summary["cloud_final"], 1)
        self.assertEqual(summary["privacy_protected"], 1)
        self.assertEqual(summary["privacy_kept"], 2)
        self.assertEqual(summary["cloud_attempted"], 1)
        self.assertGreater(summary["all_cloud_cost_estimate"], 0)
        self.assertGreater(summary["cloud_cost_all_attempts"], 0)
        self.assertEqual(summary["real_cloud_cost_estimate"], 0.0)  # mock cloud
        self.assertGreater(summary["estimated_savings"], 0)
        self.assertAlmostEqual(summary["local_share"], 2 / 3, places=4)

    def test_offline_counts(self) -> None:
        router = Router(
            MockLocalProvider(default="Локальный ответ с достаточной длиной."),
            MockCloudProvider(),
            online=False,
        )
        result = router.handle(Request("S01", "Что такое Python?"))
        summary = metrics.aggregate([result])
        self.assertEqual(summary["offline"], 1)
        self.assertEqual(summary["online"], 0)
        self.assertEqual(summary["cloud_attempted"], 0)
        self.assertEqual(summary["privacy_kept"], 1)


if __name__ == "__main__":
    unittest.main()
