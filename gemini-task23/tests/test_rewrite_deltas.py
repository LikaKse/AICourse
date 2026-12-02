import unittest

from experiment import _metric_delta


class RewriteDeltaTest(unittest.TestCase):
    def test_directions(self):
        original = {"hit_at_1": 0.5, "hit_at_3": 0.8, "hit_at_5": 0.9, "mrr": 0.64}
        rewritten = {"hit_at_1": 0.4, "hit_at_3": 0.7, "hit_at_5": 0.8, "mrr": 0.60}
        delta = _metric_delta(rewritten, original)
        self.assertEqual(delta, {"hit_at_1": -0.1, "hit_at_3": -0.1, "hit_at_5": -0.1, "mrr": -0.04})

    def test_fusion_direction_is_hybrid_minus_vector(self):
        vector = {"hit_at_1": 0.5, "hit_at_3": 0.8, "hit_at_5": 0.9, "mrr": 0.64}
        hybrid = {"hit_at_1": 0.4, "hit_at_3": 0.9, "hit_at_5": 0.9, "mrr": 0.65}
        delta = _metric_delta(hybrid, vector)
        self.assertEqual(delta["hit_at_1"], -0.1)
        self.assertEqual(delta["hit_at_3"], 0.1)
        self.assertEqual(delta["hit_at_5"], 0.0)


if __name__ == "__main__":
    unittest.main()
