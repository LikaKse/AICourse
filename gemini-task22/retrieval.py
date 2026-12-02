"""Read-only retrieval по active-индексам Дня 21."""

from __future__ import annotations

import re
from collections import OrderedDict
from typing import Protocol

import numpy as np

from models import EvidenceGroup, Question, RetrievalResult, RetrievedChunk
from task21_adapter import SourceChunk, Task21Reader, to_retrieved_chunk


def normalize_text(text: str) -> str:
    return " ".join(text.casefold().split())


def group_matches(text: str, group: EvidenceGroup) -> bool:
    normalized = normalize_text(text)
    if group.all_of and not all(normalize_text(item) in normalized for item in group.all_of):
        return False
    if group.any_of and not any(normalize_text(item) in normalized for item in group.any_of):
        return False
    return True


class Retriever(Protocol):
    def retrieve(self, question: Question, family: str, top_k: int) -> RetrievalResult: ...


class IndexRetriever:
    """Косинусный поиск по полным chunks, без search.py и без записи в БД."""

    def __init__(
        self,
        reader: Task21Reader,
        embedder,
        *,
        raw_top_k: int = 10,
    ) -> None:
        self.reader = reader
        self.embedder = embedder
        self.raw_top_k = raw_top_k
        self._cache: dict[str, tuple] = {}

    def _data(self, family: str):
        if family not in self._cache:
            self._cache[family] = self.reader.load_family(family)
        return self._cache[family]

    def retrieve(self, question: Question, family: str, top_k: int = 5) -> RetrievalResult:
        active, chunks, vectors = self._data(family)
        query = self.embedder.embed_query(question.question)
        scores = vectors @ query
        order = np.argsort(-scores)[: max(self.raw_top_k, top_k)]
        seen: set[tuple[str, int, int]] = set()
        retrieved: list[RetrievedChunk] = []
        for raw_rank, index in enumerate(order, start=1):
            chunk: SourceChunk = chunks[int(index)]
            key = (chunk.source, chunk.char_start, chunk.char_end)
            if key in seen:
                continue
            seen.add(key)
            retrieved.append(
                to_retrieved_chunk(
                    rank=len(retrieved) + 1,
                    score=float(scores[int(index)]),
                    chunk=chunk,
                )
            )
            if len(retrieved) >= top_k:
                break
        result = RetrievalResult(
            question_id=question.id,
            family=family,
            index_id=active.index_id,
            chunks=retrieved,
        )
        self.evaluate_evidence(question, result, top_k)
        return result

    @staticmethod
    def evaluate_evidence(question: Question, result: RetrievalResult, top_k: int) -> None:
        result.document_hit = any(
            chunk.source == question.expected_source for chunk in result.chunks[:top_k]
        )
        if not result.document_hit:
            result.evidence_hit = False
            result.status = "miss"
            return
        group_hits: dict[str, bool] = {}
        rank_complete: int | None = None
        for k in range(1, min(top_k, len(result.chunks)) + 1):
            for group in question.evidence_groups:
                group_hits[group.name] = any(
                    chunk.source == question.expected_source
                    and group_matches(chunk.text, group)
                    for chunk in result.chunks[:k]
                )
            if all(group_hits.get(group.name, False) for group in question.evidence_groups):
                rank_complete = k
                break
        result.evidence_groups = group_hits
        result.evidence_hit = rank_complete is not None and all(
            group_hits.get(group.name, False) for group in question.evidence_groups
        )
        result.rank_complete = rank_complete
        result.status = "hit" if result.evidence_hit else "miss"

    def index_info(self, families: list[str]) -> dict[str, dict]:
        return {
            family: {
                "index_id": active.index_id,
                "build_fingerprint": active.build_fingerprint,
                "chunk_count": active.chunk_count,
            }
            for family, active in ((family, self.reader.active(family)) for family in families)
        }
