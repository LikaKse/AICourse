"""Строго read-only читатель индексов Day21.

Не импортирует Day21 `storage.py`, `pipeline.py`, CLI или embeddings.
SQLite открывается через URI `mode=ro`, затем выставляется `query_only=ON`.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

import settings
from models import ActiveIndex, SourceChunk


class Task21ReadError(RuntimeError):
    """Индекс Day21 отсутствует, не ready или не совпадает с ожидаемым."""


def sha256_file(path: str | Path, *, chunk_size: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(chunk_size), b""):
            digest.update(block)
    return digest.hexdigest()


class Task21Reader:
    """Read-only доступ к active structural индексу Day21."""

    def __init__(
        self,
        db_path: str | Path = settings.TASK21_DB,
        *,
        expected_index_id: str | None = settings.EXPECTED_INDEX_ID,
        expected_build_fingerprint: str | None = settings.EXPECTED_BUILD_FINGERPRINT,
        expected_db_sha256: str | None = settings.EXPECTED_DB_SHA256,
    ) -> None:
        self.db_path = Path(db_path)
        if not self.db_path.is_file():
            raise Task21ReadError(f"Нет SQLite-индекса Day21: {self.db_path}")
        self.expected_index_id = expected_index_id
        self.expected_build_fingerprint = expected_build_fingerprint
        self.expected_db_sha256 = expected_db_sha256
        self._conn = sqlite3.connect(
            f"file:{self.db_path}?mode=ro",
            uri=True,
            check_same_thread=False,
        )
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA query_only = ON")
        self._conn.execute("PRAGMA foreign_keys = ON")

    @property
    def connection(self) -> sqlite3.Connection:
        return self._conn

    def query_only(self) -> int:
        return int(self._conn.execute("PRAGMA query_only").fetchone()[0])

    def sha256(self) -> str:
        return sha256_file(self.db_path)

    def verify_database_hash(self) -> str:
        actual = self.sha256()
        if self.expected_db_sha256 and actual != self.expected_db_sha256:
            raise Task21ReadError(
                "SHA-256 Day21 DB не совпадает с ожидаемым: "
                f"{actual} != {self.expected_db_sha256}"
            )
        return actual

    def active(self, family: str = settings.ACTIVE_FAMILY) -> ActiveIndex:
        row = self._conn.execute(
            """
            SELECT a.index_id, r.index_family, r.build_fingerprint,
                   r.status, r.chunk_count, r.document_count
            FROM active_indexes a
            JOIN index_runs r ON r.index_id = a.index_id
            WHERE a.index_family = ?
            """,
            (family,),
        ).fetchone()
        if row is None:
            raise Task21ReadError(f"Нет active index для family={family}")
        if row["status"] != "ready":
            raise Task21ReadError(
                f"Active index {row['index_id']} имеет status={row['status']}"
            )
        active = ActiveIndex(
            index_id=row["index_id"],
            family=row["index_family"],
            build_fingerprint=row["build_fingerprint"],
            status=row["status"],
            chunk_count=int(row["chunk_count"]),
            document_count=int(row["document_count"]),
        )
        self._check_expected(active)
        return active

    def _check_expected(self, active: ActiveIndex) -> None:
        if self.expected_index_id and active.index_id != self.expected_index_id:
            raise Task21ReadError(
                f"Active index_id={active.index_id}, ожидался {self.expected_index_id}"
            )
        if (
            self.expected_build_fingerprint
            and active.build_fingerprint != self.expected_build_fingerprint
        ):
            raise Task21ReadError(
                "build_fingerprint не совпадает: "
                f"{active.build_fingerprint} != {self.expected_build_fingerprint}"
            )

    def read_chunks(
        self, family: str = settings.ACTIVE_FAMILY
    ) -> tuple[ActiveIndex, list[SourceChunk]]:
        active = self.active(family)
        rows = self._conn.execute(
            """
            SELECT c.chunk_id, c.document_id, d.source, d.title, d.format,
                   c.section, c.section_path, c.chunk_type, c.text,
                   c.context_header, c.char_start, c.char_end,
                   c.line_start, c.line_end, c.token_count, c.token_limit,
                   c.ordinal
            FROM chunks c
            JOIN documents d ON d.document_id = c.document_id
            WHERE c.index_id = ?
            ORDER BY d.source, c.ordinal
            """,
            (active.index_id,),
        ).fetchall()
        chunks: list[SourceChunk] = []
        for row in rows:
            text = row["text"]
            if not isinstance(text, str) or not text:
                raise Task21ReadError(f"Пустой текст чанка {row['chunk_id']}")
            chunks.append(
                SourceChunk(
                    chunk_id=row["chunk_id"],
                    document_id=row["document_id"],
                    source=row["source"],
                    title=row["title"],
                    format=row["format"],
                    section=row["section"],
                    section_path=tuple(json.loads(row["section_path"] or "[]")),
                    chunk_type=row["chunk_type"],
                    text=text,
                    context_header=row["context_header"],
                    char_start=int(row["char_start"]),
                    char_end=int(row["char_end"]),
                    line_start=int(row["line_start"]),
                    line_end=int(row["line_end"]),
                    token_count=int(row["token_count"]),
                    token_limit=int(row["token_limit"]),
                    ordinal=int(row["ordinal"]),
                )
            )
        if len(chunks) != active.chunk_count:
            raise Task21ReadError(
                f"chunk_count={active.chunk_count}, прочитано={len(chunks)}"
            )
        return active, chunks

    def document_coverage(self, family: str = settings.ACTIVE_FAMILY) -> dict[str, int]:
        active = self.active(family)
        rows = self._conn.execute(
            """
            SELECT d.source, COUNT(c.chunk_id) AS chunks
            FROM chunks c
            JOIN documents d ON d.document_id = c.document_id
            WHERE c.index_id = ?
            GROUP BY d.source
            ORDER BY d.source
            """,
            (active.index_id,),
        ).fetchall()
        return {str(row["source"]): int(row["chunks"]) for row in rows}

    def verify(self, family: str = settings.ACTIVE_FAMILY) -> dict[str, object]:
        errors: list[str] = []
        try:
            sha = self.verify_database_hash()
        except Task21ReadError as exc:
            errors.append(str(exc))
            sha = None
        try:
            active = self.active(family)
            coverage = self.document_coverage(family)
        except Task21ReadError as exc:
            errors.append(str(exc))
            active = None
            coverage = {}
        if self.query_only() != 1:
            errors.append("PRAGMA query_only != 1")
        return {
            "ok": not errors,
            "db_path": str(self.db_path),
            "db_sha256": sha,
            "active": None
            if active is None
            else {
                "index_id": active.index_id,
                "family": active.family,
                "build_fingerprint": active.build_fingerprint,
                "status": active.status,
                "chunk_count": active.chunk_count,
                "document_count": active.document_count,
            },
            "document_coverage": coverage,
            "errors": errors,
        }

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> "Task21Reader":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()
