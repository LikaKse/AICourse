"""Тестовые фейки: только для offline-тестов."""

from __future__ import annotations

import hashlib
from pathlib import Path

import numpy as np

from models import ChunkRecord, Document
from normalize import normalize_text
from structure import parse_document


class FakeTokenizer:
    """Простой детерминированный счётчик: слова + 2 специальных токена."""

    def count_tokens(self, text: str) -> int:
        return len(text.split()) + 2


class CharTokenizer:
    """Жёсткий счётчик для проверки token fallback: символы + 2 спецтокена."""

    def count_tokens(self, text: str) -> int:
        return len(text) + 2


class FakeEmbedder:
    dim = 384

    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.tokenizer = FakeTokenizer()

    def count_tokens(self, text: str) -> int:
        return self.tokenizer.count_tokens(text)

    def _vector(self, text: str) -> np.ndarray:
        digest = hashlib.sha256(text.encode("utf-8")).digest()
        seed = int.from_bytes(digest[:8], "big")
        rng = np.random.default_rng(seed)
        vector = rng.normal(size=self.dim).astype(np.float32)
        norm = np.linalg.norm(vector)
        return vector / norm if norm else vector

    def embed_texts(self, texts: list[str]) -> np.ndarray:
        if self.fail:
            raise RuntimeError("fake embedding failure")
        if not texts:
            return np.zeros((0, self.dim), dtype=np.float32)
        return np.vstack([self._vector(text) for text in texts]).astype(np.float32)

    def embed_query(self, query: str) -> np.ndarray:
        return self.embed_texts(["query: " + query])[0]


def make_document(
    text: str,
    *,
    fmt: str = "text",
    title: str = "Test document",
    source: str = "test.txt",
) -> Document:
    normalized = normalize_text(text)
    digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()
    document = Document(
        document_id="doc_" + digest[:16],
        source=source,
        corpus_path=source,
        title=title,
        format=fmt,
        text=normalized,
        raw_text=text,
        sha256=digest,
        char_count=len(normalized),
        word_count=len(normalized.split()),
        nonblank_lines=sum(1 for line in normalized.splitlines() if line.strip()),
        metadata={},
    )
    document.structure = parse_document(document)
    return document


def make_record(document: Document, start: int, end: int, *, chunk_id: str | None = None, strategy: str = "fixed") -> ChunkRecord:
    return ChunkRecord(
        index_id="idx",
        chunk_id=chunk_id or f"chk_{start}_{end}",
        strategy=strategy,
        source=document.source,
        title=document.title,
        format=document.format,
        document_id=document.document_id,
        ordinal=1,
        section=document.title,
        section_path=(),
        chunk_type="fixed",
        text=document.text[start:end],
        context_header="",
        char_start=start,
        char_end=end,
        line_start=1,
        line_end=1,
        size_chars=end - start,
        size_words=len(document.text[start:end].split()),
        size_tokens=0,
        token_count=0,
        token_limit=508,
        overlap_prev=0,
        is_continuation=False,
        forced_split=False,
        split_reason="",
        parent_block_id="",
        parent_chunk_id="",
        token_limit_adjusted=False,
        embedding_dim=384,
        embedding_norm=1.0,
        metadata={},
    )
