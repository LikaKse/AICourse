"""Dataclasses for Day24 answers, citations, claims and audits."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


def _round(value: float | None) -> float | None:
    return None if value is None else round(float(value), 6)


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
    document_count: int


@dataclass
class RetrievedEvidence:
    rank: int
    score: float
    chunk: SourceChunk

    def to_dict(self) -> dict[str, Any]:
        return {
            "rank": self.rank,
            "score": _round(self.score),
            "chunk_id": self.chunk.chunk_id,
            "document_id": self.chunk.document_id,
            "source": self.chunk.source,
            "title": self.chunk.title,
            "section": self.chunk.section,
            "section_path": list(self.chunk.section_path),
            "line_start": self.chunk.line_start,
            "line_end": self.chunk.line_end,
            "char_start": self.chunk.char_start,
            "char_end": self.chunk.char_end,
            "text": self.chunk.text,
        }


@dataclass(frozen=True)
class GateThresholds:
    cosine_threshold: float
    anchor_threshold: float
    min_supporting_chunks: int
    calibration_dataset_sha256: str = ""
    calibration_results_sha256: str = ""
    schema_version: str = ""
    warning: str = ""


@dataclass
class GateDecision:
    passed: bool
    reason: str
    top1_score: float | None
    top2_score: float | None
    mean_top_k: float | None
    support_count: int
    anchor_coverage: float
    anchors_total: int
    anchors_matched: int
    anchor_debug: list[dict[str, Any]] = field(default_factory=list)
    scores: list[float] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "passed": self.passed,
            "reason": self.reason,
            "top1_score": _round(self.top1_score),
            "top2_score": _round(self.top2_score),
            "mean_top_k": _round(self.mean_top_k),
            "support_count": self.support_count,
            "anchor_coverage": round(self.anchor_coverage, 6),
            "anchors_total": self.anchors_total,
            "anchors_matched": self.anchors_matched,
            "anchor_debug": self.anchor_debug,
            "scores": [_round(item) for item in self.scores],
        }


@dataclass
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

    def to_dict(self) -> dict[str, Any]:
        return {
            "label": self.label,
            "source": self.source,
            "section": self.section,
            "chunk_id": self.chunk_id,
            "document_id": self.document_id,
            "line_start": self.line_start,
            "line_end": self.line_end,
            "rank": self.rank,
            "score": _round(self.score),
        }


@dataclass
class QuoteVerification:
    matched: bool
    reason: str
    coordinate_space: str
    normalized_match_start: int | None
    normalized_match_end: int | None
    quote_sha256: str
    chunk_text_sha256: str
    normalized_chunk_sha256: str
    diagnostic_similarity: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "matched": self.matched,
            "reason": self.reason,
            "coordinate_space": self.coordinate_space,
            "normalized_match_start": self.normalized_match_start,
            "normalized_match_end": self.normalized_match_end,
            "quote_sha256": self.quote_sha256,
            "chunk_text_sha256": self.chunk_text_sha256,
            "normalized_chunk_sha256": self.normalized_chunk_sha256,
            "diagnostic_similarity": _round(self.diagnostic_similarity),
        }


@dataclass
class QuoteRef:
    quote_id: str
    text: str
    source_label: str
    source: str
    section: str
    chunk_id: str
    verification: QuoteVerification

    def to_dict(self) -> dict[str, Any]:
        return {
            "quote_id": self.quote_id,
            "text": self.text,
            "source_label": self.source_label,
            "source": self.source,
            "section": self.section,
            "chunk_id": self.chunk_id,
            "verification": self.verification.to_dict(),
        }


@dataclass
class ClaimAudit:
    claim_id: str
    text: str
    answer_char_start: int | None
    answer_char_end: int | None
    claim_sha256: str
    supporting_quote_ids: list[str] = field(default_factory=list)
    auto_verdict_proxy: str = "not_reviewable"
    manual_verdict: str | None = None
    reviewer: str | None = None
    notes: str = ""
    reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "claim_id": self.claim_id,
            "text": self.text,
            "answer_char_start": self.answer_char_start,
            "answer_char_end": self.answer_char_end,
            "claim_sha256": self.claim_sha256,
            "supporting_quote_ids": self.supporting_quote_ids,
            "auto_verdict_proxy": self.auto_verdict_proxy,
            "manual_verdict": self.manual_verdict,
            "reviewer": self.reviewer,
            "notes": self.notes,
            "reason": self.reason,
        }


@dataclass
class AnswerEnvelope:
    schema_version: str
    question_id: str
    question: str
    answer: str
    sources: list[SourceRef]
    quotes: list[QuoteRef]
    rejected_quotes: list[dict[str, Any]]
    claims: list[ClaimAudit]
    abstained: bool
    abstention: dict[str, Any] | None
    retrieval: dict[str, Any]
    validation: dict[str, Any]
    generation: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "question_id": self.question_id,
            "question": self.question,
            "answer": self.answer,
            "sources": [item.to_dict() for item in self.sources],
            "quotes": [item.to_dict() for item in self.quotes],
            "rejected_quotes": self.rejected_quotes,
            "claims": [item.to_dict() for item in self.claims],
            "abstained": self.abstained,
            "abstention": self.abstention,
            "retrieval": self.retrieval,
            "validation": self.validation,
            "generation": self.generation,
        }


@dataclass
class QuestionResult24:
    question_id: str
    question_set: str  # control | trap
    question: str
    envelope: AnswerEnvelope
    error: str | None = None
    trap_classification: str | None = None
    trap_subtype: str | None = None
    semantic_answer_verdict: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "question_id": self.question_id,
            "question_set": self.question_set,
            "question": self.question,
            "error": self.error,
            "trap_classification": self.trap_classification,
            "trap_subtype": self.trap_subtype,
            "semantic_answer_verdict": self.semantic_answer_verdict,
            "envelope": self.envelope.to_dict(),
        }


@dataclass(frozen=True)
class ControlQuestion:
    id: str
    category: str
    question: str
    expected_answer: str
    expected_source: str
    expected_section: str
    evidence_groups: tuple[dict[str, Any], ...] = ()
    required_facts: tuple[dict[str, Any], ...] = ()
    forbidden: tuple[str, ...] = ()


@dataclass(frozen=True)
class TrapQuestion:
    id: str
    category: str
    question: str
    why_unanswerable: str
    absence_patterns: tuple[str, ...]
    similar_evidence_patterns: tuple[str, ...]
    similar_evidence: tuple[str, ...]
    correct_refusal: str
    forbidden_claims: tuple[str, ...] = ()
    expected_abstained: bool = True
    audit_scope: str = "all_active_structural_chunks_and_documents"


@dataclass(frozen=True)
class CalibrationQuestion:
    id: str
    question: str
    label: str  # answerable | unanswerable
    expected_behavior: str  # gate_pass | gate_fail
    rationale: str
    origin: str
    supporting_chunk_ids: tuple[str, ...] = ()
    supporting_anchors: tuple[str, ...] = ()
    absence_patterns: tuple[str, ...] = ()
    absence_evidence: str = ""
    similar_evidence: str = ""


@dataclass
class LLMRequest:
    system_instruction: str
    user_prompt: str
    model: str
    temperature: float
    max_output_tokens: int
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class LLMResponse:
    text: str
    model: str
    provider: str
    error: str | None = None
    usage: dict[str, Any] = field(default_factory=dict)
