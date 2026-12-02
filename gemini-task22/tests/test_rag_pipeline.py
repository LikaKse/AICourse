import unittest

from experiment import load_dataset
from llm_client import FakeLLM
from prompts import build_request
from rag_pipeline import run_question
from tests.fakes import FakeRetriever, SpyRetriever


class RagPipelineTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.questions = {q.id: q for q in load_dataset()}
        cls.q01 = cls.questions["q01_mcp_servers"]

    def test_no_rag_does_not_call_retriever(self):
        retriever = SpyRetriever()
        result = run_question(
            self.q01,
            mode="no-rag",
            family="structural",
            retriever=retriever,
            llm=FakeLLM(),
        )
        self.assertFalse(retriever.called)
        self.assertIsNone(result.retrieval)
        self.assertNotIn("[S1]", result.prompt)

    def test_rag_calls_retriever_and_keeps_sources(self):
        retriever = FakeRetriever()
        result = run_question(
            self.q01,
            mode="rag",
            family="structural",
            retriever=retriever,
            llm=FakeLLM({(self.q01.id, "rag"): "catalog notes filesystem"}),
        )
        self.assertTrue(retriever.calls)
        self.assertIsNotNone(result.retrieval)
        self.assertIn("[S1]", result.prompt)
        self.assertIn(self.q01.expected_source, result.prompt)
        self.assertTrue(result.retrieval.document_hit)

    def test_prompt_does_not_contain_expected_answer_or_facts(self):
        request = build_request(self.q01, "no-rag", None)
        self.assertNotIn(self.q01.expected_answer, request.user_prompt)
        self.assertNotIn("required_facts", request.user_prompt)
        self.assertNotIn("evaluation_criteria", request.user_prompt)
        rag_request = build_request(
            self.q01,
            "rag",
            FakeRetriever().retrieve(self.q01, "structural").chunks,
        )
        self.assertNotIn(self.q01.expected_answer, rag_request.user_prompt)


if __name__ == "__main__":
    unittest.main()
