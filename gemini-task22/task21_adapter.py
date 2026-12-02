"""Изолированный read-only мост к индексам Дня 21.

Не импортирует main.py, storage.py или pipeline.py Дня 21.
SQLite открывается только через mode=ro + PRAGMA query_only.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import sys
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

import numpy as np

import settings
from models import RetrievedChunk


class Task21ImportError(RuntimeError):
    pass


class Task21ReadError(RuntimeError):
    pass


@dataclass(frozen=True)
class ActiveIndex:
    index_id: str
    family: str
    build_fingerprint: str
    status: str
    chunk_count: int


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


@contextmanager
def _task21_import_path() -> Iterator[None]:
    path = str(settings.TASK21_ROOT)
    inserted = False
    if path not in sys.path:
        sys.path.insert(0, path)
        inserted = True
    try:
        yield
    finally:
        if inserted:
            try:
                sys.path.remove(path)
            except ValueError:
                pass


def load_e5_embedder(*, local_files_only: bool = True):
    """Загружает E5Embedder из Дня 21, не импортируя CLI/хранилище."""
    try:
        with _task21_import_path():
            from embeddings import E5Embedder  # type: ignore
    except Exception as exc:
        raise Task21ImportError(
            f"Не удалось импортировать E5Embedder из Дня 21: {exc}"
        ) from exc
    return E5Embedder(
        model_name=settings.MODEL_NAME,
        revision=settings.MODEL_REVISION,
        cache_dir=settings.TASK21_CACHE,
        local_files_only=local_files_only,
    )


class Task21Reader:
    """Строго read-only читатель индексов Day21."""

    def __init__(self, db_path: str | Path = settings.TASK21_DB) -> None:
        self.db_path = Path(db_path)
        if not self.db_path.is_file():
            raise Task21ReadError(f"Нет SQLite-индекса Дня 21: {self.db_path}")
        self._conn = sqlite3.connect(
            f"file:{self.db_path}?mode=ro", uri=True, check_same_thread=False
        )
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA query_only = ON")
        self._conn.execute("PRAGMA foreign_keys = ON")

    @property
    def connection(self) -> sqlite3.Connection:
        return self._conn

    def sha256(self) -> str:
        digest = hashlib.sha256()
        with self.db_path.open("rb") as handle:
            for block in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(block)
        return digest.hexdigest()

    def active(self, family: str) -> ActiveIndex:
        row = self._conn.execute(
            """
            SELECT a.index_id, r.index_family, r.build_fingerprint,
                   r.status, r.chunk_count
            FROM active_indexes a
            JOIN index_runs r ON r.index_id=a.index_id
            WHERE a.index_family=?
            """,
            (family,),
        ).fetchone()
        if not row:
            raise Task21ReadError(f"Нет active index для family={family}")
        if row["status"] != "ready":
            raise Task21ReadError(
                f"Active index {row['index_id']} имеет status={row['status']}"
            )
        return ActiveIndex(
            index_id=row["index_id"],
            family=row["index_family"],
            build_fingerprint=row["build_fingerprint"],
            status=row["status"],
            chunk_count=int(row["chunk_count"]),
        )

    def load_family(self, family: str) -> tuple[ActiveIndex, list[SourceChunk], np.ndarray]:
        active = self.active(family)
        rows = self._conn.execute(
            """
            SELECT c.chunk_id, c.document_id, d.source, d.title,
                   c.section, c.section_path, c.text,
                   c.char_start, c.char_end, c.line_start, c.line_end,
                   c.token_count, c.embedding, c.embedding_dim
            FROM chunks c
            JOIN documents d ON d.document_id=c.document_id
            WHERE c.index_id=?
            ORDER BY d.source, c.ordinal
            """,
            (active.index_id,),
        ).fetchall()
        chunks: list[SourceChunk] = []
        vectors: list[np.ndarray] = []
        for row in rows:
            dim = int(row["embedding_dim"])
            vector = np.frombuffer(row["embedding"], dtype="<f4")
            if vector.shape[0] != dim:
                raise Task21ReadError(
                    f"BLOB {row['chunk_id']} имеет {vector.shape[0]} значений, ожидалось {dim}"
                )
            chunks.append(
                SourceChunk(
                    chunk_id=row["chunk_id"],
                    document_id=row["document_id"],
                    source=row["source"],
                    title=row["title"],
                    section=row["section"],
                    section_path=tuple(json.loads(row["section_path"] or "[]")),
                    text=row["text"],
                    char_start=int(row["char_start"]),
                    char_end=int(row["char_end"]),
                    line_start=int(row["line_start"]),
                    line_end=int(row["line_end"]),
                    token_count=int(row["token_count"]),
                )
            )
            vectors.append(vector.astype(np.float32))
        if not chunks:
            raise Task21ReadError(f"Active index {active.index_id} пуст")
        return active, chunks, np.vstack(vectors)

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> "Task21Reader":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()


def to_retrieved_chunk(rank: int, score: float, chunk: SourceChunk) -> RetrievedChunk:
    return RetrievedChunk(
        rank=rank,
        score=round(float(score), 6),
        chunk_id=chunk.chunk_id,
        source=chunk.source,
        title=chunk.title,
        section=chunk.section,
        section_path=chunk.section_path,
        line_start=chunk.line_start,
        line_end=chunk.line_end,
        char_start=chunk.char_start,
        char_end=chunk.char_end,
        text=chunk.text,
        retrieval_scope="index",
    )
