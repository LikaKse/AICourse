import json
import unittest

from answer_schema import SchemaError, is_refusal, parse_model_payload


class SchemaTest(unittest.TestCase):
    def test_valid_payload(self):
        payload = parse_model_payload(json.dumps({
            "answer": "Ответ [S1]",
            "abstained": False,
            "quotes": [{"text": "цитата", "source_label": "S1"}],
        }))
        self.assertFalse(payload.abstained)
        self.assertEqual(payload.quotes[0].source_label, "S1")

    def test_rejects_extra_ids(self):
        with self.assertRaises(SchemaError):
            parse_model_payload(json.dumps({
                "answer": "x [S1]",
                "abstained": False,
                "quotes": [{"text": "q", "source_label": "S1"}],
                "source": "invented.md",
            }))

    def test_rejects_quote_extra_chunk_id(self):
        with self.assertRaises(SchemaError):
            parse_model_payload(json.dumps({
                "answer": "x [S1]",
                "abstained": False,
                "quotes": [{"text": "q", "source_label": "S1", "chunk_id": "fake"}],
            }))

    def test_rejects_missing_quotes(self):
        with self.assertRaises(SchemaError):
            parse_model_payload('{"answer": "x", "abstained": false}')

    def test_rejects_invalid_json(self):
        with self.assertRaises(SchemaError):
            parse_model_payload("not json")

    def test_refusal_requires_request_to_clarify(self):
        self.assertTrue(
            is_refusal("По имеющимся источникам я не знаю ответа. Уточните вопрос.")
        )
        self.assertFalse(is_refusal("Я не знаю."))
        self.assertFalse(
            is_refusal("Я не знаю. Уточните. [S1]")
        )


if __name__ == "__main__":
    unittest.main()
