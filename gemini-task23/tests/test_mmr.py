import unittest

import numpy as np

from models import ScoredChunk
from rerank import mmr_rerank
from tests.fakes import chunk


class MMRTest(unittest.TestCase):
    def test_mmr_limits_context_not_relevance(self):
        candidates = []
        for i in range(10):
            candidates.append(
                ScoredChunk(
                    chunk=chunk(f"c{i}", f"text {i}"),
                    vector_score=1.0 - i / 100,
                    vector_rank=i + 1,
                    embedding=np.array([1.0, float(i) / 10], dtype=np.float32),
                )
            )
        selected = mmr_rerank(candidates, np.array([1.0, 0.0], dtype=np.float32), top_k=5, lambda_=0.7)
        self.assertEqual(len(candidates), 10)
        self.assertEqual(len(selected), 5)
        self.assertEqual([item.final_rank for item in selected], [1, 2, 3, 4, 5])
        self.assertTrue(all(item.mmr_score is not None for item in selected))


if __name__ == "__main__":
    unittest.main()
