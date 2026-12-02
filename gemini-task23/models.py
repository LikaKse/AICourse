"""Модели данных Дня 23."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class EvidenceGroup:
    name: str
    all_of: tuple[str, ...] = ()
    any_of: tuple[str, ...] = ()


@dataclass(frozen=True)
class FactGroup:
    id: str
    all_of: tuple[str, ...] = ()
    any_of: tuple[str, ...] = ()


@dataclass(frozen=True)
class Question:
    id: str
    category: str
    question: str
    expected_answer: str
    expected_source: str
    expected_section: str
    evidence_groups: tuple[EvidenceGroup, ...]
    required_facts: tuple[FactGroup, ...] = ()
    forbidden: tuple[str, ...] = ()
    retrieval_scope: str = "index"


@dataclass(frozen=True)
class SourceChunk:
    chunk_id: str
    document_id: str
    source: str
    title: str
    section: str
    section_path: tuple[str, ...]
    text: str
    char_start: int
    char_end: int
    line_start: int
    line_end: int
    token_count: int


@dataclass(frozen=True)
class ActiveIndex:
    index_id: str
    family: str
    build_fingerprint: str
    status: str
    chunk_count: int


@dataclass
class ScoredChunk:
    chunk: SourceChunk
    vector_score: float | None = None
    vector_rank: int | None = None
    lexical_score: float | None = None
    lexical_rank: int | None = None
    exact_coverage: float = 0.0
    exact_hits: int = 0
    rrf_score: float | None = None
    mmr_score: float | None = None
    final_rank: int | None = None
    origin: str = ""
    decision: str = ""
    reason: str = ""
    embedding: object | None = None

    @property
    def key(self) -> tuple[str, int, int]:
        return (self.chunk.source, self.chunk.char_start, self.chunk.char_end)


@dataclass
class CandidateAudit:
    key: tuple[str, int, int]
    chunk_ids: list[str]
    source: str
    section: str
    char_start: int
    char_end: int
    vector_rank: int | None = None
    lexical_rank: int | None = None
    final_rank: int | None = None
    vector_score: float | None = None
    bm25_score: float | None = None
    rrf_score: float | None = None
    mmr_score: float | None = None
    origin: str = ""
    exact_coverage: float = 0.0
    exact_hits: int = 0
    evidence_groups_covered: list[str] = field(default_factory=list)
    relevance: str = "irrelevant"
    decision: str = "excluded"
    reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": list(self.key),
            "chunk_ids": self.chunk_ids,
            "source": self.source,
            "section": self.section,
            "char_start": self.char_start,
            "char_end": self.char_end,
            "vector_rank": self.vector_rank,
            "lexical_rank": self.lexical_rank,
            "final_rank": self.final_rank,
            "vector_score": _round(self.vector_score),
            "bm25_score": _round(self.bm25_score),
            "rrf_score": _round(self.rrf_score),
            "mmr_score": _round(self.mmr_score),
            "origin": self.origin,
            "exact_coverage": round(self.exact_coverage, 6),
            "exact_hits": self.exact_hits,
            "evidence_groups_covered": self.evidence_groups_covered,
            "relevance": self.relevance,
            "decision": self.decision,
            "reason": self.reason,
        }


def _round(value: float | None) -> float | None:
    return None if value is None else round(float(value), 6)


@dataclass
class RetrievalOutcome:
    question_id: str
    family: str
    strategy: str
    index_id: str
    original_query: str
    rewritten_query: str | None
    candidates: list[ScoredChunk]
    final: list[ScoredChunk]
    audit: list[CandidateAudit]
    evidence_hit: bool = False
    rank_complete: int | None = None
    partial_coverage: float = 0.0
    covered_groups: list[str] = field(default_factory=list)
    relevant_count: int = 0
    partially_relevant_count: int = 0
    other_source_evidence_count: int = 0
    irrelevant_count: int = 0
    candidates_before: int = 0
    candidates_after: int = 0
    status: str = "miss"
    comparison_to_a: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "question_id": self.question_id,
            "family": self.family,
            "strategy": self.strategy,
            "index_id": self.index_id,
            "original_query": self.original_query,
            "rewritten_query": self.rewritten_query,
            "candidates_before": self.candidates_before,
            "candidates_after": self.candidates_after,
            "final": [candidate_to_dict(chunk) for chunk in self.final],
            "audit": [item.to_dict() for item in self.audit],
            "evidence": {
                "evidence_hit": self.evidence_hit,
                "rank_complete": self.rank_complete,
                "partial_coverage": round(self.partial_coverage, 6),
                "covered_groups": self.covered_groups,
            },
            "relevance": {
                "relevant": self.relevant_count,
                "partially_relevant": self.partially_relevant_count,
                "other_source_evidence": self.other_source_evidence_count,
                "irrelevant": self.irrelevant_count,
            },
            "status": self.status,
            "comparison_to_a": self.comparison_to_a,
        }


def candidate_to_dict(item: ScoredChunk) -> dict[str, Any]:
    return {
        "chunk_id": item.chunk.chunk_id,
        "source": item.chunk.source,
        "section": item.chunk.section,
        "char_start": item.chunk.char_start,
        "char_end": item.chunk.char_end,
        "line_start": item.chunk.line_start,
        "line_end": item.chunk.line_end,
        "text": item.chunk.text,
        "vector_score": _round(item.vector_score),
        "vector_rank": item.vector_rank,
        "lexical_score": _round(item.lexical_score),
        "lexical_rank": item.lexical_rank,
        "rrf_score": _round(item.rrf_score),
        "mmr_score": _round(item.mmr_score),
        "final_rank": item.final_rank,
        "origin": item.origin,
        "exact_coverage": round(item.exact_coverage, 6),
        "exact_hits": item.exact_hits,
    }


@dataclass(frozen=True)
class RewriteResult:
    original: str
    rewritten: str
    provider: str
    rules: tuple[str, ...] = ()
    model: str = ""
    error: str | None = None
