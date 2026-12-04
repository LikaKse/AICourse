"""RAG worker: read-only Day21 SQLite + Day24 retrieval/citation components."""

from __future__ import annotations

import argparse
import json
import secrets
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from workers.base_worker import WorkerError, run_worker  # noqa: E402

import chat_config  # noqa: E402


def _load_day24():
    if str(chat_config.DAY24_ROOT) not in sys.path:
        sys.path.insert(0, str(chat_config.DAY24_ROOT))
    import answer_schema  # type: ignore
    import citation_verifier  # type: ignore
    import claim_audit  # type: ignore
    import models as day24_models  # type: ignore
    import relevance_gate  # type: ignore
    import settings as day24_settings  # type: ignore
    import task21_reader  # type: ignore
    import retrieval  # type: ignore

    return {
        "answer_schema": answer_schema,
        "citation_verifier": citation_verifier,
        "claim_audit": claim_audit,
        "models": day24_models,
        "relevance_gate": relevance_gate,
        "settings": day24_settings,
        "task21_reader": task21_reader,
        "retrieval": retrieval,
    }


class RagHandler:
    def __init__(
        self,
        db_path: str | Path,
        threshold_path: str | Path,
        *,
        ttl_seconds: float = chat_config.RETRIEVAL_TTL_SECONDS,
        max_retrievals: int = chat_config.MAX_RETRIEVALS,
    ) -> None:
        self.modules = _load_day24()
        self.ttl_seconds = ttl_seconds
        self.max_retrievals = max_retrievals
        self.reader = self.modules["task21_reader"].Task21Reader(db_path)
        self.embedder = self.modules["task21_reader"].load_e5_embedder(
            local_files_only=True
        )
        self.retriever = self.modules["retrieval"].VectorRetriever(
            self.reader, self.embedder
        )
        self.thresholds = self.modules["relevance_gate"].load_thresholds(
            threshold_path
        )
        self.registry: dict[str, dict] = {}

    def dispatch(self, op: str, payload: dict) -> dict:
        if op == "health":
            return self.health()
        if op == "retrieve":
            return self.retrieve(payload)
        if op == "validate_answer":
            return self.validate_answer(payload)
        if op == "discard_retrieval":
            return self.discard_retrieval(payload)
        if op == "check_chunks":
            return self.check_chunks(payload)
        raise WorkerError("UNKNOWN_OP", f"неизвестная операция {op!r}")

    def health(self) -> dict:
        active = self.reader.active(chat_config.FAMILY)
        return {
            "status": "ok",
            "active_index": {
                "index_id": active.index_id,
                "family": active.family,
                "chunk_count": active.chunk_count,
                "document_count": active.document_count,
            },
            "db_sha256": self.reader.sha256(),
            "threshold": {
                "cosine_threshold": self.thresholds.cosine_threshold,
                "anchor_threshold": self.thresholds.anchor_threshold,
                "min_supporting_chunks": self.thresholds.min_supporting_chunks,
                "warning": self.thresholds.warning,
            },
        }

    def _cleanup_registry(self) -> None:
        now = time.monotonic()
        expired = [
            retrieval_id
            for retrieval_id, record in self.registry.items()
            if now - record["created_at"] > self.ttl_seconds
        ]
        for retrieval_id in expired:
            self.registry.pop(retrieval_id, None)
        if len(self.registry) > self.max_retrievals:
            oldest = sorted(
                self.registry,
                key=lambda key: self.registry[key]["created_at"],
            )
            for retrieval_id in oldest[: len(self.registry) - self.max_retrievals]:
                self.registry.pop(retrieval_id, None)

    def retrieve(self, payload: dict) -> dict:
        question = payload.get("question")
        if not isinstance(question, str) or not question.strip():
            raise WorkerError("PROTOCOL_INVALID", "question должен быть непустой строкой")
        family = str(payload.get("family", chat_config.FAMILY))
        raw_k = int(payload.get("raw_k", chat_config.RAW_K))
        top_k = int(payload.get("top_k", chat_config.TOP_K))
        if raw_k <= 0 or top_k <= 0:
            raise WorkerError("PROTOCOL_INVALID", "raw_k/top_k должны быть > 0")
        active = self.reader.active(family)
        evidence = self.retriever.retrieve(
            question, family, raw_k=raw_k, top_k=top_k
        )
        gate = self.modules["relevance_gate"].evaluate_gate(
            question, evidence, self.thresholds, top_k=top_k
        )
        retrieval_id = f"ret_{secrets.token_urlsafe(24)}"
        self._cleanup_registry()
        self.registry[retrieval_id] = {
            "evidence": evidence,
            "question": question,
            "family": family,
            "index_id": active.index_id,
            "db_sha256": self.reader.sha256(),
            "created_at": time.monotonic(),
            "consumed": False,
        }
        return {
            "retrieval_id": retrieval_id,
            "index_id": active.index_id,
            "db_sha256": self.registry[retrieval_id]["db_sha256"],
            "evidence": [item.to_dict() for item in evidence],
            "gate": gate.to_dict(),
        }

    def _record(self, payload: dict) -> tuple[str, dict]:
        retrieval_id = payload.get("retrieval_id")
        if not isinstance(retrieval_id, str) or not retrieval_id:
            raise WorkerError("PROTOCOL_INVALID", "retrieval_id обязателен")
        record = self.registry.get(retrieval_id)
        if record is None:
            raise WorkerError("UNKNOWN_RETRIEVAL_ID", "retrieval_id не найден")
        if time.monotonic() - record["created_at"] > self.ttl_seconds:
            self.registry.pop(retrieval_id, None)
            raise WorkerError("EXPIRED_RETRIEVAL_ID", "retrieval_id истёк")
        if record["consumed"]:
            raise WorkerError("RETRIEVAL_ID_CONSUMED", "retrieval_id уже использован")
        active = self.reader.active(record["family"])
        if active.index_id != record["index_id"]:
            record["consumed"] = True
            raise WorkerError("INDEX_CHANGED", "active index изменился")
        return retrieval_id, record

    def validate_answer(self, payload: dict) -> dict:
        retrieval_id, record = self._record(payload)
        # Одноразовое использование: consume до проверки, включая ошибки.
        record["consumed"] = True
        if "evidence" in payload:
            raise WorkerError("PROTOCOL_INVALID", "evidence от Parent запрещён")
        answer = payload.get("answer")
        quotes = payload.get("quotes")
        if not isinstance(answer, str) or not answer.strip():
            raise WorkerError("PROTOCOL_INVALID", "answer обязателен")
        if not isinstance(quotes, list):
            raise WorkerError("PROTOCOL_INVALID", "quotes должен быть списком")
        evidence = record["evidence"]
        verified, rejected = self.modules["citation_verifier"].verify_quotes(
            quotes=quotes,
            evidence=evidence,
        )
        if not verified:
            raise WorkerError("NO_VERIFIED_QUOTES", "нет подтверждённых цитат")
        answer_schema = self.modules["answer_schema"]
        labels = answer_schema.extract_labels(answer)
        if not labels:
            raise WorkerError("MISSING_ANSWER_LABELS", "в ответе нет [S#]")
        quote_labels = {quote.source_label for quote in verified}
        missing = [label for label in labels if label not in quote_labels]
        if missing:
            raise WorkerError(
                "ANSWER_LABEL_WITHOUT_QUOTE",
                f"нет цитат для labels: {missing}",
            )
        all_labels: list[str] = []
        for label in labels + [quote.source_label for quote in verified]:
            if label not in all_labels:
                all_labels.append(label)
        try:
            sources = answer_schema.build_source_refs(all_labels, evidence)
        except Exception as exc:
            raise WorkerError("SOURCE_RESOLUTION_FAILED", str(exc)) from exc
        claims = self.modules["claim_audit"].audit_claims(answer, verified)
        models = self.modules["models"]
        settings = self.modules["settings"]
        envelope = models.AnswerEnvelope(
            schema_version=settings.SCHEMA_VERSION,
            question_id=str(payload.get("question_id", "")),
            question=str(record["question"]),
            answer=answer,
            sources=sources,
            quotes=verified,
            rejected_quotes=rejected,
            claims=claims,
            abstained=False,
            abstention=None,
            retrieval={"index_id": record["index_id"]},
            validation={
                "schema_ok": True,
                "sources_ok": True,
                "quotes_emitted": len(quotes),
                "quotes_verified": len(verified),
                "unsupported_quote_count": len(rejected),
            },
            generation={"provider": "parent-chat-llm"},
        )
        errors = answer_schema.validate_envelope(envelope)
        if errors:
            raise WorkerError("ANSWER_INVALID", "; ".join(errors))
        return {
            "index_id": record["index_id"],
            "sources": [item.to_dict() for item in sources],
            "quotes": [item.to_dict() for item in verified],
            "rejected_quotes": rejected,
            "claims": [item.to_dict() for item in claims],
            "validation": {
                "schema_ok": True,
                "quotes_emitted": len(quotes),
                "quotes_verified": len(verified),
                "unsupported_quote_count": len(rejected),
                "errors": [],
            },
        }

    def discard_retrieval(self, payload: dict) -> dict:
        retrieval_id = payload.get("retrieval_id")
        if not isinstance(retrieval_id, str) or not retrieval_id:
            raise WorkerError("PROTOCOL_INVALID", "retrieval_id обязателен")
        existed = self.registry.pop(retrieval_id, None) is not None
        return {"discarded": existed}

    def check_chunks(self, payload: dict) -> dict:
        chunk_ids = payload.get("chunk_ids")
        if not isinstance(chunk_ids, list) or not all(
            isinstance(item, str) and item for item in chunk_ids
        ):
            raise WorkerError("PROTOCOL_INVALID", "chunk_ids должен быть списком строк")
        active = self.reader.active(chat_config.FAMILY)
        if not chunk_ids:
            return {"found": [], "missing": []}
        placeholders = ",".join("?" for _ in chunk_ids)
        rows = self.reader.connection.execute(
            f"""
            SELECT c.chunk_id, d.source, d.title, c.section,
                   c.line_start, c.line_end, c.text
            FROM chunks c JOIN documents d ON d.document_id=c.document_id
            WHERE c.index_id=? AND c.chunk_id IN ({placeholders})
            """,
            (active.index_id, *chunk_ids),
        ).fetchall()
        found = {
            row["chunk_id"]: {
                "chunk_id": row["chunk_id"],
                "source": row["source"],
                "title": row["title"],
                "section": row["section"],
                "line_start": row["line_start"],
                "line_end": row["line_end"],
                "text": row["text"],
            }
            for row in rows
        }
        return {
            "found": [found[item] for item in chunk_ids if item in found],
            "missing": [item for item in chunk_ids if item not in found],
        }


def main() -> int:
    parser = argparse.ArgumentParser(description="Day25 RAG worker")
    parser.add_argument("--db", type=Path, default=chat_config.TASK21_DB)
    parser.add_argument("--threshold", type=Path, default=chat_config.THRESHOLD_PATH)
    parser.add_argument("--ttl-seconds", type=float, default=chat_config.RETRIEVAL_TTL_SECONDS)
    parser.add_argument("--max-retrievals", type=int, default=chat_config.MAX_RETRIEVALS)
    args = parser.parse_args()
    handler = RagHandler(
        args.db,
        args.threshold,
        ttl_seconds=args.ttl_seconds,
        max_retrievals=args.max_retrievals,
    )
    try:
        run_worker(handler)
    finally:
        handler.reader.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
