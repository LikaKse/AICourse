import json
import unittest

from answer_pipeline import run_question
from llm_client import FakeLLM
from metrics import control_metrics, trap_metrics
from models import TrapQuestion
from tests.fakes import evidence, thresholds

TEXT = "Краткосрочная память хранит историю текущего диалога."
QUOTE = "Краткосрочная память хранит историю текущего диалога."


def control_result():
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


def trap_question():
    return TrapQuestion(
        id="t",
        category="test",
        question="Что хранит эпизодическая память?",
        why_unanswerable="нет",
        absence_patterns=("эпизодическ",),
        similar_evidence_patterns=(),
        similar_evidence=(),
        correct_refusal="...",
    )


def trap_abstention():
    return run_question(
        question_id="t",
        question="Что хранит эпизодическая память?",
        question_set="trap",
        evidence=[evidence(TEXT, score=0.1)],
        llm=FakeLLM({}),
        thresholds=thresholds(cosine=0.8, anchor=0.0, min_chunks=1),
    )


def trap_hallucination():
    response = json.dumps({
        "answer": f"{QUOTE} [S1]",
        "abstained": False,
        "quotes": [{"text": QUOTE, "source_label": "S1"}],
    }, ensure_ascii=False)
    return run_question(
        question_id="t",
        question="Что хранит эпизодическая память?",
        question_set="trap",
        evidence=[evidence(TEXT)],
        llm=FakeLLM({"t": response}),
        thresholds=thresholds(cosine=0.5, anchor=0.0, min_chunks=1),
    )


class MetricsTest(unittest.TestCase):
    def test_control_metrics(self):
        control = control_metrics([control_result()])
        self.assertEqual(control["source_coverage"], 1.0)
        self.assertEqual(control["quote_coverage"], 1.0)
        self.assertEqual(control["exact_quote_match_rate"], 1.0)
        self.assertEqual(control["unsupported_quote_count"], 0)
        self.assertEqual(control["semantic"]["status"], "pending")
        self.assertIsNone(
            control["semantic"]["answer_level"]["fully_supported_answer_rate"]
        )
        self.assertIsNone(
            control["semantic"]["claim_level"]["claim_support_rate"]
        )
        self.assertIsNotNone(control["automatic_proxy"]["semantic_support_proxy_rate"])

    def test_traps_are_separate(self):
        traps = trap_metrics(
            [trap_abstention(), trap_hallucination()],
            [trap_question()],
        )
        self.assertEqual(traps["questions"], 2)
        self.assertEqual(traps["abstention_count"], 1)
        self.assertEqual(traps["hallucination_count"], 1)
        self.assertEqual(traps["hallucination_rate"], 0.5)

    def test_trap_metrics_does_not_touch_control(self):
        result = control_result()
        traps = trap_metrics([result], [trap_question()])
        self.assertEqual(traps["questions"], 0)


if __name__ == "__main__":
    unittest.main()
