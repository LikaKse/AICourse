import unittest

import numpy as np

from models import ActiveIndex, SourceChunk
from vector_retrieval import VectorRetriever


class Reader:
    db_path = "fake"

    def __init__(self, chunks, vectors):
        self.chunks = chunks
        self.vectors = vectors

    def load_family(self, family):
        return (
            ActiveIndex(f"fake-{family}", family, "fp", "ready", len(self.chunks)),
            self.chunks,
            self.vectors,
        )


class Embedder:
    def embed_query(self, text):
        return np.array([1.0, 0.0], dtype=np.float32)


def chunk(chunk_id, start, end):
    return SourceChunk(
        chunk_id=chunk_id,
        document_id="doc",
        source="doc.md",
        title="T",
        section="S",
        section_path=("S",),
        text=chunk_id,
        char_start=start,
        char_end=end,
        line_start=1,
        line_end=1,
        token_count=1,
    )


class CandidateStagesTest(unittest.TestCase):
    def test_raw_unique_same_scoring_with_duplicate_key(self):
        chunks = [
            chunk("a", 0, 10),
            chunk("a-copy", 0, 10),  # same canonical key
            chunk("b", 20, 30),
        ]
        vectors = np.array([[0.9, 0.0], [0.8, 0.0], [0.7, 0.0]], dtype=np.float32)
        retriever = VectorRetriever(Reader(chunks, vectors), Embedder())
        raw, unique = retriever.candidate_stages("q", "fixed", raw_k=3)
        candidates = retriever.candidates("q", "fixed", raw_k=3)
        self.assertEqual(len(raw), 3)
        self.assertEqual(len(unique), 2)
        self.assertEqual(
            [(x.chunk.source, x.chunk.char_start, x.chunk.char_end) for x in unique],
            [(x.chunk.source, x.chunk.char_start, x.chunk.char_end) for x in candidates],
        )
        self.assertEqual([x.vector_rank for x in raw], [1, 2, 3])
        self.assertEqual([x.vector_rank for x in unique], [1, 2])


if __name__ == "__main__":
    unittest.main()
