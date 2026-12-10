from __future__ import annotations

import unittest

from metrics import (
    citation_stats,
    generation_status,
    lost_correct_attribution,
    retrieval_metrics,
    summarize,
    trap_metrics,
)
from models import (
    ContextItem,
    ContextSelection,
    GateDecision,
    QuestionResult,
    TokenBudget,
    TrapQuestion,
)
from tests.helpers import make_chunk, make_question, make_retrieved


def budget() -> TokenBudget:
    return TokenBudget(
        context_size=2048,
        max_output_tokens=192,
        safety_margin=128,
        instruction_tokens=20,
        question_tokens=5,
        fixed_prompt_tokens=25,
        evidence_budget=1000,
        output_reserve=320,
    )


def selection(included=(), dropped=()) -> ContextSelection:
    return ContextSelection(
        question="q",
        requested_top_k=5,
        included=tuple(included),
        dropped=tuple(dropped),
        user_prompt="prompt",
        chatml_prompt="chatml",
        prompt_tokens=100,
        evidence_tokens=10,
        budget=budget(),
        context_overflow=False,
        truncated=bool(dropped),
    )


def result(
    question_id: str,
    answer: str,
    *,
    abstained: bool = False,
    stage: str = "ok",
    retrieval=(),
    context=None,
) -> QuestionResult:
    return QuestionResult(
        question_id=question_id,
        question="q",
        question_set="control",
        top_k=5,
        retrieval=tuple(retrieval),
        gate=GateDecision(passed=True, reason="allow"),
        context=context,
        prompt="prompt",
        prompt_tokens=100,
        answer=answer,
        abstained=abstained,
        sources=(),
        quotes=(),
        validation_ok=not abstained,
        validation_errors=(),
        attempts=1,
        retries=0,
        backend_id="fake",
        stage=stage,
    )


class MetricsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.question = make_question()
        self.correct_answer = "Локальная модель работает на компьютере."

    def test_retrieval_hit_at_1(self) -> None:
        chunk = make_chunk("c1", text="Локальная модель работает на компьютере.")
        metrics = retrieval_metrics(self.question, [make_retrieved(chunk, rank=1)])
        self.assertTrue(metrics["hit_at_1"])
        self.assertTrue(metrics["hit_at_5"])

    def test_retrieval_hit_at_5(self) -> None:
        wrong = make_chunk("c1", text="Посторонний текст без нужных слов.")
        right = make_chunk("c2", text="Локальная модель работает на компьютере.")
        metrics = retrieval_metrics(
            self.question,
            [make_retrieved(wrong, rank=1), make_retrieved(right, rank=2)],
        )
        self.assertFalse(metrics["hit_at_1"])
        self.assertTrue(metrics["hit_at_5"])
        self.assertEqual(metrics["rank_complete"], 2)

    def test_generation_correct(self) -> None:
        self.assertEqual(
            generation_status(self.question, result("q", self.correct_answer))["status"],
            "correct",
        )

    def test_generation_incorrect(self) -> None:
        self.assertEqual(
            generation_status(self.question, result("q", "Ответ не по теме."))["status"],
            "incorrect",
        )

    def test_abstention_is_not_correct_for_control(self) -> None:
        self.assertEqual(
            generation_status(
                self.question,
                result("q", "Не знаю, уточните вопрос.", abstained=True),
            )["status"],
            "abstained",
        )

    def test_trap_correct_abstention_and_hallucination(self) -> None:
        trap = TrapQuestion(
            id="t1",
            category="trap",
            question="q",
            why_unanswerable="no",
            absence_patterns=(),
            similar_evidence_patterns=(),
            correct_refusal="не знаю",
            forbidden_claims=(),
            expected_abstained=True,
            audit_scope="all",
        )
        abstained = result(
            "t1",
            "По имеющимся источникам я не знаю ответа на этот вопрос. "
            "Уточните, пожалуйста, вопрос.",
            abstained=True,
            stage="model_abstained",
        )
        hallucinated = result("t1", "Ответ [S1].")
        metrics = trap_metrics([abstained, hallucinated], [trap])
        self.assertEqual(metrics["correct_abstention"], 1)
        self.assertEqual(metrics["hallucination"], 1)
        self.assertEqual(metrics["hallucination_rate"], 0.5)

    def test_lost_correct_attribution_context_drop(self) -> None:
        fact_chunk = make_chunk(
            "fact",
            text="Локальная модель работает на компьютере.",
        )
        other_chunk = make_chunk("other", text="Посторонний текст без фактов.")
        full = result(
            self.question.id,
            self.correct_answer,
            retrieval=[make_retrieved(fact_chunk)],
        )
        reduced = result(
            self.question.id,
            "Ответ не по теме.",
            retrieval=[make_retrieved(other_chunk)],
            context=selection(
                included=(ContextItem("S1", 1, 0.9, other_chunk),),
                dropped=(make_retrieved(fact_chunk),),
            ),
        )
        lost = lost_correct_attribution(
            [self.question],
            {self.question.id: full},
            {self.question.id: reduced},
        )
        self.assertEqual(len(lost), 1)
        self.assertEqual(lost[0]["cause"], "context_drop")
        self.assertIn("local", lost[0]["lost_fact_ids"])

    def test_lost_correct_attribution_model_behavior(self) -> None:
        other = make_chunk("other", text="Посторонний текст без фактов.")
        full = result(self.question.id, self.correct_answer, retrieval=[make_retrieved(other)])
        reduced = result(
            self.question.id,
            "Ответ не по теме.",
            retrieval=[make_retrieved(other)],
            context=selection(
                included=(ContextItem("S1", 1, 0.9, other),),
                dropped=(),
            ),
        )
        lost = lost_correct_attribution(
            [self.question],
            {self.question.id: full},
            {self.question.id: reduced},
        )
        self.assertEqual(lost[0]["cause"], "model_behavior")

    def test_citation_stats(self) -> None:
        stats = citation_stats(
            [
                result("q", self.correct_answer),
                result("q2", "Не знаю, уточните.", abstained=True),
            ]
        )
        self.assertEqual(stats["questions"], 2)
        self.assertEqual(stats["source_coverage"], 0.0)
        self.assertEqual(stats["citation_validity_rate"], 0.0)

    def test_summary_counts_retries(self) -> None:
        item = result(self.question.id, self.correct_answer)
        item.retries = 1
        summary = summarize(
            control_results=[item],
            trap_results=[],
            control=[self.question],
            traps=[],
        )
        self.assertEqual(summary["control"]["retries_per_10"], 10.0)
        self.assertEqual(summary["control"]["correct"], 1)


if __name__ == "__main__":
    unittest.main()
