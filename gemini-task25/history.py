"""История диалога: отдельно от task memory и RAG context."""

from __future__ import annotations

import json
from pathlib import Path

import chat_config
from models25 import ChatMessage


class DialogueHistory:
    def __init__(self, path: str | Path | None = None, *, window: int = chat_config.HISTORY_WINDOW):
        if window < 0:
            raise ValueError("window должен быть >= 0")
        self.path = Path(path) if path is not None else None
        self.window = window
        self.messages: list[ChatMessage] = []
        self._counter = 0
        self.load()

    def load(self) -> None:
        if self.path is None or not self.path.is_file():
            return
        rows = [
            json.loads(line)
            for line in self.path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        self.messages = [
            ChatMessage(
                role=str(row["role"]),
                text=str(row["text"]),
                message_no=int(row["message_no"]),
            )
            for row in rows
        ]
        self._counter = max((item.message_no for item in self.messages), default=0)

    def save(self) -> None:
        if self.path is None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            "\n".join(json.dumps(item.to_dict(), ensure_ascii=False) for item in self.messages)
            + "\n",
            encoding="utf-8",
        )

    def add(self, role: str, text: str) -> ChatMessage:
        if role not in {"user", "assistant"}:
            raise ValueError("role должен быть user или assistant")
        if not isinstance(text, str) or not text.strip():
            raise ValueError("text не должен быть пустым")
        self._counter += 1
        message = ChatMessage(role=role, text=text, message_no=self._counter)
        self.messages.append(message)
        self.save()
        return message

    def recent(self, *, limit: int | None = None) -> list[ChatMessage]:
        count = self.window if limit is None else max(0, limit)
        if not count:
            return []
        return list(self.messages[-count:])

    def last_assistant_text(self) -> str | None:
        for item in reversed(self.messages):
            if item.role == "assistant":
                return item.text
        return None

    def render(self, *, limit: int | None = None) -> str:
        lines = []
        for item in self.recent(limit=limit):
            role = "Пользователь" if item.role == "user" else "Ассистент"
            lines.append(f"{role}: {item.text}")
        return "\n".join(lines)

    def __len__(self) -> int:
        return len(self.messages)
