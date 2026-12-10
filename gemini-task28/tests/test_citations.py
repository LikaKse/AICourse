from __future__ import annotations

import unittest

from citations import normalize_for_quote, validate_citations, verify_quote
from models import ContextItem
from schema import parse_model_payload
from tests.helpers import make_chunk, model_json


TEXT = (
    "Локальная языковая модель работает на компьютере пользователя "
    "и не требует облачного API."
)


def evidence() -> tuple[ContextItem, ...]:
    chunk = make_chunk("chunk-1", text=TEXT)
    return (ContextItem(label="S1", rank=1, score=0.9, chunk=chunk),)


class CitationTest(unittest.TestCase):
    def test_exact_quote_is_accepted(self) -> None:
        payload = parse_model_payload(
            model_json("Ответ [S1].", [{"text": TEXT, "source_label": "S1"}])
        )
        result = validate_citations(payload, evidence())
        self.assertTrue(result.ok, result.errors)
        self.assertEqual(result.sources[0].chunk_id, "chunk-1")

    def test_whitespace_normalization(self) -> None:
        self.assertEqual(
            normalize_for_quote("  один\n два\tтри  "),
            "один два три",
        )

    def test_paraphrase_is_rejected(self) -> None:
        payload = parse_model_payload(
            model_json(
                "Ответ [S1].",
                [{"text": "Модель работает где-то в облаке.", "source_label": "S1"}],
            )
        )
        result = validate_citations(payload, evidence())
        self.assertFalse(result.ok)
        self.assertIn("no_verified_quotes", result.errors)

    def test_unknown_label_is_rejected(self) -> None:
        payload = parse_model_payload(
            model_json("Ответ [S9].", [{"text": TEXT, "source_label": "S9"}])
        )
        result = validate_citations(payload, evidence())
        self.assertFalse(result.ok)
        self.assertIn("unknown_answer_label:S9", result.errors)

    def test_answer_label_without_quote_is_rejected(self) -> None:
        payload = parse_model_payload(
            model_json(
                "Ответ [S1] [S2].",
                [{"text": TEXT, "source_label": "S1"}],
            )
        )
        result = validate_citations(payload, evidence())
        self.assertIn("unknown_answer_label:S2", result.errors)

    def test_abstained_with_quotes_is_rejected(self) -> None:
        payload = parse_model_payload(
            model_json(
                "Не знаю, уточните вопрос.",
                [{"text": TEXT, "source_label": "S1"}],
                abstained=True,
            )
        )
        result = validate_citations(payload, evidence())
        self.assertFalse(result.ok)
        self.assertIn("abstained_with_quotes", result.errors)

    def test_too_short_quote_is_rejected(self) -> None:
        payload = parse_model_payload(
            model_json("Ответ [S1].", [{"text": "модель", "source_label": "S1"}])
        )
        result = validate_citations(payload, evidence())
        self.assertFalse(result.ok)
        self.assertEqual(result.rejected_quotes[0]["reason"], "too_short")

    def test_duplicate_quote_is_rejected(self) -> None:
        payload = parse_model_payload(
            model_json(
                "Ответ [S1].",
                [
                    {"text": TEXT, "source_label": "S1"},
                    {"text": TEXT, "source_label": "S1"},
                ],
            )
        )
        result = validate_citations(payload, evidence())
        self.assertEqual(len(result.quotes), 1)
        self.assertEqual(result.rejected_quotes[0]["reason"], "duplicate")

    def test_abstention_is_valid_without_quotes(self) -> None:
        payload = parse_model_payload(
            model_json(
                "По имеющимся источникам я не знаю ответа на этот вопрос. "
                "Уточните, пожалуйста, вопрос.",
                [],
                abstained=True,
            )
        )
        result = validate_citations(payload, evidence())
        self.assertTrue(result.ok, result.errors)
        self.assertEqual(result.sources, ())
        self.assertEqual(result.quotes, ())

    def test_verify_quote_reports_not_found(self) -> None:
        verification = verify_quote("другой текст, которого нет в чанке", "S1", evidence()[0])
        self.assertFalse(verification.matched)
        self.assertEqual(verification.reason, "not_found")


if __name__ == "__main__":
    unittest.main()
