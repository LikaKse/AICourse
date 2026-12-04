"""Parent-клиент MemoryWorker. Не импортирует Day15."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import chat_config
from ipc import IPCClient


class MemoryWorkerClient:
    def __init__(
        self,
        *,
        state_dir: Path = chat_config.DAY15_MEMORY_STATE,
        stderr_log: Path | None = None,
    ) -> None:
        self.state_dir = Path(state_dir)
        self._ipc = IPCClient(
            chat_config.PROJECT_ROOT / "workers" / "memory_worker.py",
            name="memory",
            stderr_log=stderr_log or (chat_config.RESULTS_DIR / "memory_worker.stderr.log"),
        )
        self._opened = False

    def health(self) -> dict[str, Any]:
        return self._ipc.request("health", {}, timeout=chat_config.IPC_TIMEOUTS["health"])

    def open(self, task_id: str = chat_config.TASK_ID) -> dict[str, Any]:
        result = self._ipc.request(
            "open",
            {"state_dir": str(self.state_dir), "task_id": task_id},
            timeout=chat_config.IPC_TIMEOUTS["memory"],
        )
        self._opened = True
        return result

    def snapshot(self) -> dict[str, Any]:
        return self._ipc.request(
            "snapshot", {}, timeout=chat_config.IPC_TIMEOUTS["memory"]
        )

    def set_goal(self, goal: str, *, recorded_at: str, source_message: int) -> dict[str, Any]:
        return self._ipc.request(
            "set_goal",
            {"goal": goal, "recorded_at": recorded_at, "source_message": source_message},
            timeout=chat_config.IPC_TIMEOUTS["memory"],
        )

    def add_constraint(
        self,
        key: str,
        value: str,
        *,
        recorded_at: str,
        source_message: int,
    ) -> dict[str, Any]:
        return self._ipc.request(
            "add_constraint",
            {
                "key": key,
                "value": value,
                "recorded_at": recorded_at,
                "source_message": source_message,
            },
            timeout=chat_config.IPC_TIMEOUTS["memory"],
        )

    def add_clarification(
        self,
        key: str,
        question: str,
        answer: str,
        *,
        recorded_at: str,
        source_message: int,
    ) -> dict[str, Any]:
        return self._ipc.request(
            "add_clarification",
            {
                "key": key,
                "value": {"question": question, "answer": answer},
                "recorded_at": recorded_at,
                "source_message": source_message,
            },
            timeout=chat_config.IPC_TIMEOUTS["memory"],
        )

    def set_status(self, status: str, *, recorded_at: str, source_message: int) -> dict[str, Any]:
        return self._ipc.request(
            "set_status",
            {
                "status": status,
                "recorded_at": recorded_at,
                "source_message": source_message,
            },
            timeout=chat_config.IPC_TIMEOUTS["memory"],
        )

    def complete(self, *, recorded_at: str) -> dict[str, Any]:
        return self._ipc.request(
            "complete",
            {"recorded_at": recorded_at},
            timeout=chat_config.IPC_TIMEOUTS["memory"],
        )

    def close(self) -> None:
        self._ipc.close()

    def __enter__(self) -> "MemoryWorkerClient":
        self.open()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()
