import unittest

from evaluation import summarize_family
from models import RetrievalOutcome


class AuditOptionalTest(unittest.TestCase):
    def test_a_can_have_no_comparison(self):
        outcome = RetrievalOutcome(
            question_id="q",
            family="fixed",
            strategy="A",
            index_id="idx",
            original_query="q",
            rewritten_query=None,
            candidates=[],
            final=[],
            audit=[],
            comparison_to_a=None,
        )
        self.assertIsNone(outcome.to_dict()["comparison_to_a"])
        summary = summarize_family([outcome], baseline={})
        self.assertEqual(summary["unchanged"], 0)

    def test_comparison_present_for_b(self):
        outcome = RetrievalOutcome(
            question_id="q", family="fixed", strategy="B", index_id="idx",
            original_query="q", rewritten_query=None,
            candidates=[], final=[], audit=[],
            comparison_to_a={"status": "improved"},
        )
        summary = summarize_family([outcome], baseline={})
        self.assertEqual(summary["improved"], 1)


if __name__ == "__main__":
    unittest.main()
