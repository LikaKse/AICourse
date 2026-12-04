import json
import unittest

from answer_pipeline import run_question
from llm_client import FakeLLM
from semantic_review import (
    SemanticReviewError,
    apply_review,
    build_review_template,
    semantic_summary,
)
from tests.fakes import evidence, thresholds

TEXT = "Краткосрочная память хранит историю текущего диалога."
QUOTE = "Краткосрочная память хранит историю текущего диалога."


def result():
    response = json.dumps({
        "answer": f"{QUOTE} [S1]",
        "abstained": False,
        "quotes": [{"text": QUOTE, "source_label": "S1"}],
    }, ensure_ascii=False)
    return run_question(
        question_id="q",
        question="Что хранит краткосрочная память?",
        question_set="control",
        evidence=[evidence(TEXT)],
        llm=FakeLLM({"q": response}),
        thresholds=thresholds(cosine=0.5, anchor=0.0, min_chunks=1),
    )


class SemanticReviewTest(unittest.TestCase):
    def test_pending_rate_is_null(self):
        summary = semantic_summary([result()], None)
        self.assertEqual(summary["status"], "pending")
        self.assertIsNone(summary["answer_level"]["fully_supported_answer_rate"])
        self.assertIsNone(summary["claim_level"]["claim_support_rate"])

    def test_partial_rate_is_null(self):
        item = result()
        review = build_review_template([item], run_id="r")
        review["items"][0]["claims"][0]["verdict"] = "supported"
        review["items"][0]["claims"][0]["supporting_quote_ids"] = ["Q1"]
        summary = semantic_summary([item], review)
        self.assertEqual(summary["status"], "partial")
        self.assertIsNone(summary["answer_level"]["fully_supported_answer_rate"])
        self.assertEqual(summary["answer_level"]["answer_review_coverage"], 0.0)

    def test_complete_rate_is_numeric(self):
        item = result()
        review = build_review_template([item], run_id="r")
        claim = review["items"][0]["claims"][0]
        claim["verdict"] = "supported"
        claim["supporting_quote_ids"] = ["Q1"]
        review["items"][0]["answer_verdict"] = "supported"
        summary = semantic_summary([item], review)
        self.assertEqual(summary["status"], "complete")
        self.assertEqual(summary["answer_level"]["fully_supported_answer_rate"], 1.0)
        self.assertEqual(summary["answer_level"]["answer_review_coverage"], 1.0)
        self.assertEqual(summary["claim_level"]["claim_support_rate"], 1.0)
        self.assertEqual(
            summary["claim_level"]["reviewable_claim_support_rate"], 1.0
        )

    def test_manual_partial_can_override_supported_claims(self):
        item = result()
        review = build_review_template([item], run_id="r")
        claim = review["items"][0]["claims"][0]
        claim["verdict"] = "supported"
        claim["supporting_quote_ids"] = ["Q1"]
        review["items"][0]["answer_verdict"] = "partially_supported"
        summary = semantic_summary([item], review)
        self.assertEqual(summary["status"], "complete")
        self.assertEqual(summary["answer_level"]["fully_supported_answer_rate"], 0.0)
        self.assertEqual(
            summary["answer_level"]["at_least_partially_supported_answer_rate"],
            1.0,
        )
        self.assertEqual(
            summary["answer_level"]["answer_verdict_counts"]["partially_supported"],
            1,
        )

    def test_supported_answer_requires_supported_claims(self):
        item = result()
        review = build_review_template([item], run_id="r")
        claim = review["items"][0]["claims"][0]
        claim["verdict"] = "unsupported"
        review["items"][0]["answer_verdict"] = "supported"
        with self.assertRaises(SemanticReviewError):
            semantic_summary([item], review)

    def test_hash_mismatch_rejected(self):
        item = result()
        review = build_review_template([item], run_id="r")
        review["items"][0]["answer_sha256"] = "bad"
        with self.assertRaises(SemanticReviewError):
            apply_review([item], review)

    def test_supported_without_quote_rejected(self):
        item = result()
        review = build_review_template([item], run_id="r")
        claim = review["items"][0]["claims"][0]
        claim["verdict"] = "supported"
        claim["supporting_quote_ids"] = []
        with self.assertRaises(SemanticReviewError):
            apply_review([item], review)


if __name__ == "__main__":
    unittest.main()
