"""Модели данных Day28 M1."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class SourceChunk:
    """Полный чанк из read-only индекса Day21."""

    chunk_id: str
    document_id: str
    source: str
    title: str
    format: str
    section: str
    section_path: tuple[str, ...]
    chunk_type: str
    text: str
    context_header: str
    char_start: int
    char_end: int
    line_start: int
    line_end: int
    token_count: int
    token_limit: int
    ordinal: int


@dataclass(frozen=True)
class ActiveIndex:
    index_id: str
    family: str
    build_fingerprint: str
    status: str
    chunk_count: int
    document_count: int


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
class TrapQuestion:
    id: str
    category: str
    question: str
    why_unanswerable: str
    absence_patterns: tuple[str, ...]
    similar_evidence_patterns: tuple[str, ...]
    correct_refusal: str
    forbidden_claims: tuple[str, ...]
    expected_abstained: bool
    audit_scope: str


@dataclass(frozen=True)
class DatasetBundle:
    control: tuple[Question, ...]
    traps: tuple[TrapQuestion, ...]
    control_sha256: str
    trap_sha256: str
    control_path: str
    trap_path: str


@dataclass(frozen=True)
class RetrievedChunk:
    rank: int
    score: float
    chunk: SourceChunk


@dataclass(frozen=True)
class ContextItem:
    label: str
    rank: int
    score: float
    chunk: SourceChunk


@dataclass(frozen=True)
class TokenBudget:
    context_size: int
    max_output_tokens: int
    safety_margin: int
    instruction_tokens: int
    question_tokens: int
    fixed_prompt_tokens: int
    evidence_budget: int
    output_reserve: int


@dataclass(frozen=True)
class ContextSelection:
    question: str
    requested_top_k: int
    included: tuple[ContextItem, ...]
    dropped: tuple[RetrievedChunk, ...]
    user_prompt: str
    chatml_prompt: str
    prompt_tokens: int
    evidence_tokens: int
    budget: TokenBudget
    context_overflow: bool
    truncated: bool


@dataclass(frozen=True)
class ModelQuote:
    text: str
    source_label: str


@dataclass(frozen=True)
class ModelPayload:
    answer: str
    abstained: bool
    quotes: tuple[ModelQuote, ...]


@dataclass(frozen=True)
class QuoteVerification:
    matched: bool
    reason: str
    normalized_match_start: int | None
    normalized_match_end: int | None
    quote_sha256: str
    chunk_text_sha256: str


@dataclass(frozen=True)
class VerifiedQuote:
    text: str
    source_label: str
    chunk_id: str
    verification: QuoteVerification


@dataclass(frozen=True)
class SourceRef:
    label: str
    source: str
    section: str
    chunk_id: str
    document_id: str
    line_start: int
    line_end: int
    rank: int
    score: float


@dataclass(frozen=True)
class CitationValidation:
    ok: bool
    errors: tuple[str, ...]
    sources: tuple[SourceRef, ...]
    quotes: tuple[VerifiedQuote, ...]
    rejected_quotes: tuple[dict[str, Any], ...]
    answer_labels: tuple[str, ...]


@dataclass(frozen=True)
class GateDecision:
    passed: bool
    reason: str
    details: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class LLMRequest:
    question_id: str
    prompt: str
    attempt: int
    retry_reason: str = ""
    top_k: int = 5
    context_size: int = 2048


@dataclass(frozen=True)
class LLMResponse:
    text: str
    backend_id: str
    error: str | None = None


@dataclass
class QuestionResult:
    question_id: str
    question: str
    question_set: str
    top_k: int
    retrieval: tuple[RetrievedChunk, ...]
    gate: GateDecision
    context: ContextSelection | None
    prompt: str
    prompt_tokens: int
    answer: str
    abstained: bool
    sources: tuple[SourceRef, ...]
    quotes: tuple[VerifiedQuote, ...]
    validation_ok: bool
    validation_errors: tuple[str, ...]
    attempts: int
    retries: int
    backend_id: str
    stage: str
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "question_id": self.question_id,
            "question": self.question,
            "question_set": self.question_set,
            "top_k": self.top_k,
            "retrieval": [
                {
                    "rank": item.rank,
                    "score": round(float(item.score), 6),
                    "chunk_id": item.chunk.chunk_id,
                    "source": item.chunk.source,
                    "section": item.chunk.section,
                    "line_start": item.chunk.line_start,
                    "line_end": item.chunk.line_end,
                }
                for item in self.retrieval
            ],
            "gate": {
                "passed": self.gate.passed,
                "reason": self.gate.reason,
                "details": self.gate.details,
            },
            "context": None
            if self.context is None
            else {
                "included": [
                    {
                        "label": item.label,
                        "rank": item.rank,
                        "score": round(float(item.score), 6),
                        "chunk_id": item.chunk.chunk_id,
                    }
                    for item in self.context.included
                ],
                "dropped": [
                    {
                        "rank": item.rank,
                        "chunk_id": item.chunk.chunk_id,
                    }
                    for item in self.context.dropped
                ],
                "prompt_tokens": self.context.prompt_tokens,
                "evidence_budget": self.context.budget.evidence_budget,
                "context_overflow": self.context.context_overflow,
                "truncated": self.context.truncated,
            },
            "prompt": self.prompt,
            "prompt_tokens": self.prompt_tokens,
            "answer": self.answer,
            "abstained": self.abstained,
            "sources": [
                {
                    "label": item.label,
                    "source": item.source,
                    "section": item.section,
                    "chunk_id": item.chunk_id,
                    "line_start": item.line_start,
                    "line_end": item.line_end,
                }
                for item in self.sources
            ],
            "quotes": [
                {
                    "text": item.text,
                    "source_label": item.source_label,
                    "chunk_id": item.chunk_id,
                    "matched": item.verification.matched,
                }
                for item in self.quotes
            ],
            "validation_ok": self.validation_ok,
            "validation_errors": list(self.validation_errors),
            "attempts": self.attempts,
            "retries": self.retries,
            "backend_id": self.backend_id,
            "stage": self.stage,
            "error": self.error,
        }
