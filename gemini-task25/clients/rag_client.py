"""Parent-клиент RagWorker. Не импортирует Day24."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import chat_config
from ipc import IPCClient


class RagWorkerClient:
    def __init__(
        self,
        *,
        db_path: Path = chat_config.TASK21_DB,
        threshold_path: Path = chat_config.THRESHOLD_PATH,
        stderr_log: Path | None = None,
        ttl_seconds: float = chat_config.RETRIEVAL_TTL_SECONDS,
        max_retrievals: int = chat_config.MAX_RETRIEVALS,
    ) -> None:
        self.db_path = Path(db_path)
        self.threshold_path = Path(threshold_path)
        self._ipc = IPCClient(
            chat_config.PROJECT_ROOT / "workers" / "rag_worker.py",
            name="rag",
            stderr_log=stderr_log or (chat_config.RESULTS_DIR / "rag_worker.stderr.log"),
            args=[
                "--db", str(self.db_path),
                "--threshold", str(self.threshold_path),
                "--ttl-seconds", str(ttl_seconds),
                "--max-retrievals", str(max_retrievals),
            ],
        )

    def start(self) -> dict[str, Any]:
        return self._ipc.request("health", {}, timeout=chat_config.IPC_TIMEOUTS["health"])

    def health(self) -> dict[str, Any]:
        return self._ipc.request("health", {}, timeout=chat_config.IPC_TIMEOUTS["health"])

    def retrieve(
        self,
        question: str,
        *,
        family: str = chat_config.FAMILY,
        raw_k: int = chat_config.RAW_K,
        top_k: int = chat_config.TOP_K,
    ) -> dict[str, Any]:
        return self._ipc.request(
            "retrieve",
            {
                "question": question,
                "family": family,
                "raw_k": raw_k,
                "top_k": top_k,
            },
            timeout=chat_config.IPC_TIMEOUTS["retrieve"],
        )

    def validate_answer(
        self,
        *,
        retrieval_id: str,
        question_id: str,
        answer: str,
        quotes: list[dict[str, str]],
    ) -> dict[str, Any]:
        return self._ipc.request(
            "validate_answer",
            {
                "retrieval_id": retrieval_id,
                "question_id": question_id,
                "answer": answer,
                "quotes": quotes,
            },
            timeout=chat_config.IPC_TIMEOUTS["validate_answer"],
        )

    def discard_retrieval(self, retrieval_id: str) -> dict[str, Any]:
        return self._ipc.request(
            "discard_retrieval",
            {"retrieval_id": retrieval_id},
            timeout=chat_config.IPC_TIMEOUTS["discard_retrieval"],
        )

    def check_chunks(self, chunk_ids: list[str]) -> dict[str, Any]:
        return self._ipc.request(
            "check_chunks",
            {"chunk_ids": chunk_ids},
            timeout=chat_config.IPC_TIMEOUTS["check_chunks"],
        )

    def close(self) -> None:
        self._ipc.close()

    def __enter__(self) -> "RagWorkerClient":
        self.start()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()
