"""Vector retrieval (strategy A and raw candidate source)."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from models import ActiveIndex, ScoredChunk, SourceChunk
from task21_reader import Task21Reader


@dataclass
class IndexData:
    active: ActiveIndex
    chunks: list[SourceChunk]
    vectors: np.ndarray


class VectorRetriever:
    def __init__(self, reader: Task21Reader, embedder) -> None:
        self.reader = reader
        self.embedder = embedder
        self._cache: dict[str, IndexData] = {}
        self._query_cache: dict[str, np.ndarray] = {}

    def data(self, family: str) -> IndexData:
        if family not in self._cache:
            active, chunks, vectors = self.reader.load_family(family)
            self._cache[family] = IndexData(active, chunks, vectors)
        return self._cache[family]

    def query_vector(self, question: str) -> np.ndarray:
        if question not in self._query_cache:
            self._query_cache[question] = self.embedder.embed_query(question)
        return self._query_cache[question]

    def _ranked_indices(self, question: str, family: str, raw_k: int) -> tuple[IndexData, np.ndarray, np.ndarray]:
        """Единственный scoring/sorting path для candidates() и candidate_stages()."""
        data = self.data(family)
        query_vector = self.query_vector(question)
        scores = data.vectors @ query_vector
        order = np.argsort(-scores)[:raw_k]
        return data, scores, order

    def _dedupe(
        self,
        data: IndexData,
        scores: np.ndarray,
        order: np.ndarray,
    ) -> list[ScoredChunk]:
        seen: set[tuple[str, int, int]] = set()
        result: list[ScoredChunk] = []
        for index in order:
            chunk = data.chunks[int(index)]
            key = (chunk.source, chunk.char_start, chunk.char_end)
            if key in seen:
                continue
            seen.add(key)
            result.append(
                ScoredChunk(
                    chunk=chunk,
                    vector_score=round(float(scores[int(index)]), 6),
                    vector_rank=len(result) + 1,
                    origin="vector",
                    embedding=data.vectors[int(index)],
                )
            )
        return result

    def candidates(self, question: str, family: str, raw_k: int = 20) -> list[ScoredChunk]:
        data, scores, order = self._ranked_indices(question, family, raw_k)
        return self._dedupe(data, scores, order)

    def candidate_stages(
        self,
        question: str,
        family: str,
        raw_k: int = 20,
    ) -> tuple[list[ScoredChunk], list[ScoredChunk]]:
        """Return (raw candidates before dedup, unique candidates after dedup).

        Uses exactly the same scores/order as candidates().
        """
        data, scores, order = self._ranked_indices(question, family, raw_k)
        raw = [
            ScoredChunk(
                chunk=data.chunks[int(index)],
                vector_score=round(float(scores[int(index)]), 6),
                vector_rank=result_index + 1,
                origin="vector",
                embedding=data.vectors[int(index)],
            )
            for result_index, index in enumerate(order)
        ]
        unique = self._dedupe(data, scores, order)
        return raw, unique

    def top_k(self, question: str, family: str, top_k: int = 5, raw_k: int = 20) -> list[ScoredChunk]:
        return self.candidates(question, family, raw_k=raw_k)[:top_k]

    def index_info(self, family: str) -> ActiveIndex:
        return self.data(family).active
