"""SQLite-хранилище двух индексов с версионированием сборок."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

import numpy as np

from models import Chunk, ChunkRecord, Document, IndexConfig, utc_now_iso

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS documents (
    document_id TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    corpus_path TEXT NOT NULL,
    title TEXT NOT NULL,
    format TEXT NOT NULL CHECK (format IN ('markdown','python','text','pdf')),
    content_sha256 TEXT NOT NULL,
    char_count INTEGER NOT NULL,
    word_count INTEGER NOT NULL,
    nonblank_lines INTEGER NOT NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    UNIQUE (source, content_sha256)
);

CREATE TABLE IF NOT EXISTS index_runs (
    index_id TEXT PRIMARY KEY,
    index_family TEXT NOT NULL CHECK (index_family IN ('fixed','structural')),
    strategy TEXT NOT NULL CHECK (strategy IN ('fixed','structural')),
    build_fingerprint TEXT NOT NULL,
    created_at TEXT NOT NULL,
    activated_at TEXT,
    retired_at TEXT,
    corpus_hash TEXT NOT NULL,
    config_hash TEXT NOT NULL,
    model_name TEXT NOT NULL,
    model_revision TEXT NOT NULL,
    tokenizer_name TEXT NOT NULL,
    tokenizer_revision TEXT NOT NULL,
    embedding_dim INTEGER NOT NULL,
    normalize INTEGER NOT NULL CHECK (normalize IN (0,1)),
    chunk_size INTEGER NOT NULL,
    chunk_overlap INTEGER NOT NULL,
    params_json TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('building','ready','retired','failed')),
    document_count INTEGER NOT NULL DEFAULT 0,
    chunk_count INTEGER NOT NULL DEFAULT 0,
    CHECK (index_family = strategy)
);

CREATE INDEX IF NOT EXISTS idx_index_runs_family_fingerprint
    ON index_runs (index_family, build_fingerprint);
CREATE UNIQUE INDEX IF NOT EXISTS ux_index_runs_id_family
    ON index_runs (index_id, index_family);
CREATE UNIQUE INDEX IF NOT EXISTS ux_index_runs_id_strategy
    ON index_runs (index_id, strategy);

CREATE TABLE IF NOT EXISTS active_indexes (
    index_family TEXT PRIMARY KEY CHECK (index_family IN ('fixed','structural')),
    index_id TEXT NOT NULL,
    activated_at TEXT NOT NULL,
    FOREIGN KEY (index_id, index_family)
        REFERENCES index_runs (index_id, index_family) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS index_documents (
    index_id TEXT NOT NULL REFERENCES index_runs(index_id) ON DELETE CASCADE,
    document_id TEXT NOT NULL REFERENCES documents(document_id) ON DELETE RESTRICT,
    chunk_count INTEGER NOT NULL,
    PRIMARY KEY (index_id, document_id)
);

CREATE TABLE IF NOT EXISTS chunks (
    index_id TEXT NOT NULL,
    strategy TEXT NOT NULL,
    chunk_id TEXT NOT NULL,
    document_id TEXT NOT NULL REFERENCES documents(document_id) ON DELETE RESTRICT,
    ordinal INTEGER NOT NULL,
    text TEXT NOT NULL,
    context_header TEXT NOT NULL DEFAULT '',
    section TEXT NOT NULL,
    section_path TEXT NOT NULL DEFAULT '[]',
    chunk_type TEXT NOT NULL,
    char_start INTEGER NOT NULL,
    char_end INTEGER NOT NULL,
    line_start INTEGER NOT NULL,
    line_end INTEGER NOT NULL,
    size_chars INTEGER NOT NULL,
    size_words INTEGER NOT NULL,
    size_tokens INTEGER NOT NULL,
    token_count INTEGER NOT NULL,
    token_limit INTEGER NOT NULL,
    token_method TEXT NOT NULL,
    overlap_prev INTEGER NOT NULL DEFAULT 0,
    is_continuation INTEGER NOT NULL DEFAULT 0,
    forced_split INTEGER NOT NULL DEFAULT 0,
    split_reason TEXT NOT NULL DEFAULT '',
    parent_block_id TEXT NOT NULL DEFAULT '',
    parent_chunk_id TEXT NOT NULL DEFAULT '',
    token_limit_adjusted INTEGER NOT NULL DEFAULT 0,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    embedding BLOB NOT NULL,
    embedding_dim INTEGER NOT NULL,
    embedding_norm REAL NOT NULL,
    embedding_sha256 TEXT NOT NULL,
    PRIMARY KEY (index_id, chunk_id),
    UNIQUE (index_id, document_id, ordinal),
    FOREIGN KEY (index_id, strategy)
        REFERENCES index_runs (index_id, strategy) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_chunks_document ON chunks(index_id, document_id, ordinal);

CREATE TABLE IF NOT EXISTS chunk_violations (
    index_id TEXT NOT NULL,
    chunk_id TEXT NOT NULL,
    violation_type TEXT NOT NULL,
    severity TEXT NOT NULL CHECK (severity IN ('avoidable','forced','info')),
    boundary_offset INTEGER,
    detail_json TEXT NOT NULL DEFAULT '{}',
    PRIMARY KEY (index_id, chunk_id, violation_type, boundary_offset)
);

CREATE TABLE IF NOT EXISTS index_metrics (
    index_id TEXT NOT NULL,
    metric TEXT NOT NULL,
    value REAL NOT NULL,
    details_json TEXT NOT NULL DEFAULT '{}',
    PRIMARY KEY (index_id, metric)
);

CREATE VIEW IF NOT EXISTS v_chunks AS
SELECT
    c.index_id, c.chunk_id, c.strategy,
    d.source, d.title, d.format,
    c.document_id, c.ordinal, c.section, c.section_path, c.chunk_type,
    c.text, c.context_header, c.char_start, c.char_end, c.line_start, c.line_end,
    c.size_chars, c.size_words, c.size_tokens, c.token_count, c.token_limit,
    c.token_method, c.overlap_prev, c.is_continuation, c.forced_split,
    c.split_reason, c.parent_block_id, c.parent_chunk_id, c.token_limit_adjusted,
    c.metadata_json, c.embedding_dim, c.embedding_norm
FROM chunks c
JOIN documents d ON d.document_id = c.document_id;
"""


