"""Memory worker: изолированный Day15 MemoryService для task memory."""

from __future__ import annotations

import argparse
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from workers.base_worker import WorkerError, run_worker  # noqa: E402

import chat_config  # noqa: E402


def _load_day15():
    if str(chat_config.DAY15_ROOT) not in sys.path:
        sys.path.insert(0, str(chat_config.DAY15_ROOT))
    from memory.reader import MemoryReader  # type: ignore
    from memory.service import MemoryService  # type: ignore
    from memory.store import MemoryStore  # type: ignore

    return MemoryReader, MemoryService, MemoryStore


class MemoryHandler:
    def __init__(self) -> None:
        self.MemoryReader, self.MemoryService, self.MemoryStore = _load_day15()
        self.store = None
        self.service = None
        self.reader = None
        self.task_id: str | None = None
        self.state_dir: Path | None = None

    def _check_state_dir(self, value: str) -> Path:
        path = Path(value).expanduser().resolve()
        allowed = chat_config.STATE_DIR.resolve()
        try:
            path.relative_to(allowed)
        except ValueError as exc:
            raise WorkerError(
                "STATE_PATH_FORBIDDEN",
                f"state_dir должен быть внутри {allowed}: {path}",
            ) from exc
        return path

    def _require_open(self):
        if self.store is None or self.service is None or self.reader is None:
            raise WorkerError("MEMORY_NOT_OPEN", "memory worker не открыт")
        if self.task_id is None:
            raise WorkerError("MEMORY_NOT_OPEN", "task_id не задан")
        return self.store, self.service, self.reader

    def dispatch(self, op: str, payload: dict) -> dict:
        if op == "health":
            return self.health()
        if op == "open":
            return self.open(payload)
        if op == "snapshot":
            return self.snapshot()
        if op == "set_goal":
            return self.set_goal(payload)
        if op == "add_constraint":
            return self.add_constraint(payload)
        if op == "add_clarification":
            return self.add_clarification(payload)
        if op == "set_status":
            return self.set_status(payload)
        if op == "complete":
            return self.complete(payload)
        raise WorkerError("UNKNOWN_OP", f"неизвестная операция {op!r}")

    def health(self) -> dict:
        return {
            "status": "ok",
            "opened": self.store is not None,
            "state_dir": str(self.state_dir) if self.state_dir else None,
            "task_id": self.task_id,
            "revision": self.store.load().revision if self.store is not None else None,
        }

    def open(self, payload: dict) -> dict:
        state_dir = payload.get("state_dir")
        task_id = payload.get("task_id")
        if not isinstance(state_dir, str) or not state_dir:
            raise WorkerError("PROTOCOL_INVALID", "state_dir обязателен")
        if not isinstance(task_id, str) or not task_id:
            raise WorkerError("PROTOCOL_INVALID", "task_id обязателен")
        path = self._check_state_dir(state_dir)
        self.state_dir = path
        self.task_id = task_id
        self.store = self.MemoryStore(path)
        self.service = self.MemoryService(self.store)
        self.reader = self.MemoryReader(self.store)
        return self.snapshot()

    def snapshot(self) -> dict:
        _store, _service, reader = self._require_open()
        context = reader.context(self.task_id)
        facts = {fact.key: fact.value for fact in context.temporary}
        constraints = tuple(
            value for key, value in sorted(facts.items()) if key.startswith("constraint.")
        )
        clarifications = tuple(
            value
            for key, value in sorted(facts.items())
            if key.startswith("clarification.")
        )
        revision = self.store.load().revision
        return {
            "task_id": self.task_id,
            "goal": facts.get("goal"),
            "constraints": list(constraints),
            "clarifications": list(clarifications),
            "status": facts.get("status", "planning"),
            "rendered": context.render(),
            "revision": revision,
        }

    def _set(self, key: str, value, recorded_at, source_message, source="user") -> dict:
        _store, service, _reader = self._require_open()
        when = (
            datetime.fromisoformat(recorded_at)
            if isinstance(recorded_at, str) and recorded_at
            else None
        )
        result = service.set_temporary(
            self.task_id,
            key,
            value,
            recorded_at=when,
            source=source,
            reason=f"source_message={source_message}",
        )
        if result.status not in {"applied", "unchanged", "confirmed"}:
            raise WorkerError(
                "MEMORY_WRITE_REJECTED",
                f"{key}: {result.status}",
            )
        return {"result": result.status, "snapshot": self.snapshot()}

    def set_goal(self, payload: dict) -> dict:
        goal = payload.get("goal")
        if not isinstance(goal, str) or not goal.strip():
            raise WorkerError("PROTOCOL_INVALID", "goal обязателен")
        return self._set("goal", goal.strip(), payload.get("recorded_at"), payload.get("source_message"))

    def add_constraint(self, payload: dict) -> dict:
        value = payload.get("value")
        key = payload.get("key")
        if not isinstance(value, str) or not value.strip():
            raise WorkerError("PROTOCOL_INVALID", "constraint value обязателен")
        if not isinstance(key, str) or not key.startswith("constraint."):
            raise WorkerError("PROTOCOL_INVALID", "key должен быть constraint.N")
        return self._set(key, value.strip(), payload.get("recorded_at"), payload.get("source_message"))

    def add_clarification(self, payload: dict) -> dict:
        value = payload.get("value")
        key = payload.get("key")
        if not isinstance(value, dict) or not value.get("question") or not value.get("answer"):
            raise WorkerError("PROTOCOL_INVALID", "clarification value обязателен")
        if not isinstance(key, str) or not key.startswith("clarification."):
            raise WorkerError("PROTOCOL_INVALID", "key должен быть clarification.N")
        return self._set(key, value, payload.get("recorded_at"), payload.get("source_message"))

    def set_status(self, payload: dict) -> dict:
        status = payload.get("status")
        if status not in {"planning", "in_progress", "blocked", "done"}:
            raise WorkerError("PROTOCOL_INVALID", "неверный status")
        return self._set("status", status, payload.get("recorded_at"), payload.get("source_message"))

    def complete(self, payload: dict) -> dict:
        _store, service, _reader = self._require_open()
        when = payload.get("recorded_at")
        completed_at = datetime.fromisoformat(when) if isinstance(when, str) and when else None
        result = service.complete_task(
            self.task_id,
            completed_at=completed_at,
            source="user",
            reason="task completed",
        )
        return {"result": result.status, "snapshot": self.snapshot()}


def main() -> int:
    _ = argparse.ArgumentParser(description="Day25 memory worker")
    handler = MemoryHandler()
    run_worker(handler)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
