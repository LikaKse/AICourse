"""Vector retrieval over read-only Day21 structural index."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from models import ActiveIndex, RetrievedEvidence, SourceChunk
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
            vector = np.asarray(self.embedder.embed_query(question), dtype=np.float32)
            if not np.isfinite(vector).all():
                raise ValueError("query embedding содержит NaN/Inf")
            self._query_cache[question] = vector
        return self._query_cache[question]

    def retrieve(
        self,
        question: str,
        family: str,
        *,
        raw_k: int = 20,
        top_k: int = 5,
    ) -> list[RetrievedEvidence]:
        if raw_k <= 0 or top_k <= 0:
            raise ValueError("raw_k и top_k должны быть > 0")
        data = self.data(family)
        query = self.query_vector(question)
        scores = data.vectors @ query
        order = np.argsort(-scores)[:raw_k]
        seen: set[tuple[str, int, int]] = set()
        result: list[RetrievedEvidence] = []
        for index in order:
            chunk = data.chunks[int(index)]
            key = (chunk.source, chunk.char_start, chunk.char_end)
            if key in seen:
                continue
            seen.add(key)
            score = float(scores[int(index)])
            if not np.isfinite(score):
                continue
            result.append(
                RetrievedEvidence(rank=len(result) + 1, score=score, chunk=chunk)
            )
            if len(result) >= top_k:
                break
        return result

    def index_info(self, family: str) -> ActiveIndex:
        return self.data(family).active
