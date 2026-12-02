import unittest

from experiment import load_dataset
from models import RetrievalResult, RetrievedChunk
from retrieval import IndexRetriever


class RetrievalEvidenceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.questions = {q.id: q for q in load_dataset()}
        cls.q01 = cls.questions["q01_mcp_servers"]

    def _result(self, chunks):
        result = RetrievalResult(
            question_id=self.q01.id,
            family="structural",
            index_id="idx",
            chunks=chunks,
        )
        IndexRetriever.evaluate_evidence(self.q01, result, top_k=5)
        return result

    def _chunk(self, rank, text, source=None, section=None):
        return RetrievedChunk(
            rank=rank,
            score=1.0,
            chunk_id=f"c{rank}",
            source=source or self.q01.expected_source,
            title="t",
            section=section or self.q01.expected_section,
            section_path=(section or self.q01.expected_section,),
            line_start=1,
            line_end=1,
            char_start=0,
            char_end=len(text),
            text=text,
        )

    def test_source_only_is_not_a_hit(self):
        result = self._result([self._chunk(1, "catalog")])
        self.assertTrue(result.document_hit)
        self.assertFalse(result.evidence_hit)
        self.assertEqual(result.status, "miss")

    def test_all_evidence_anchors_are_required(self):
        text = "catalog notes filesystem server-filesystem@2.4.0 read-only"
        result = self._result([self._chunk(1, text)])
        self.assertTrue(result.evidence_hit)
        self.assertEqual(result.status, "hit")
        self.assertEqual(result.rank_complete, 1)

    def test_evidence_can_be_spread_across_chunks(self):
        text1 = "catalog notes filesystem server-filesystem@2.4.0"
        text2 = "read-only"
        result = self._result([self._chunk(1, text1), self._chunk(2, text2)])
        self.assertTrue(result.evidence_hit)
        self.assertEqual(result.rank_complete, 2)

    def test_wrong_source_is_not_a_hit(self):
        text = "catalog notes filesystem server-filesystem@2.4.0 read-only"
        result = self._result([self._chunk(1, text, source="other.md")])
        self.assertFalse(result.document_hit)
        self.assertFalse(result.evidence_hit)


if __name__ == "__main__":
    unittest.main()
