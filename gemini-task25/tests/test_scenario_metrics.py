import unittest

from scenario_metrics import scenario_metrics


class ScenarioMetricsTest(unittest.TestCase):
    def test_hits_and_mrr(self):
        rows = [
            {"control_id": "a", "original_rank": None, "rewrite_rank": 1},
            {"control_id": "b", "original_rank": 3, "rewrite_rank": 2},
            {"control_id": "c", "original_rank": None, "rewrite_rank": 5},
            {"control_id": "d", "original_rank": 1, "rewrite_rank": 1},
            {"control_id": "e", "original_rank": None, "rewrite_rank": None},
        ]
        metrics = scenario_metrics(rows)
        self.assertEqual(metrics["original_hit_count"], 2)
        self.assertEqual(metrics["rewrite_hit_count"], 4)
        self.assertEqual(metrics["delta"], 2)
        self.assertEqual(metrics["original_hit_at_1"], 1)
        self.assertEqual(metrics["rewrite_hit_at_1"], 2)
        self.assertEqual(metrics["original_hit_at_5"], 2)
        self.assertEqual(metrics["rewrite_hit_at_5"], 4)
        self.assertEqual(metrics["original_mrr"], round((1 / 3 + 1) / 5, 6))
        self.assertEqual(metrics["rewrite_mrr"], round((1 + 1 / 2 + 1 / 5 + 1) / 5, 6))


if __name__ == "__main__":
    unittest.main()
