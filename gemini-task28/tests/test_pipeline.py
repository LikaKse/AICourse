from __future__ import annotations

import unittest

from backends import FakeBackend
from context_manager import ContextManager
from pipeline import AllowAllGate, RAGPipeline, RejectAllGate
from retrieval import StaticRetriever
from tests.helpers import make_chunk, make_question, make_retrieved, model_json, quote


class PipelineTest(unittest.TestCase):
    def setUp(self) -> None:
        self.chunk1 = make_chunk("chunk-1")
        self.chunk2 = make_chunk(
            "chunk-2",
            text="Второй фрагмент содержит дополнительные сведения для проверки.",
            source="gemini-task17/README.md",
        )
        self.retrieved = [
            make_retrieved(self.chunk1, rank=1),
            make_retrieved(self.chunk2, rank=2),
        ]
        self.question = make_question()

    def pipeline(self, backend, *, gate=None, context_size=2048):
        return RAGPipeline(
            retriever=StaticRetriever({}, default=self.retrieved),
            context_manager=ContextManager(
                context_size=context_size,
                max_output_tokens=192,
                safety_margin=128,
            ),
            backend=backend,
            gate=gate or AllowAllGate(),
        )

    def run_pipeline(self, pipeline):
        return pipeline.run(
            question_id=self.question.id,
            question=self.question.question,
            top_k=2,
        )

    def test_valid_answer(self) -> None:
        backend = FakeBackend(
            {
                self.question.id: model_json(
                    "Ответ [S1].", [quote(self.chunk1.text, "S1")]
                )
            }
        )
        result = self.run_pipeline(self.pipeline(backend))
        self.assertEqual(result.stage, "ok")
        self.assertFalse(result.abstained)
        self.assertEqual(result.attempts, 1)
        self.assertEqual(result.retries, 0)
        self.assertEqual(result.sources[0].chunk_id, "chunk-1")

    def test_retry_exactly_once_then_success(self) -> None:
        backend = FakeBackend(
            {
                self.question.id: [
                    "{not json",
                    model_json("Ответ [S1].", [quote(self.chunk1.text, "S1")]),
                ]
            }
        )
        result = self.run_pipeline(self.pipeline(backend))
        self.assertEqual(result.stage, "ok")
        self.assertEqual(result.attempts, 2)
        self.assertEqual(result.retries, 1)
        self.assertEqual(len(backend.requests), 2)
        self.assertIn("schema", backend.requests[1].retry_reason)

    def test_second_failure_abstains(self) -> None:
        backend = FakeBackend({self.question.id: ["{bad", "{still bad"]})
        result = self.run_pipeline(self.pipeline(backend))
        self.assertTrue(result.abstained)
        self.assertEqual(result.stage, "validation")
        self.assertEqual(result.attempts, 2)
        self.assertEqual(result.retries, 1)
        self.assertEqual(result.validation_ok, False)

    def test_citation_error_triggers_retry(self) -> None:
        backend = FakeBackend(
            {
                self.question.id: [
                    model_json(
                        "Ответ [S1].",
                        [{"text": "совсем другой текст без совпадения", "source_label": "S1"}],
                    ),
                    model_json("Ответ [S1].", [quote(self.chunk1.text, "S1")]),
                ]
            }
        )
        result = self.run_pipeline(self.pipeline(backend))
        self.assertEqual(result.stage, "ok")
        self.assertEqual(result.attempts, 2)
        self.assertIn("no_verified_quotes", backend.requests[1].retry_reason)

    def test_gate_rejection_does_not_call_backend(self) -> None:
        backend = FakeBackend({})
        result = self.run_pipeline(self.pipeline(backend, gate=RejectAllGate("low_score")))
        self.assertTrue(result.abstained)
        self.assertEqual(result.stage, "gate")
        self.assertEqual(result.attempts, 0)
        self.assertEqual(backend.requests, [])

    def test_context_overflow_does_not_call_backend(self) -> None:
        backend = FakeBackend({})
        huge = make_chunk("huge", text="слово " * 3000)
        pipeline = RAGPipeline(
            retriever=StaticRetriever({}, default=[make_retrieved(huge)]),
            context_manager=ContextManager(
                context_size=1024,
                max_output_tokens=256,
                safety_margin=128,
            ),
            backend=backend,
        )
        result = self.run_pipeline(pipeline)
        self.assertTrue(result.abstained)
        self.assertEqual(result.stage, "context_overflow")
        self.assertEqual(result.attempts, 0)
        self.assertEqual(backend.requests, [])

    def test_model_abstention_is_valid_without_retry(self) -> None:
        backend = FakeBackend(
            {
                self.question.id: model_json(
                    "По имеющимся источникам я не знаю ответа на этот вопрос. "
                    "Уточните, пожалуйста, вопрос.",
                    [],
                    abstained=True,
                )
            }
        )
        result = self.run_pipeline(self.pipeline(backend))
        self.assertTrue(result.abstained)
        self.assertEqual(result.stage, "model_abstained")
        self.assertEqual(result.attempts, 1)
        self.assertEqual(result.retries, 0)

    def test_prompt_does_not_contain_evaluation_fields(self) -> None:
        backend = FakeBackend(
            {
                self.question.id: model_json(
                    "Ответ [S1].", [quote(self.chunk1.text, "S1")]
                )
            }
        )
        self.run_pipeline(self.pipeline(backend))
        prompt = backend.requests[0].prompt
        self.assertNotIn(self.question.expected_answer, prompt)
        self.assertNotIn("required_facts", prompt)
        self.assertNotIn("forbidden", prompt)
        self.assertNotIn("expected_source", prompt)


if __name__ == "__main__":
    unittest.main()