class StorageError(RuntimeError):
    pass


class IndexStore:
    def __init__(self, path: str | Path = ":memory:") -> None:
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = self.connect()
        self.initialize()

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, isolation_level=None, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA busy_timeout = 5000")
        if int(conn.execute("PRAGMA foreign_keys").fetchone()[0]) != 1:
            raise StorageError("Не удалось включить foreign_keys")
        return conn

    def initialize(self) -> None:
        mode = self.conn.execute("PRAGMA journal_mode=WAL").fetchone()[0]
        if self.path != ":memory:" and str(mode).lower() != "wal":
            raise StorageError(f"Не удалось включить WAL: journal_mode={mode!r}")
        self.conn.executescript(SCHEMA_SQL)

    def journal_mode(self) -> str:
        return str(self.conn.execute("PRAGMA journal_mode").fetchone()[0]).lower()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            yield self.conn
            self.conn.execute("COMMIT")
        except Exception:
            self.conn.execute("ROLLBACK")
            raise

    def foreign_key_check(self) -> list[sqlite3.Row]:
        return list(self.conn.execute("PRAGMA foreign_key_check").fetchall())

    def integrity_check(self) -> list[str]:
        return [str(row[0]) for row in self.conn.execute("PRAGMA integrity_check").fetchall()]

    def new_index_id(self, family: str, fingerprint: str) -> str:
        return f"{family}-{utc_now_iso().replace(':', '').replace('-', '')}-{fingerprint[:10]}-{uuid.uuid4().hex[:6]}"

    def _upsert_document(self, conn: sqlite3.Connection, document: Document) -> None:
        conn.execute(
            """
            INSERT INTO documents
                (document_id, source, corpus_path, title, format, content_sha256,
                 char_count, word_count, nonblank_lines, metadata_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(document_id) DO UPDATE SET
                source=excluded.source, corpus_path=excluded.corpus_path,
                title=excluded.title, format=excluded.format,
                content_sha256=excluded.content_sha256, char_count=excluded.char_count,
                word_count=excluded.word_count, nonblank_lines=excluded.nonblank_lines,
                metadata_json=excluded.metadata_json
            """,
            (
                document.document_id,
                document.source,
                document.corpus_path,
                document.title,
                document.format,
                document.sha256,
                document.char_count,
                document.word_count,
                document.nonblank_lines,
                json.dumps(document.metadata, ensure_ascii=False),
            ),
        )

    def _chunk_row(self, index_id: str, chunk: Chunk, vector: np.ndarray) -> tuple:
        embedding = np.asarray(vector, dtype="<f4")
        norm = float(np.linalg.norm(embedding))
        digest = hashlib.sha256(embedding.tobytes()).hexdigest()
        return (
            index_id,
            chunk.strategy,
            chunk.chunk_id,
            chunk.document_id,
            chunk.ordinal,
            chunk.text,
            chunk.context_header,
            chunk.section,
            json.dumps(list(chunk.section_path), ensure_ascii=False),
            chunk.chunk_type,
            chunk.char_start,
            chunk.char_end,
            chunk.line_start,
            chunk.line_end,
            chunk.size_chars,
            chunk.size_words,
            chunk.token_count,
            chunk.token_count,
            chunk.token_limit,
            chunk.token_method,
            chunk.overlap_prev,
            int(chunk.is_continuation),
            int(chunk.forced_split),
            chunk.split_reason,
            chunk.parent_block_id,
            chunk.parent_chunk_id,
            int(chunk.token_limit_adjusted),
            json.dumps(chunk.metadata, ensure_ascii=False),
            embedding.tobytes(),
            int(embedding.shape[0]),
            norm,
            digest,
        )

    def write_build(
        self,
        *,
        config: IndexConfig,
        corpus_hash: str,
        build_fingerprint: str,
        documents: list[Document],
        chunks: list[Chunk],
        vectors: np.ndarray,
        metrics: dict[str, float] | None = None,
        created_at: str | None = None,
    ) -> str:
        if len(chunks) != len(vectors):
            raise StorageError("Число chunks и embeddings не совпадает")
        if not chunks:
            raise StorageError("Нельзя записать пустой индекс")
        created = created_at or utc_now_iso()
        index_id = self.new_index_id(config.index_family, build_fingerprint)
        vector_array = np.asarray(vectors, dtype=np.float32)
        if vector_array.shape != (len(chunks), config.embedding_dim):
            raise StorageError(f"Неверная форма embeddings: {vector_array.shape}")

        try:
            with self.transaction() as conn:
                for document in documents:
                    self._upsert_document(conn, document)
                conn.execute(
                    """
                    INSERT INTO index_runs
                        (index_id, index_family, strategy, build_fingerprint, created_at,
                         corpus_hash, config_hash, model_name, model_revision,
                         tokenizer_name, tokenizer_revision, embedding_dim, normalize,
                         chunk_size, chunk_overlap, params_json, status,
                         document_count, chunk_count)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'building', ?, ?)
                    """,
                    (
                        index_id,
                        config.index_family,
                        config.strategy,
                        build_fingerprint,
                        created,
                        corpus_hash,
                        config.config_hash(),
                        config.model_name,
                        config.model_revision,
                        config.tokenizer_name,
                        config.tokenizer_revision,
                        config.embedding_dim,
                        int(config.normalize),
                        config.chunk_size,
                        config.chunk_overlap,
                        json.dumps(config.config_dict(), ensure_ascii=False, sort_keys=True),
                        len(documents),
                        len(chunks),
                    ),
                )
                by_doc: dict[str, int] = {}
                for chunk in chunks:
                    by_doc[chunk.document_id] = by_doc.get(chunk.document_id, 0) + 1
                for document in documents:
                    conn.execute(
                        "INSERT INTO index_documents (index_id, document_id, chunk_count) VALUES (?, ?, ?)",
                        (index_id, document.document_id, by_doc.get(document.document_id, 0)),
                    )
                for chunk, vector in zip(chunks, vector_array):
                    conn.execute(
                        """
                        INSERT INTO chunks
                            (index_id, strategy, chunk_id, document_id, ordinal, text,
                             context_header, section, section_path, chunk_type,
                             char_start, char_end, line_start, line_end, size_chars,
                             size_words, size_tokens, token_count, token_limit, token_method,
                             overlap_prev, is_continuation, forced_split, split_reason,
                             parent_block_id, parent_chunk_id, token_limit_adjusted,
                             metadata_json, embedding, embedding_dim, embedding_norm,
                             embedding_sha256)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                                ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        self._chunk_row(index_id, chunk, vector),
                    )
                for metric, value in (metrics or {}).items():
                    conn.execute(
                        "INSERT INTO index_metrics (index_id, metric, value, details_json) VALUES (?, ?, ?, '{}')",
                        (index_id, metric, float(value)),
                    )
                fk = self.foreign_key_check()
                if fk:
                    raise StorageError(f"foreign_key_check: {fk[:3]}")
                integrity = self.integrity_check()
                if integrity and integrity[0].lower() != "ok":
                    raise StorageError(f"integrity_check: {integrity[:3]}")
                old = conn.execute(
                    "SELECT index_id FROM active_indexes WHERE index_family=?",
                    (config.index_family,),
                ).fetchone()
                if old and old["index_id"] != index_id:
                    conn.execute(
                        "UPDATE index_runs SET status='retired', retired_at=? WHERE index_id=?",
                        (created, old["index_id"]),
                    )
                conn.execute(
                    "UPDATE index_runs SET status='ready', activated_at=? WHERE index_id=?",
                    (created, index_id),
                )
                conn.execute(
                    """
                    INSERT INTO active_indexes (index_family, index_id, activated_at)
                    VALUES (?, ?, ?)
                    ON CONFLICT(index_family) DO UPDATE SET
                        index_id=excluded.index_id, activated_at=excluded.activated_at
                    """,
                    (config.index_family, index_id, created),
                )
        except Exception:
            raise
        return index_id

    def _row_to_record(self, row: sqlite3.Row) -> ChunkRecord:
        return ChunkRecord(
            index_id=row["index_id"],
            chunk_id=row["chunk_id"],
            strategy=row["strategy"],
            source=row["source"],
            title=row["title"],
            format=row["format"],
            document_id=row["document_id"],
            ordinal=row["ordinal"],
            section=row["section"],
            section_path=tuple(json.loads(row["section_path"] or "[]")),
            chunk_type=row["chunk_type"],
            text=row["text"],
            context_header=row["context_header"],
            char_start=row["char_start"],
            char_end=row["char_end"],
            line_start=row["line_start"],
            line_end=row["line_end"],
            size_chars=row["size_chars"],
            size_words=row["size_words"],
            size_tokens=row["size_tokens"],
            token_count=row["token_count"],
            token_limit=row["token_limit"],
            overlap_prev=row["overlap_prev"],
            is_continuation=bool(row["is_continuation"]),
            forced_split=bool(row["forced_split"]),
            split_reason=row["split_reason"],
            parent_block_id=row["parent_block_id"],
            parent_chunk_id=row["parent_chunk_id"],
            token_limit_adjusted=bool(row["token_limit_adjusted"]),
            embedding_dim=row["embedding_dim"],
            embedding_norm=row["embedding_norm"],
            metadata=json.loads(row["metadata_json"] or "{}"),
        )

    def resolve_active(self, index_family: str) -> str:
        row = self.conn.execute(
            """
            SELECT a.index_id, r.status
            FROM active_indexes a JOIN index_runs r ON r.index_id=a.index_id
            WHERE a.index_family=?
            """,
            (index_family,),
        ).fetchone()
        if not row:
            raise StorageError(f"Нет активного индекса для {index_family}")
        if row["status"] != "ready":
            raise StorageError(
                f"Активный индекс {row['index_id']} имеет статус {row['status']}, ожидался ready"
            )
        return row["index_id"]

    def read_chunks(self, index_family: str) -> list[ChunkRecord]:
        return self.read_chunks_by_build(self.resolve_active(index_family))

    def read_chunks_by_build(self, index_id: str) -> list[ChunkRecord]:
        rows = self.conn.execute(
            "SELECT * FROM v_chunks WHERE index_id=? ORDER BY source, ordinal",
            (index_id,),
        ).fetchall()
        return [self._row_to_record(row) for row in rows]

    def read_embeddings(self, index_id: str) -> np.ndarray:
        rows = self.conn.execute(
            """
            SELECT c.embedding, c.embedding_dim
            FROM chunks c JOIN documents d ON d.document_id=c.document_id
            WHERE c.index_id=?
            ORDER BY d.source, c.ordinal
            """,
            (index_id,),
        ).fetchall()
        if not rows:
            return np.zeros((0, 0), dtype=np.float32)
        dim = int(rows[0]["embedding_dim"])
        return np.vstack(
            [np.frombuffer(row["embedding"], dtype="<f4").reshape(dim) for row in rows]
        ).astype(np.float32)

    def get_index(self, index_id: str) -> dict:
        row = self.conn.execute("SELECT * FROM index_runs WHERE index_id=?", (index_id,)).fetchone()
        if not row:
            raise StorageError(f"Индекс не найден: {index_id}")
        return dict(row)

    def list_indexes(self, family: str | None = None) -> list[dict]:
        if family:
            rows = self.conn.execute(
                "SELECT * FROM index_runs WHERE index_family=? ORDER BY created_at", (family,)
            ).fetchall()
        else:
            rows = self.conn.execute("SELECT * FROM index_runs ORDER BY created_at").fetchall()
        return [dict(row) for row in rows]

    def compare_active(self) -> dict[str, str]:
        return {
            family: self.resolve_active(family)
            for family in ("fixed", "structural")
        }

    def orphan_counts(self) -> dict[str, int]:
        queries = {
            "chunks_without_document": """
                SELECT COUNT(*) FROM chunks c
                LEFT JOIN documents d ON d.document_id=c.document_id
                WHERE d.document_id IS NULL
            """,
            "chunks_without_index": """
                SELECT COUNT(*) FROM chunks c
                LEFT JOIN index_runs r ON r.index_id=c.index_id
                WHERE r.index_id IS NULL
            """,
            "index_documents_without_document": """
                SELECT COUNT(*) FROM index_documents i
                LEFT JOIN documents d ON d.document_id=i.document_id
                WHERE d.document_id IS NULL
            """,
            "active_not_ready": """
                SELECT COUNT(*) FROM active_indexes a
                LEFT JOIN index_runs r ON r.index_id=a.index_id
                WHERE r.index_id IS NULL OR r.status != 'ready'
            """,
        }
        return {
            name: int(self.conn.execute(sql).fetchone()[0])
            for name, sql in queries.items()
        }

    def verify_metadata(self, index_id: str) -> dict:
        errors: list[str] = []
        index = self.get_index(index_id)
        family = index["index_family"]
        if index["status"] != "ready":
            errors.append(f"status={index['status']} != ready")
        orphan = self.orphan_counts()
        for name, count in orphan.items():
            if count:
                errors.append(f"{name}={count}")
        rows = self.conn.execute(
            """
            SELECT c.*, d.char_count, d.source AS doc_source, d.title AS doc_title
            FROM chunks c JOIN documents d ON d.document_id=c.document_id
            WHERE c.index_id=?
            """,
            (index_id,),
        ).fetchall()
        seen: set[str] = set()
        for row in rows:
            for field in ("chunk_id", "strategy", "document_id", "section", "source", "title"):
                value = row[field] if field in row.keys() else row["doc_source" if field == "source" else "doc_title"]
                if not value:
                    errors.append(f"{row['chunk_id']}: пустое поле {field}")
            if row["chunk_id"] in seen:
                errors.append(f"дубликат chunk_id={row['chunk_id']}")
            seen.add(row["chunk_id"])
            if row["strategy"] != family:
                errors.append(f"{row['chunk_id']}: strategy={row['strategy']} != {family}")
            view_row = self.conn.execute(
                "SELECT source, title FROM v_chunks WHERE index_id=? AND chunk_id=?",
                (index_id, row["chunk_id"]),
            ).fetchone()
            if not view_row or view_row["source"] != row["doc_source"] or view_row["title"] != row["doc_title"]:
                errors.append(f"{row['chunk_id']}: v_chunks source/title не совпадают")
            if not (0 <= row["char_start"] < row["char_end"] <= row["char_count"]):
                errors.append(f"{row['chunk_id']}: позиции вне документа")
            if row["token_count"] > row["token_limit"] or row["token_limit"] > 512:
                errors.append(f"{row['chunk_id']}: token_count/token_limit нарушены")
            if row["embedding_dim"] != index["embedding_dim"]:
                errors.append(f"{row['chunk_id']}: embedding_dim не совпадает")
            if len(row["embedding"]) != row["embedding_dim"] * 4:
                errors.append(f"{row['chunk_id']}: неверный размер BLOB")
            vector = np.frombuffer(row["embedding"], dtype="<f4")
            if not np.isfinite(vector).all() or float(np.linalg.norm(vector)) < 1e-6:
                errors.append(f"{row['chunk_id']}: вектор NaN/нулевой")
        fk = self.foreign_key_check()
        if fk:
            errors.append(f"foreign_key_check={len(fk)} строк")
        integrity = self.integrity_check()
        if not integrity or integrity[0].lower() != "ok":
            errors.append(f"integrity_check={integrity[:3]}")
        return {
            "index_id": index_id,
            "family": family,
            "chunks": len(rows),
            "errors": errors,
            "ok": not errors,
        }

    def verify_all(self) -> dict:
        result = {}
        for family in ("fixed", "structural"):
            try:
                index_id = self.resolve_active(family)
                result[family] = self.verify_metadata(index_id)
            except StorageError as exc:
                result[family] = {"ok": False, "errors": [str(exc)]}
        result["orphans"] = self.orphan_counts()
        result["journal_mode"] = self.journal_mode()
        return result

    def prune(self, family: str = "all") -> int:
        families = ("fixed", "structural") if family == "all" else (family,)
        removed = 0
        with self.transaction() as conn:
            for fam in families:
                rows = conn.execute(
                    "SELECT index_id FROM index_runs WHERE index_family=? AND status='retired'",
                    (fam,),
                ).fetchall()
                for row in rows:
                    conn.execute("DELETE FROM index_runs WHERE index_id=?", (row["index_id"],))
                    removed += 1
        return removed

    def prune_documents(self) -> int:
        with self.transaction() as conn:
            rows = conn.execute(
                """
                SELECT document_id FROM documents d
                WHERE NOT EXISTS (SELECT 1 FROM chunks c WHERE c.document_id=d.document_id)
                  AND NOT EXISTS (SELECT 1 FROM index_documents i WHERE i.document_id=d.document_id)
                """
            ).fetchall()
            for row in rows:
                conn.execute("DELETE FROM documents WHERE document_id=?", (row["document_id"],))
        return len(rows)

    def close(self) -> None:
        self.conn.close()
