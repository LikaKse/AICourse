import unittest

from fusion import reciprocal_rank_fusion
from models import ScoredChunk
from tests.fakes import chunk


def scored(cid, text, *, vr=None, lr=None, vs=None, ls=None, coverage=0.0):
    return ScoredChunk(
        chunk=chunk(cid, text),
        vector_rank=vr,
        lexical_rank=lr,
        vector_score=vs,
        lexical_score=ls,
        exact_coverage=coverage,
    )


class RRFTest(unittest.TestCase):
    def test_both_contributions_are_summed(self):
        vector = [scored("a", "a", vr=1, vs=0.9), scored("b", "b", vr=2, vs=0.8)]
        lexical = [scored("a", "a", lr=1, ls=10.0), scored("c", "c", lr=2, ls=9.0)]
        fused = reciprocal_rank_fusion(vector, lexical, k=60, top_k=3)
        by_id = {item.chunk.chunk.chunk_id: item for item in fused}
        self.assertEqual(by_id["a"].origin, "both")
        self.assertGreater(by_id["a"].vector_contribution, 0)
        self.assertGreater(by_id["a"].lexical_contribution, 0)
        self.assertAlmostEqual(
            by_id["a"].rrf_score,
            by_id["a"].vector_contribution + by_id["a"].lexical_contribution,
        )

    def test_no_duplicate_final(self):
        vector = [scored("a", "a", vr=1, vs=0.9), scored("a", "a", vr=2, vs=0.8)]
        lexical = [scored("a", "a", lr=1, ls=10.0)]
        fused = reciprocal_rank_fusion(vector, lexical, top_k=5)
        self.assertEqual(len(fused), 1)
        self.assertEqual(fused[0].origin, "both")

    def test_deterministic_tie_break(self):
        vector = [scored("b", "b", vr=1, vs=0.5), scored("a", "a", vr=1, vs=0.5)]
        lexical = [scored("a", "a", lr=1, ls=1.0), scored("b", "b", lr=1, ls=1.0)]
        first = reciprocal_rank_fusion(vector, lexical, top_k=5)
        second = reciprocal_rank_fusion(vector, lexical, top_k=5)
        self.assertEqual([x.chunk.chunk.chunk_id for x in first], [x.chunk.chunk.chunk_id for x in second])


if __name__ == "__main__":
    unittest.main()
