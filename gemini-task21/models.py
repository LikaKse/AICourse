"""Модели данных Дня 21."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def stable_hash(payload: Any) -> str:
    data = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Span:
    span_id: str
    kind: str
    start: int
    end: int
    anchor_start: int
    anchor_end: int
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def length(self) -> int:
        return max(0, self.end - self.start)


@dataclass
class Block:
    block_id: str
    kind: str
    text: str
    char_start: int
    char_end: int
    line_start: int
    line_end: int
    section_path: tuple[str, ...]
    heading_level: int = 0
    parent_id: str = ""
    atomic: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class DocumentStructure:
    blocks: list[Block]
    headings: list[Span]
    sentences: list[Span]
    functions: list[Span]
    tables: list[Span]
    lists: list[Span]
    code: list[Span]
    line_starts: list[int]

    def nearest_heading(self, position: int) -> tuple[tuple[str, ...], str]:
        path: tuple[str, ...] = ()
        title = ""
        for heading in self.headings:
            if heading.start <= position:
                path = tuple(heading.metadata.get("path", []))
                title = heading.metadata.get("title", "")
            else:
                break
        return path, title


@dataclass
class Document:
    document_id: str
    source: str
    corpus_path: str
    title: str
    format: str
    text: str
    raw_text: str
    sha256: str
    char_count: int
    word_count: int
    nonblank_lines: int
    structure: DocumentStructure | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def section(self) -> str:
        return self.title


@dataclass
class Chunk:
    chunk_id: str
    document_id: str
    strategy: str
    ordinal: int
    text: str
    context_header: str
    section: str
    section_path: tuple[str, ...]
    chunk_type: str
    char_start: int
    char_end: int
    line_start: int
    line_end: int
    token_count: int = 0
    token_limit: int = 0
    token_method: str = "e5_tokenizer_add_special_tokens_v1"
    overlap_prev: int = 0
    is_continuation: bool = False
    forced_split: bool = False
    split_reason: str = ""
    parent_block_id: str = ""
    parent_chunk_id: str = ""
    token_limit_adjusted: bool = False
    embedding_text_sha256: str = ""
    embedding_dim: int = 0
    embedding_norm: float = 0.0
    embedding: bytes | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def size_chars(self) -> int:
        return len(self.text)

    @property
    def size_words(self) -> int:
        return len(self.text.split())


@dataclass(frozen=True)
class ChunkRecord:
    index_id: str
    chunk_id: str
    strategy: str
    source: str
    title: str
    format: str
    document_id: str
    ordinal: int
    section: str
    section_path: tuple[str, ...]
    chunk_type: str
    text: str
    context_header: str
    char_start: int
    char_end: int
    line_start: int
    line_end: int
    size_chars: int
    size_words: int
    size_tokens: int
    token_count: int
    token_limit: int
    overlap_prev: int
    is_continuation: bool
    forced_split: bool
    split_reason: str
    parent_block_id: str
    parent_chunk_id: str
    token_limit_adjusted: bool
    embedding_dim: int
    embedding_norm: float
    metadata: dict[str, Any]


@dataclass(frozen=True)
class IndexConfig:
    index_family: str
    chunk_size: int
    chunk_overlap: int
    structural_min_chars: int
    structural_max_chars: int
    structural_overlap: int
    token_budget: int
    model_name: str
    model_revision: str
    tokenizer_name: str
    tokenizer_revision: str
    embedding_dim: int
    normalize: bool = True
    embedding_backend: str = "manual_e5_mean_pool"
    algorithm_version: str = "day21-v1"
    schema_version: str = "1"

    @property
    def strategy(self) -> str:
        return self.index_family

    def config_dict(self) -> dict[str, Any]:
        return {
            "index_family": self.index_family,
            "chunk_size": self.chunk_size,
            "chunk_overlap": self.chunk_overlap,
            "structural_min_chars": self.structural_min_chars,
            "structural_max_chars": self.structural_max_chars,
            "structural_overlap": self.structural_overlap,
            "token_budget": self.token_budget,
            "model_name": self.model_name,
            "model_revision": self.model_revision,
            "tokenizer_name": self.tokenizer_name,
            "tokenizer_revision": self.tokenizer_revision,
            "embedding_dim": self.embedding_dim,
            "normalize": self.normalize,
            "embedding_backend": self.embedding_backend,
            "algorithm_version": self.algorithm_version,
            "schema_version": self.schema_version,
        }

    def config_hash(self) -> str:
        return stable_hash(self.config_dict())

    def build_fingerprint(self, corpus_hash: str) -> str:
        return stable_hash({**self.config_dict(), "corpus_hash": corpus_hash})


@dataclass
class IndexBuild:
    index_id: str
    index_family: str
    build_fingerprint: str
    status: str
    document_count: int
    chunk_count: int
    created_at: str
    activated_at: str | None = None


@dataclass(frozen=True)
class Violation:
    index_id: str
    chunk_id: str
    violation_type: str
    severity: str
    boundary_offset: int | None
    detail: dict[str, Any]
