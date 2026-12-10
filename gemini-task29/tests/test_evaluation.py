from __future__ import annotations

import unittest

import evaluation


FACTS = [
    {"id": "catalog", "all_of": ["catalog"]},
    {"id": "tools", "all_of": ["get_item", "get_note"]},
    {"id": "readonly", "any_of": ["read-only", "read only"]},
]

EVIDENCE = (
    "Сервер catalog реализует инструменты get_item и search и хранит элементы "
    "каталога. Сервер notes поддерживает get_note, search и summarize заметок. "
    "Сервер filesystem — официальный @modelcontextprotocol/server-filesystem@2.4.0 "
    "и работает read-only, включая read_text_file."
)

FULL_FACTS = [
    {"id": "catalog", "all_of": ["catalog"]},
    {"id": "notes", "all_of": ["notes"]},
    {"id": "filesystem", "all_of": ["filesystem"]},
    {"id": "readonly", "any_of": ["read-only", "read only"]},
    {"id": "tools", "all_of": ["get_item", "get_note", "summarize"]},
]


class EvaluationTest(unittest.TestCase):
    def test_normalize(self) -> None:
        self.assertEqual(evaluation.normalize("  Привет\n\nМир  "), "привет мир")

    def test_all_facts_covered(self) -> None:
        answer = (
            "Сервер catalog использует get_item и get_note; "
            "filesystem работает read-only."
        )
        result = evaluation.evaluate_answer(
            answer, required_facts=FACTS, forbidden=("filesystem умеет писать",)
        )
        self.assertTrue(result["is_correct"])
        self.assertEqual(result["required_facts_missing"], [])
        self.assertEqual(result["forbidden_claims"], [])
        self.assertFalse(result["abstained"])

    def test_missing_fact_breaks_correctness(self) -> None:
        result = evaluation.evaluate_answer(
            "catalog умеет get_item и read-only.",
            required_facts=FACTS,
        )
        self.assertFalse(result["is_correct"])
        self.assertEqual(result["required_facts_missing"], ["tools"])

    def test_forbidden_claim(self) -> None:
        answer = "catalog, get_item, get_note, read-only. Filesystem умеет писать."
        result = evaluation.evaluate_answer(
            answer,
            required_facts=FACTS,
            forbidden=("filesystem умеет писать",),
        )
        self.assertFalse(result["is_correct"])
        self.assertEqual(
            result["forbidden_claims"], ["filesystem умеет писать"]
        )

    def test_abstention(self) -> None:
        result = evaluation.evaluate_answer(
            "По имеющемуся контексту ответить нельзя.",
            required_facts=FACTS,
        )
        self.assertTrue(result["abstained"])
        self.assertFalse(result["abstention_correct"])
        self.assertFalse(result["is_correct"])

    def test_abstention_expected(self) -> None:
        result = evaluation.evaluate_answer(
            "Не знаю.",
            required_facts=FACTS,
            expected_abstained=True,
        )
        self.assertTrue(result["abstention_correct"])

    def test_exact_evidence_copy_is_flagged_but_not_wrong(self) -> None:
        result = evaluation.evaluate_answer(
            EVIDENCE,
            required_facts=FULL_FACTS,
            evidence_texts=[EVIDENCE],
        )
        self.assertTrue(result["is_correct"])
        self.assertTrue(result["evidence_copy_suspected"])
        self.assertGreaterEqual(result["evidence_copy_coverage"], 0.99)
        self.assertTrue(result["needs_manual_review"])
        self.assertIn("evidence_copy_suspected", result["manual_review_reasons"])

    def test_partial_evidence_copy_is_flagged(self) -> None:
        answer = EVIDENCE[:260] + " Дополнительно: notes поддерживает get_note."
        result = evaluation.evaluate_answer(
            answer,
            required_facts=FULL_FACTS,
            evidence_texts=[EVIDENCE],
        )
        self.assertTrue(result["evidence_copy_suspected"])
        self.assertGreater(result["evidence_copy_coverage"], 0.0)
        self.assertLess(result["evidence_copy_coverage"], 1.0)

    def test_own_words_answer_is_not_flagged(self) -> None:
        answer = (
            "У агента три сервера: catalog с search и get_item, notes с get_note, "
            "search и summarize, а filesystem — официальный сервер с доступом "
            "read-only."
        )
        result = evaluation.evaluate_answer(
            answer,
            required_facts=FULL_FACTS,
            evidence_texts=[EVIDENCE],
        )
        self.assertTrue(result["is_correct"])
        self.assertFalse(result["evidence_copy_suspected"])
        self.assertLess(result["evidence_copy_coverage"], 0.5)
        self.assertFalse(result["needs_manual_review"])

    def test_missing_fact_without_copy(self) -> None:
        answer = "catalog, notes, get_item, get_note, summarize, read-only."
        result = evaluation.evaluate_answer(
            answer,
            required_facts=FULL_FACTS,
            evidence_texts=[EVIDENCE],
        )
        self.assertFalse(result["is_correct"])
        self.assertIn("filesystem", result["required_facts_missing"])
        self.assertFalse(result["evidence_copy_suspected"])

    def test_forbidden_claim_with_copy(self) -> None:
        result = evaluation.evaluate_answer(
            EVIDENCE + " Дополнительно: filesystem умеет писать.",
            required_facts=FULL_FACTS,
            forbidden=("filesystem умеет писать",),
            evidence_texts=[EVIDENCE],
        )
        self.assertFalse(result["is_correct"])
        self.assertEqual(
            result["forbidden_claims"], ["filesystem умеет писать"]
        )
        self.assertTrue(result["evidence_copy_suspected"])

    def test_manual_review_flag(self) -> None:
        result = evaluation.evaluate_answer(
            "Частично: catalog, get_item, get_note, read-only.",
            required_facts=FACTS,
            manual_review_if=("частично",),
        )
        self.assertEqual(result["manual_review_flags"], ["частично"])


if __name__ == "__main__":
    unittest.main()
