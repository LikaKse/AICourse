#!/usr/bin/env python3
"""M2 retrieval worker: read-only Day21 + local E5, no Qwen.

Запускать интерпретатором Day21 venv, потому что нужен torch/transformers.
Скрипт делает только retrieval и пишет JSON в gemini-task28/results/.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

import settings
from datasets import load_bundle
from models import Question, RetrievedChunk, TrapQuestion
from task21_reader import Task21Reader, Task21ReadError, sha256_file

# Day21 root добавляется только на время импорта E5Embedder.
if str(settings.TASK21_ROOT) not in sys.path:
    sys.path.insert(0, str(settings.TASK21_ROOT))
from embeddings import E5Embedder  # noqa: E402


class RetrievalFailure(RuntimeError):
    pass


def _load_vectors(reader: Task21Reader, index_id: str) -> np.ndarray:
    rows = reader.connection.execute(
        """
        SELECT c.embedding, c.embedding_dim
        FROM chunks c
        JOIN documents d ON d.document_id = c.document_id
        WHERE c.index_id = ?
        ORDER BY d.source, c.ordinal
        """,
        (index_id,),
    ).fetchall()
    if not rows:
        raise RetrievalFailure("embedding rows are empty")
    vectors = []
    for row in rows:
        dim = int(row["embedding_dim"])
        vector = np.frombuffer(row["embedding"], dtype="<f4")
        if vector.shape[0] != dim:
            raise RetrievalFailure("embedding dimension mismatch")
        vectors.append(vector.astype(np.float32))
    return np.vstack(vectors)


def _to_retrieved(
    chunks: list,
    order: list[int],
    scores: np.ndarray,
    *,
    raw_top_k: int,
) -> list[RetrievedChunk]:
    seen: set[tuple[str, int, int]] = set()
    result: list[RetrievedChunk] = []
    for index in order:
        chunk = chunks[int(index)]
        key = (chunk.source, chunk.char_start, chunk.char_end)
        if key in seen:
            continue
        seen.add(key)
        result.append(
            RetrievedChunk(
                rank=len(result) + 1,
                score=float(scores[int(index)]),
                chunk=chunk,
            )
        )
        if len(result) >= raw_top_k:
            break
    return result


def _chunk_payload(item: RetrievedChunk) -> dict:
    chunk = item.chunk
    return {
        "rank": item.rank,
        "score": round(float(item.score), 6),
        "chunk_id": chunk.chunk_id,
        "document_id": chunk.document_id,
        "source": chunk.source,
        "title": chunk.title,
        "format": chunk.format,
        "section": chunk.section,
        "section_path": list(chunk.section_path),
        "chunk_type": chunk.chunk_type,
        "line_start": chunk.line_start,
        "line_end": chunk.line_end,
        "char_start": chunk.char_start,
        "char_end": chunk.char_end,
        "token_count": chunk.token_count,
        "token_limit": chunk.token_limit,
        "ordinal": chunk.ordinal,
        "text": chunk.text,
        "context_header": chunk.context_header,
    }


def _question_payload(
    question: Question | TrapQuestion,
    retrieved: list[RetrievedChunk],
    *,
    question_set: str,
) -> dict:
    variants = {
        f"top{k}": [_chunk_payload(item) for item in retrieved[:k]]
        for k in settings.M2_TOP_VARIANTS
    }
    base = {
        "question_id": question.id,
        "question_set": question_set,
        "question": question.question,
        "top20": [_chunk_payload(item) for item in retrieved],
        "variants": variants,
    }
    if isinstance(question, Question):
        from metrics import retrieval_metrics

        metrics = retrieval_metrics(question, retrieved)
        base["retrieval_metrics"] = metrics
        base["variants_preserved"] = {
            f"top{k}": bool(
                retrieval_metrics(question, retrieved[:k])["evidence_hit"]
            )
            for k in settings.M2_TOP_VARIANTS
        }
    else:
        base["retrieval_metrics"] = None
        base["variants_preserved"] = None
    return base


def run(
    *,
    run_id: str,
    db_path: Path,
    control_path: Path,
    trap_path: Path,
) -> Path:
    run_dir = settings.RESULTS_DIR / run_id
    if run_dir.exists():
        raise RetrievalFailure(f"run_id already exists: {run_dir}")
    run_dir.mkdir(parents=True, exist_ok=False)
    db_sha_before = sha256_file(db_path)
    if db_sha_before != settings.EXPECTED_DB_SHA256:
        raise RetrievalFailure(
            f"Day21 DB SHA mismatch: {db_sha_before}"
        )
    bundle = load_bundle(control_path, trap_path)
    reader = Task21Reader(db_path)
    try:
        active, chunks = reader.read_chunks()
        vectors = _load_vectors(reader, active.index_id)
        if len(chunks) != len(vectors):
            raise RetrievalFailure(
                f"chunks/vectors mismatch: {len(chunks)} != {len(vectors)}"
            )
        embedder = E5Embedder(
            model_name=settings.E5_MODEL_NAME,
            revision=settings.E5_MODEL_REVISION,
            cache_dir=settings.E5_CACHE_DIR,
            local_files_only=True,
            device="cpu",
        )
        rows: list[dict] = []
        for question in list(bundle.control) + list(bundle.traps):
            query = np.asarray(
                embedder.embed_query(question.question), dtype=np.float32
            )
            scores = vectors @ query
            order = np.argsort(-scores)[: settings.M2_RAW_TOP_K]
            retrieved = _to_retrieved(
                chunks, list(map(int, order)), scores,
                raw_top_k=settings.M2_RAW_TOP_K,
            )
            rows.append(
                _question_payload(
                    question,
                    retrieved,
                    question_set="control"
                    if isinstance(question, Question)
                    else "trap",
                )
            )
    finally:
        reader.close()

    db_sha_after = sha256_file(db_path)
    if db_sha_after != db_sha_before:
        raise RetrievalFailure("Day21 DB SHA changed during retrieval")

    payload = {
        "schema_version": "day28-m2-retrieval",
        "run_id": run_id,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "db_path": str(db_path),
        "db_sha256_before": db_sha_before,
        "db_sha256_after": db_sha_after,
        "active_index": {
            "index_id": active.index_id,
            "family": active.family,
            "build_fingerprint": active.build_fingerprint,
            "chunk_count": active.chunk_count,
            "document_count": active.document_count,
        },
        "datasets": {
            "control_path": bundle.control_path,
            "control_sha256": bundle.control_sha256,
            "trap_path": bundle.trap_path,
            "trap_sha256": bundle.trap_sha256,
            "control_count": len(bundle.control),
            "trap_count": len(bundle.traps),
        },
        "e5": {
            "model_name": settings.E5_MODEL_NAME,
            "revision": settings.E5_MODEL_REVISION,
            "cache_dir": str(settings.E5_CACHE_DIR),
            "local_files_only": True,
            "device": "cpu",
        },
        "retrieval": {
            "raw_top_k_before_dedup": settings.M2_RAW_TOP_K,
            "variants": list(settings.M2_TOP_VARIANTS),
            "dedup_key": ["source", "char_start", "char_end"],
        },
        "questions": rows,
    }
    (run_dir / "retrieval.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (run_dir / "config_retrieval.json").write_text(
        json.dumps(
            {
                "schema_version": "day28-m2-retrieval-config",
                "run_id": run_id,
                "db_sha256": db_sha_before,
                "active_index": payload["active_index"],
                "datasets": payload["datasets"],
                "e5": payload["e5"],
                "raw_top_k": settings.M2_RAW_TOP_K,
                "variants": settings.M2_TOP_VARIANTS,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return run_dir


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Day28 M2 E5 retrieval (read-only)")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--db", type=Path, default=settings.TASK21_DB)
    parser.add_argument("--control", type=Path, default=settings.TASK22_CONTROL_DATASET)
    parser.add_argument("--trap", type=Path, default=settings.TASK24_TRAP_DATASET)
    args = parser.parse_args(argv)
    try:
        run_dir = run(
            run_id=args.run_id,
            db_path=args.db,
            control_path=args.control,
            trap_path=args.trap,
        )
    except (RetrievalFailure, Task21ReadError, OSError) as exc:
        print(f"[retrieval] error: {exc}", file=sys.stderr)
        return 3
    print(f"[retrieval] wrote {run_dir / 'retrieval.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
