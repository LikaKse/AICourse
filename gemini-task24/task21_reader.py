"""Strict read-only bridge to Day21 SQLite indexes."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import sys
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

import numpy as np

import settings
from models import ActiveIndex, SourceChunk


class Task21ReadError(RuntimeError):
    pass


class Task21ImportError(RuntimeError):
    pass


@contextmanager
def _task21_path() -> Iterator[None]:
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
    try:
        with _task21_path():
            from embeddings import E5Embedder  # type: ignore
    except Exception as exc:
        raise Task21ImportError(f"Не удалось импортировать E5Embedder: {exc}") from exc
    return E5Embedder(
        model_name=settings.MODEL_NAME,
        revision=settings.MODEL_REVISION,
        cache_dir=settings.TASK21_CACHE,
        local_files_only=local_files_only,
    )


class Task21Reader:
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
                   r.status, r.chunk_count, r.document_count
            FROM active_indexes a
            JOIN index_runs r ON r.index_id=a.index_id
            WHERE a.index_family=?
            """,
            (family,),
        ).fetchone()
        if not row:
            raise Task21ReadError(f"Нет active index для family={family}")
        if row["status"] != "ready":
            raise Task21ReadError(f"Active index {row['index_id']} не ready")
        return ActiveIndex(
            index_id=row["index_id"],
            family=row["index_family"],
            build_fingerprint=row["build_fingerprint"],
            status=row["status"],
            chunk_count=int(row["chunk_count"]),
            document_count=int(row["document_count"]),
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
                    f"Неверная длина BLOB для {row['chunk_id']}: "
                    f"{vector.shape[0]} != {dim}"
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
            raise Task21ReadError(f"Индекс {active.index_id} пуст")
        if len(chunks) != active.chunk_count:
            raise Task21ReadError(
                f"chunk_count={active.chunk_count}, загружено={len(chunks)}"
            )
        return active, chunks, np.vstack(vectors)

    def document_coverage(self, index_id: str) -> dict[str, int]:
        rows = self._conn.execute(
            """
            SELECT d.source, COUNT(c.chunk_id) AS chunks
            FROM chunks c JOIN documents d ON d.document_id=c.document_id
            WHERE c.index_id=?
            GROUP BY d.source
            ORDER BY d.source
            """,
            (index_id,),
        ).fetchall()
        return {str(row["source"]): int(row["chunks"]) for row in rows}

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> "Task21Reader":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()
