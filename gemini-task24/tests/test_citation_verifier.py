import unittest

from citation_verifier import normalize_for_quote, verify_quote, verify_quotes
from tests.fakes import evidence

TEXT = (
    "Краткосрочная память хранит историю текущего диалога.\n"
    "Рабочая   память хранит контекст текущей задачи."
)
QUOTE = "Рабочая память хранит контекст текущей задачи."


class CitationVerifierTest(unittest.TestCase):
    def test_whitespace_normalization(self):
        item = evidence(TEXT)
        result = verify_quote(quote_text=QUOTE, source_label="S1", evidence=item)
        self.assertTrue(result.matched)
        self.assertEqual(result.coordinate_space, "ws-v1")
        normalized = normalize_for_quote(item.chunk.text)
        self.assertEqual(
            normalized[result.normalized_match_start:result.normalized_match_end],
            normalize_for_quote(QUOTE),
        )

    def test_crlf_and_nbsp(self):
        item = evidence(TEXT.replace("\n", "\r\n").replace(" ", "\u00a0", 1))
        result = verify_quote(quote_text=QUOTE, source_label="S1", evidence=item)
        self.assertTrue(result.matched)

    def test_case_change_fails(self):
        item = evidence(TEXT)
        result = verify_quote(
            quote_text="рабочая память хранит контекст текущей задачи.",
            source_label="S1",
            evidence=item,
        )
        self.assertFalse(result.matched)
        self.assertEqual(result.reason, "not_found")

    def test_punctuation_change_fails(self):
        item = evidence(TEXT)
        result = verify_quote(
            quote_text="Рабочая память хранит контекст, текущей задачи.",
            source_label="S1",
            evidence=item,
        )
        self.assertFalse(result.matched)

    def test_typo_fails(self):
        item = evidence(TEXT)
        result = verify_quote(
            quote_text="Рабочая память хранит контекс текущей задачи.",
            source_label="S1",
            evidence=item,
        )
        self.assertFalse(result.matched)

    def test_too_short(self):
        item = evidence(TEXT)
        result = verify_quote(quote_text="Рабочая", source_label="S1", evidence=item)
        self.assertFalse(result.matched)
        self.assertEqual(result.reason, "too_short")

    def test_unknown_label(self):
        verified, rejected = verify_quotes(
            quotes=[{"text": QUOTE, "source_label": "S9"}],
            evidence=[evidence(TEXT)],
        )
        self.assertEqual(verified, [])
        self.assertEqual(rejected[0]["reason"], "unknown_source_label")

    def test_duplicate_rejected(self):
        item = evidence(TEXT)
        verified, rejected = verify_quotes(
            quotes=[
                {"text": QUOTE, "source_label": "S1"},
                {"text": QUOTE, "source_label": "S1"},
            ],
            evidence=[item],
        )
        self.assertEqual(len(verified), 1)
        self.assertEqual(rejected[0]["reason"], "duplicate")

    def test_no_ambiguous_match_fields(self):
        item = evidence(TEXT)
        result = verify_quote(quote_text=QUOTE, source_label="S1", evidence=item)
        payload = result.to_dict()
        self.assertIn("normalized_match_start", payload)
        self.assertIn("normalized_match_end", payload)
        self.assertNotIn("match_start", payload)
        self.assertNotIn("match_end", payload)

    def test_quote_spanning_chunks_fails(self):
        first = evidence("Краткосрочная память хранит историю текущего диалога.", rank=1)
        second = evidence("Рабочая память хранит контекст текущей задачи.", rank=2)
        verified, rejected = verify_quotes(
            quotes=[{"text": QUOTE, "source_label": "S1"}],
            evidence=[first, second],
        )
        self.assertEqual(verified, [])
        self.assertFalse(rejected[0]["text"] == "")


if __name__ == "__main__":
    unittest.main()
