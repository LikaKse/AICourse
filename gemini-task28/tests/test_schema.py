from __future__ import annotations

import unittest

from schema import (
    MODEL_JSON_SCHEMA,
    SchemaError,
    extract_labels,
    is_refusal,
    parse_model_payload,
)
from tests.helpers import model_json


class SchemaTest(unittest.TestCase):
    def test_valid_payload(self) -> None:
        payload = parse_model_payload(
            model_json("Ответ [S1].", [{"text": "цитата", "source_label": "S1"}])
        )
        self.assertFalse(payload.abstained)
        self.assertEqual(payload.quotes[0].source_label, "S1")

    def test_extra_keys_rejected(self) -> None:
        with self.assertRaises(SchemaError):
            parse_model_payload(
                '{"answer":"x","abstained":false,"quotes":[],"extra":1}'
            )

    def test_missing_keys_rejected(self) -> None:
        with self.assertRaises(SchemaError):
            parse_model_payload('{"answer":"x","quotes":[]}')

    def test_bad_label_rejected(self) -> None:
        with self.assertRaises(SchemaError):
            parse_model_payload(
                '{"answer":"x [S0]","abstained":false,'
                '"quotes":[{"text":"цитата","source_label":"S0"}]}'
            )

    def test_markdown_fence_rejected(self) -> None:
        with self.assertRaises(SchemaError):
            parse_model_payload('```json\n{"answer":"x","abstained":false,"quotes":[]}\n```')

    def test_extract_labels_deduplicates(self) -> None:
        self.assertEqual(extract_labels("[S1] [S2] [S1]"), ("S1", "S2"))

    def test_refusal(self) -> None:
        self.assertTrue(
            is_refusal(
                "По имеющимся источникам я не знаю ответа на этот вопрос. "
                "Уточните, пожалуйста, вопрос."
            )
        )
        self.assertFalse(is_refusal("Ответ [S1]."))

    def test_schema_constant_is_strict(self) -> None:
        self.assertFalse(MODEL_JSON_SCHEMA["additionalProperties"])
        self.assertEqual(
            set(MODEL_JSON_SCHEMA["required"]),
            {"answer", "abstained", "quotes"},
        )


if __name__ == "__main__":
    unittest.main()
