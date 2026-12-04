"""Task memory Day25: логические поля Day11/12 поверх Day15 через MemoryWorker."""

from __future__ import annotations

import re
from typing import Any

import chat_config
from clients.memory_client import MemoryWorkerClient
from models25 import TaskMemorySnapshot

GOAL_RE = re.compile(r"(?i)^(?:хочу|нужно|цель|задача)\s*[:\-]?\s*(.+)$")
NEW_GOAL_RE = re.compile(r"(?i)^(?:новая\s+)?цель\s*[:\-]\s*(.+)$")
CONSTRAINT_RE = re.compile(r"(?i)(?:ограничение|без|нельзя)\s*[:\-]?\s*([^.;\n]+)")
CLARIFICATION_RE = re.compile(r"(?i)^уточняю\s*[:\-]\s*(.+)$")
STATUS_RE = re.compile(r"(?i)^статус\s*[:\-]\s*(planning|in_progress|blocked|done|планирование|в работе|заблокирована|завершена)$")
STATUS_MAP = {
    "planning": "planning",
    "планирование": "planning",
    "in_progress": "in_progress",
    "в работе": "in_progress",
    "blocked": "blocked",
    "заблокирована": "blocked",
    "done": "done",
    "завершена": "done",
}


def _normalize(text: str) -> str:
    return " ".join(text.casefold().split())


class TaskMemory:
    def __init__(
        self,
        client: MemoryWorkerClient | None = None,
        *,
        task_id: str = chat_config.TASK_ID,
        state_dir=chat_config.DAY15_MEMORY_STATE,
    ) -> None:
        self.client = client or MemoryWorkerClient(state_dir=state_dir)
        self.task_id = task_id
        self._snapshot: TaskMemorySnapshot | None = None
        self._constraint_counter = 0
        self._clarification_counter = 0

    def open(self) -> TaskMemorySnapshot:
        raw = self.client.open(self.task_id)
        self._snapshot = self._from_raw(raw)
        self._sync_counters()
        return self._snapshot

    def snapshot(self) -> TaskMemorySnapshot:
        raw = self.client.snapshot()
        self._snapshot = self._from_raw(raw)
        self._sync_counters()
        return self._snapshot

    def _sync_counters(self) -> None:
        if self._snapshot is None:
            return
        self._constraint_counter = max(
            len(self._snapshot.constraints), self._constraint_counter
        )
        self._clarification_counter = max(
            len(self._snapshot.clarifications), self._clarification_counter
        )

    @staticmethod
    def _from_raw(raw: dict[str, Any]) -> TaskMemorySnapshot:
        return TaskMemorySnapshot(
            goal=raw.get("goal"),
            constraints=tuple(str(item) for item in raw.get("constraints", [])),
            clarifications=tuple(raw.get("clarifications", [])),
            status=str(raw.get("status", "planning")),
            rendered=str(raw.get("rendered", "")),
            revision=raw.get("revision"),
        )

    def _goal_already_same(self, goal: str) -> bool:
        snapshot = self._snapshot or self.snapshot()
        return bool(snapshot.goal) and _normalize(snapshot.goal) == _normalize(goal)

    def update_from_message(
        self,
        user_text: str,
        *,
        assistant_text: str | None,
        message_no: int,
        timestamp: str,
    ) -> TaskMemorySnapshot:
        snapshot = self._snapshot or self.snapshot()
        stripped = user_text.strip()
        if not stripped:
            return snapshot

        goal = self._extract_goal(stripped, snapshot)
        if goal and not self._goal_already_same(goal):
            raw = self.client.set_goal(
                goal,
                recorded_at=timestamp,
                source_message=message_no,
            )
            self._snapshot = self._from_raw(raw["snapshot"])

        constraints = self._extract_constraints(stripped)
        existing = {_normalize(item) for item in self._snapshot.constraints}
        for value in constraints:
            if _normalize(value) in existing:
                continue
            self._constraint_counter += 1
            raw = self.client.add_constraint(
                f"constraint.{self._constraint_counter}",
                value,
                recorded_at=timestamp,
                source_message=message_no,
            )
            self._snapshot = self._from_raw(raw["snapshot"])
            existing.add(_normalize(value))

        clarification = self._extract_clarification(stripped, assistant_text)
        if clarification is not None:
            self._clarification_counter += 1
            question, answer = clarification
            raw = self.client.add_clarification(
                f"clarification.{self._clarification_counter}",
                question,
                answer,
                recorded_at=timestamp,
                source_message=message_no,
            )
            self._snapshot = self._from_raw(raw["snapshot"])

        status = self._extract_status(stripped, snapshot)
        if status and status != self._snapshot.status:
            raw = self.client.set_status(
                status,
                recorded_at=timestamp,
                source_message=message_no,
            )
            self._snapshot = self._from_raw(raw["snapshot"])

        return self._snapshot

    def _extract_goal(self, text: str, snapshot: TaskMemorySnapshot) -> str | None:
        match = NEW_GOAL_RE.match(text) or GOAL_RE.match(text)
        if not match:
            return None
        value = match.group(1).strip(" .")
        if not value:
            return None
        if snapshot.goal and "новая цель" not in text.casefold():
            # Явное «зафиксируй цель» с тем же текстом не должно перезаписывать.
            if _normalize(value) == _normalize(snapshot.goal):
                return None
            if "цель" not in text.casefold()[:20]:
                return None
        return value

    @staticmethod
    def _extract_constraints(text: str) -> list[str]:
        result: list[str] = []
        for match in CONSTRAINT_RE.finditer(text):
            value = match.group(1).strip(" .")
            if len(value) >= 3 and value not in result:
                result.append(value)
        return result

    @staticmethod
    def _extract_clarification(
        text: str, assistant_text: str | None
    ) -> tuple[str, str] | None:
        match = CLARIFICATION_RE.match(text)
        if match:
            answer = match.group(1).strip()
            question = (
                assistant_text.strip()
                if assistant_text and assistant_text.strip().endswith("?")
                else "уточнение"
            )
            return question, answer
        if assistant_text and assistant_text.strip().endswith("?") and len(text) <= 200:
            if text.casefold().startswith(("да", "нет", "верно", "неверно")):
                return assistant_text.strip(), text.strip()
        return None

    @staticmethod
    def _extract_status(text: str, snapshot: TaskMemorySnapshot) -> str | None:
        match = STATUS_RE.match(text.strip())
        if match:
            return STATUS_MAP.get(match.group(1).casefold(), match.group(1).casefold())
        lowered = text.casefold()
        if "готово" in lowered or "завершен" in lowered or "завершён" in lowered:
            return "done"
        if snapshot.status == "planning" and len(text.split()) >= 3:
            return "in_progress"
        return None

    def close(self) -> None:
        self.client.close()

    def __enter__(self) -> "TaskMemory":
        self.open()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()
