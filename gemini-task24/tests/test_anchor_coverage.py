import unittest

from relevance_gate import anchor_matches, anchor_coverage, evaluate_gate
from tests.fakes import evidence, thresholds


def matched(question, chunk_text):
    coverage, count, total, debug = anchor_coverage(question, [evidence(chunk_text)])
    return coverage, debug


class AnchorCoverageTest(unittest.TestCase):
    def test_false_friend_format(self):
        self.assertFalse(anchor_matches("формат", "формальный"))

    def test_false_friend_server(self):
        self.assertFalse(anchor_matches("сервер", "серверный"))

    def test_false_friend_model(self):
        self.assertFalse(anchor_matches("модель", "модельный"))

    def test_false_friend_class(self):
        self.assertFalse(anchor_matches("класс", "классификация"))

    def test_false_friend_analysis(self):
        self.assertFalse(anchor_matches("анализ", "аналитик"))

    def test_inflected_profile(self):
        self.assertTrue(anchor_matches("профиль", "профиля"))

    def test_inflected_model(self):
        self.assertTrue(anchor_matches("модель", "модели"))

    def test_inflected_memory(self):
        self.assertTrue(anchor_matches("память", "памяти"))

    def test_inflected_server(self):
        self.assertTrue(anchor_matches("сервер", "серверы"))

    def test_short_word_exact_only(self):
        self.assertFalse(anchor_matches("код", "коды"))
        self.assertTrue(anchor_matches("код", "код"))

    def test_number_exact_only(self):
        self.assertFalse(anchor_matches("429", "4290"))
        self.assertTrue(anchor_matches("429", "429"))

    def test_identifier_exact_only(self):
        self.assertFalse(anchor_matches("catalog__search", "catalog_search"))
        self.assertFalse(anchor_matches("2.4.0", "2.4"))
        self.assertTrue(anchor_matches("catalog__search", "catalog__search"))

    def test_weighted_coverage(self):
        coverage, debug = matched(
            "Какие настройки у профиля A?",
            "Профиль A: настройки length, code, style.",
        )
        self.assertGreater(coverage, 0.0)
        self.assertTrue(debug)

    def test_anchor_is_not_proof(self):
        item = evidence("Похожий текст без ответа.", score=0.99)
        decision = evaluate_gate(
            "Какие настройки у профиля A?",
            [item],
            thresholds(cosine=0.8, anchor=0.0, min_chunks=1),
        )
        self.assertTrue(decision.passed)
        from answer_pipeline import run_question
        from llm_client import FakeLLM

        result = run_question(
            question_id="q",
            question="Какие настройки у профиля A?",
            question_set="control",
            evidence=[item],
            llm=FakeLLM({}),
            thresholds=thresholds(cosine=0.8, anchor=0.0, min_chunks=1),
        )
        self.assertTrue(result.envelope.abstained)

    def test_empty_anchors_fail_if_anchor_threshold(self):
        coverage, _, total, _ = anchor_coverage("и в на", [evidence("текст")])
        self.assertEqual(total, 0)
        self.assertEqual(coverage, 0.0)


if __name__ == "__main__":
    unittest.main()
