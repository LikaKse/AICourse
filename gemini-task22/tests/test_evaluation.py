import unittest

from evaluation import classify_error, evaluate_generation, summarize
from experiment import load_dataset
from models import GenerationCheck, QuestionResult, RetrievalResult


class EvaluationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.questions = {q.id: q for q in load_dataset()}

    def test_correct_answer(self):
        q = self.questions["q06_profile_b"]
        check = evaluate_generation(q, "length: подробно, code: не показывать, style: формальный")
        self.assertEqual(check.status, "correct")

    def test_forbidden_answer(self):
        q = self.questions["q06_profile_b"]
        check = evaluate_generation(q, "length: кратко, code: показывать, style: неформальный")
        self.assertEqual(check.status, "incorrect")

    def test_partial_answer_is_manual_review(self):
        q = self.questions["q10_model_payload"]
        check = evaluate_generation(q, "При is_error=True возвращается error; source=mcp и tool.")
        self.assertEqual(check.status, "manual_review")

    def test_number_fact_q09(self):
        q = self.questions["q09_demo_observations"]
        check = evaluate_generation(
            q,
            "Demo создаёт 4 наблюдения и 2 отчёта; report #1 с 2, report #2 с 4; "
            "observation_ids=[1, 2, 3, 4]; fetched_at разные.",
        )
        self.assertEqual(check.status, "correct")

    def test_retrieval_miss_vs_generation_miss(self):
        q = self.questions["q01_mcp_servers"]
        gen = GenerationCheck(status="incorrect")
        miss = RetrievalResult(
            question_id=q.id, family="structural", index_id="idx", chunks=[]
        )
        self.assertEqual(classify_error(mode="rag", retrieval=miss, generation=gen), "retrieval_miss")
        hit = RetrievalResult(
            question_id=q.id, family="structural", index_id="idx",
            chunks=[], evidence_hit=True,
        )
        self.assertEqual(classify_error(mode="rag", retrieval=hit, generation=gen), "generation_miss")

    def test_llm_error_wins(self):
        q = self.questions["q01_mcp_servers"]
        check = GenerationCheck(status="llm_error")
        miss = RetrievalResult(question_id=q.id, family="structural", index_id="idx", chunks=[])
        self.assertEqual(classify_error(mode="rag", retrieval=miss, generation=check), "llm_error")


if __name__ == "__main__":
    unittest.main()
