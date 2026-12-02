"""Модели данных Дня 22."""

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
    required_facts: tuple[FactGroup, ...]
    forbidden: tuple[str, ...] = ()
    manual_review_if: tuple[str, ...] = ()
    retrieval_scope: str = "index"


@dataclass(frozen=True)
class RetrievedChunk:
    rank: int
    score: float
    chunk_id: str
    source: str
    title: str
    section: str
    section_path: tuple[str, ...]
    line_start: int
    line_end: int
    char_start: int
    char_end: int
    text: str
    retrieval_scope: str = "index"


@dataclass
class RetrievalResult:
    question_id: str
    family: str
    index_id: str
    chunks: list[RetrievedChunk]
    document_hit: bool = False
    evidence_hit: bool = False
    rank_complete: int | None = None
    evidence_groups: dict[str, bool] = field(default_factory=dict)
    ambiguous: bool = False
    status: str = "miss"  # hit | miss | ambiguous | not_applicable


@dataclass(frozen=True)
class LLMRequest:
    system_instruction: str
    user_prompt: str
    model: str
    temperature: float
    top_p: float
    max_output_tokens: int
    thinking_level: str
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class LLMResponse:
    text: str
    model: str
    params: dict[str, Any]
    usage: dict[str, Any] = field(default_factory=dict)
    latency_ms: float = 0.0
    error: str | None = None


@dataclass
class GenerationCheck:
    status: str  # correct | incorrect | manual_review | llm_error
    matched_facts: list[str] = field(default_factory=list)
    failed_facts: list[str] = field(default_factory=list)
    forbidden_hits: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


@dataclass
class QuestionResult:
    question_id: str
    question: str
    mode: str
    family: str
    prompt: str
    prompt_sha256: str
    retrieval: RetrievalResult | None
    answer: str
    llm: LLMResponse
    generation: GenerationCheck
    error_category: str
    citation_ok: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "question_id": self.question_id,
            "question": self.question,
            "mode": self.mode,
            "family": self.family,
            "prompt_sha256": self.prompt_sha256,
            "prompt": self.prompt,
            "retrieval": None if self.retrieval is None else {
                "family": self.retrieval.family,
                "index_id": self.retrieval.index_id,
                "status": self.retrieval.status,
                "document_hit": self.retrieval.document_hit,
                "evidence_hit": self.retrieval.evidence_hit,
                "rank_complete": self.retrieval.rank_complete,
                "evidence_groups": self.retrieval.evidence_groups,
                "ambiguous": self.retrieval.ambiguous,
                "chunks": [
                    {
                        "rank": item.rank,
                        "score": item.score,
                        "chunk_id": item.chunk_id,
                        "source": item.source,
                        "title": item.title,
                        "section": item.section,
                        "section_path": list(item.section_path),
                        "line_start": item.line_start,
                        "line_end": item.line_end,
                        "char_start": item.char_start,
                        "char_end": item.char_end,
                        "text": item.text,
                    }
                    for item in self.retrieval.chunks
                ],
            },
            "answer": self.answer,
            "llm": {
                "model": self.llm.model,
                "params": self.llm.params,
                "usage": self.llm.usage,
                "latency_ms": self.llm.latency_ms,
                "error": self.llm.error,
            },
            "generation": {
                "status": self.generation.status,
                "matched_facts": self.generation.matched_facts,
                "failed_facts": self.generation.failed_facts,
                "forbidden_hits": self.generation.forbidden_hits,
                "notes": self.generation.notes,
            },
            "error_category": self.error_category,
            "citation_ok": self.citation_ok,
        }
