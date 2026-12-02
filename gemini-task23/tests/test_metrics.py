import unittest

from evaluation import apply_outcome, compare_outcome, summarize_family
from models import EvidenceGroup, Question, RetrievalOutcome, ScoredChunk
from tests.fakes import chunk


def question():
    return Question(
        id="q",
        category="test",
        question="test?",
        expected_answer="a b",
        expected_source="doc.md",
        expected_section="Section",
        evidence_groups=(
            EvidenceGroup("g1", all_of=("Alpha",)),
            EvidenceGroup("g2", all_of=("Beta",)),
        ),
    )


def scored(cid, text, source="doc.md"):
    return ScoredChunk(chunk=chunk(cid, text, source=source))


def outcome(final):
    return RetrievalOutcome(
        question_id="q",
        family="fixed",
        strategy="A",
        index_id="idx",
        original_query="test?",
        rewritten_query=None,
        candidates=final,
        final=final,
        audit=[],
        candidates_before=len(final),
        candidates_after=len(final),
    )


class MetricsTest(unittest.TestCase):
    def test_hit_requires_full_evidence(self):
        result = apply_outcome(question(), outcome([scored("a", "Alpha only")]), top_k=5)
        self.assertFalse(result.evidence_hit)
        self.assertEqual(result.partial_coverage, 0.5)

    def test_evidence_can_be_across_chunks(self):
        result = apply_outcome(
            question(),
            outcome([scored("a", "Alpha"), scored("b", "Beta")]),
            top_k=5,
        )
        self.assertTrue(result.evidence_hit)
        self.assertEqual(result.rank_complete, 2)

    def test_source_only_is_not_relevant(self):
        result = apply_outcome(question(), outcome([scored("a", "nothing")]), top_k=5)
        self.assertEqual(result.relevant_count, 0)
        self.assertEqual(result.irrelevant_count, 1)

    def test_improved_and_worsened(self):
        baseline = apply_outcome(question(), outcome([scored("a", "nothing")]), top_k=5)
        improved = apply_outcome(question(), outcome([scored("b", "Alpha Beta")]), top_k=5)
        self.assertEqual(compare_outcome(baseline, improved)["status"], "improved")
        self.assertEqual(compare_outcome(improved, baseline)["status"], "worsened")


if __name__ == "__main__":
    unittest.main()
