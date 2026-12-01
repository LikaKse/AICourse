import unittest

import numpy as np

from chunking import FixedChunker
from embeddings import validate_vectors
from tests.fakes import CharTokenizer, FakeEmbedder, FakeTokenizer, make_document
from token_budget import TokenBudget


class TokenBudgetTest(unittest.TestCase):
    def test_embedding_text_includes_prefix_and_header(self):
        document = make_document("hello world")
        chunk = FixedChunker(100, 0).chunk(document)[0]
        chunk.context_header = "Section: Test"
        budget = TokenBudget(FakeTokenizer(), budget=508, max_chars=1000)
        text = budget.embedding_text(chunk)
        self.assertTrue(text.startswith("passage: "))
        self.assertIn("Section: Test", text)
        self.assertIn("hello world", text)
        self.assertEqual(budget.count(text), 7)  # 5 слов + 2 специальных токена

    def test_overflow_is_split_and_parent_preserved(self):
        document = make_document(" ".join(["word"] * 700) + ".")
        chunk = FixedChunker(5000, 0).chunk(document)[0]
        chunk.context_header = "Header"
        budget = TokenBudget(FakeTokenizer(), budget=508, max_chars=1000)
        chunks = budget.apply([chunk], {document.document_id: document})
        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(item.token_count <= 508 for item in chunks))
        self.assertTrue(all(item.size_chars <= 1000 for item in chunks))
        self.assertTrue(any(item.token_limit_adjusted for item in chunks))
        self.assertTrue(any(item.parent_chunk_id for item in chunks))
        self.assertTrue(any(item.split_reason.startswith("token_limit") for item in chunks))
        self.assertTrue(all(item.char_start < item.char_end for item in chunks))

    def test_no_spaces_terminates_and_respects_508(self):
        document = make_document("x" * 3000)
        chunk = FixedChunker(5000, 0).chunk(document)[0]
        chunk.context_header = "Header"
        budget = TokenBudget(CharTokenizer(), budget=508, max_chars=1000)
        chunks = budget.apply([chunk], {document.document_id: document})
        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(item.token_count <= 508 for item in chunks))
        self.assertTrue(all(item.size_chars <= 1000 for item in chunks))
        self.assertEqual("".join(item.text for item in chunks), document.text)

    def test_final_over_budget_is_rejected(self):
        class BadBudget(TokenBudget):
            def _split_range(self, document, chunk, start, end):
                return [(start, end, "")]

        document = make_document("x" * 600)
        chunk = FixedChunker(5000, 0).chunk(document)[0]
        with self.assertRaises(Exception):
            BadBudget(CharTokenizer(), budget=508, max_chars=1000).apply(
                [chunk], {document.document_id: document}
            )

    def test_no_overflow_keeps_single_chunk(self):
        document = make_document("short text")
        chunk = FixedChunker(100, 0).chunk(document)[0]
        budget = TokenBudget(FakeTokenizer(), budget=508, max_chars=1000)
        chunks = budget.apply([chunk], {document.document_id: document})
        self.assertEqual(len(chunks), 1)
        self.assertFalse(chunks[0].token_limit_adjusted)


class EmbeddingValidationTest(unittest.TestCase):
    def test_fake_vectors_are_valid(self):
        embedder = FakeEmbedder()
        vectors = embedder.embed_texts(["one", "two"])
        validate_vectors(vectors, expected_dim=384)

    def test_zero_and_nan_rejected(self):
        with self.assertRaises(Exception):
            validate_vectors(np.zeros((1, 384), dtype=np.float32), expected_dim=384)
        bad = np.ones((1, 384), dtype=np.float32)
        bad[0, 0] = np.nan
        with self.assertRaises(Exception):
            validate_vectors(bad, expected_dim=384)


if __name__ == "__main__":
    unittest.main()
