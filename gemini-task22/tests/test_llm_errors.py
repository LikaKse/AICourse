import unittest

from evaluation import evaluate_generation
from experiment import load_dataset
from llm_client import FakeLLM
from rag_pipeline import run_question
from tests.fakes import FakeRetriever


class LlmErrorTest(unittest.TestCase):
    def test_error_does_not_break_one_result(self):
        question = load_dataset()[0]
        llm = FakeLLM({(question.id, "rag"): RuntimeError("simulated llm failure")})
        result = run_question(
            question,
            mode="rag",
            family="structural",
            retriever=FakeRetriever(),
            llm=llm,
        )
        self.assertEqual(result.generation.status, "llm_error")
        self.assertEqual(result.error_category, "llm_error")


if __name__ == "__main__":
    unittest.main()
