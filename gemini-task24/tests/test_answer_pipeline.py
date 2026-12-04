import json
import unittest

from answer_pipeline import run_question
from llm_client import FakeLLM
from tests.fakes import evidence, thresholds

TEXT = "Краткосрочная память хранит историю текущего диалога."
QUOTE = "Краткосрочная память хранит историю текущего диалога."


def response(answer, quotes=None, abstained=False):
    return json.dumps({
        "answer": answer,
        "abstained": abstained,
        "quotes": quotes or [],
    }, ensure_ascii=False)


class AnswerPipelineTest(unittest.TestCase):
    def test_gate_fail_does_not_call_llm(self):
        llm = FakeLLM({})
        result = run_question(
            question_id="q",
            question="Что хранит краткосрочная память?",
            question_set="control",
            evidence=[evidence(TEXT, score=0.1)],
            llm=llm,
            thresholds=thresholds(cosine=0.8, anchor=0.0, min_chunks=1),
        )
        self.assertTrue(result.envelope.abstained)
        self.assertEqual(llm.calls, [])
        self.assertEqual(
            result.envelope.abstention["reason"], "insufficient_relevance"
        )

    def test_exact_quote_accepted(self):
        result = run_question(
            question_id="q",
            question="Что хранит краткосрочная память?",
            question_set="control",
            evidence=[evidence(TEXT)],
            llm=FakeLLM({"q": response(f"{QUOTE} [S1]", [{"text": QUOTE, "source_label": "S1"}])}),
            thresholds=thresholds(cosine=0.5, anchor=0.0, min_chunks=1),
        )
        self.assertFalse(result.envelope.abstained)
        self.assertEqual(len(result.envelope.quotes), 1)
        self.assertEqual(len(result.envelope.sources), 1)
        self.assertEqual(result.envelope.validation["unsupported_quote_count"], 0)

    def test_fabricated_quote_triggers_abstention(self):
        result = run_question(
            question_id="q",
            question="Что хранит краткосрочная память?",
            question_set="control",
            evidence=[evidence(TEXT)],
            llm=FakeLLM({"q": response(
                "Выдуманный ответ [S1]",
                [{"text": "Совсем другая выдуманная цитата без совпадения.", "source_label": "S1"}],
            )}),
            thresholds=thresholds(cosine=0.5, anchor=0.0, min_chunks=1),
        )
        self.assertTrue(result.envelope.abstained)
        self.assertEqual(result.envelope.abstention["reason"], "no_verified_quotes")
        self.assertGreaterEqual(result.envelope.validation["unsupported_quote_count"], 1)
        self.assertEqual(result.envelope.sources, [])
        self.assertEqual(result.envelope.quotes, [])

    def test_abstained_with_quotes_is_invalid(self):
        result = run_question(
            question_id="q",
            question="Что хранит краткосрочная память?",
            question_set="trap",
            evidence=[evidence(TEXT)],
            llm=FakeLLM({"q": response(
                "Не знаю. Уточните вопрос.",
                [{"text": QUOTE, "source_label": "S1"}],
                abstained=True,
            )}),
            thresholds=thresholds(cosine=0.5, anchor=0.0, min_chunks=1),
        )
        self.assertTrue(result.envelope.abstained)
        self.assertEqual(result.envelope.abstention["reason"], "invalid_output")
        self.assertEqual(result.envelope.sources, [])

    def test_answer_without_labels_abstains(self):
        result = run_question(
            question_id="q",
            question="Что хранит краткосрочная память?",
            question_set="control",
            evidence=[evidence(TEXT)],
            llm=FakeLLM({"q": response("Ответ без ссылки.", [{"text": QUOTE, "source_label": "S1"}])}),
            thresholds=thresholds(cosine=0.5, anchor=0.0, min_chunks=1),
        )
        self.assertTrue(result.envelope.abstained)
        self.assertEqual(result.envelope.abstention["reason"], "missing_answer_labels")


if __name__ == "__main__":
    unittest.main()
