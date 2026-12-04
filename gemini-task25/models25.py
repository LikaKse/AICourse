"""Модели данных мини-чата Day25."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class ChatMessage:
    role: str  # user | assistant
    text: str
    message_no: int

    def to_dict(self) -> dict[str, Any]:
        return {"role": self.role, "text": self.text, "message_no": self.message_no}


@dataclass(frozen=True)
class TaskMemorySnapshot:
    goal: str | None = None
    constraints: tuple[str, ...] = ()
    clarifications: tuple[dict[str, Any], ...] = ()
    status: str = "planning"
    rendered: str = ""
    revision: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "goal": self.goal,
            "constraints": list(self.constraints),
            "clarifications": list(self.clarifications),
            "status": self.status,
            "rendered": self.rendered,
            "revision": self.revision,
        }


@dataclass(frozen=True)
class RewrittenQuery:
    original: str
    search_query: str
    mode: str  # standalone | contextual | unresolved
    reason: str
    topic_terms: tuple[str, ...] = ()
    added_terms: tuple[str, ...] = ()
    history_turns_used: int = 0
    confidence: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "original": self.original,
            "search_query": self.search_query,
            "mode": self.mode,
            "reason": self.reason,
            "topic_terms": list(self.topic_terms),
            "added_terms": list(self.added_terms),
            "history_turns_used": self.history_turns_used,
            "confidence": self.confidence,
        }


@dataclass
class ChatTurn:
    question: str
    answer: str
    sources: list[dict[str, Any]] = field(default_factory=list)
    quotes: list[dict[str, Any]] = field(default_factory=list)
    rejected_quotes: list[dict[str, Any]] = field(default_factory=list)
    claims: list[dict[str, Any]] = field(default_factory=list)
    abstained: bool = False
    abstention_reason: str | None = None
    rewritten: RewrittenQuery | None = None
    retrieval_id: str | None = None
    gate: dict[str, Any] = field(default_factory=dict)
    memory: TaskMemorySnapshot | None = None
    error: str | None = None
    validation: dict[str, Any] = field(default_factory=dict)

    @property
    def unsupported_quote_count(self) -> int:
        return len(self.rejected_quotes)

    def to_dict(self) -> dict[str, Any]:
        return {
            "question": self.question,
            "answer": self.answer,
            "sources": self.sources,
            "quotes": self.quotes,
            "rejected_quotes": self.rejected_quotes,
            "claims": self.claims,
            "abstained": self.abstained,
            "abstention_reason": self.abstention_reason,
            "rewritten": self.rewritten.to_dict() if self.rewritten else None,
            "retrieval_id": self.retrieval_id,
            "gate": self.gate,
            "memory": self.memory.to_dict() if self.memory else None,
            "error": self.error,
            "validation": self.validation,
        }
