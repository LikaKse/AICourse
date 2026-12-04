"""Offline ChatLLM: детерминированные ответы без внешних API."""

from __future__ import annotations

import json
import re
from typing import Callable, Protocol

import chat_config

CONTEXT_RE = re.compile(
    r"\[S(\d+)\]\n"
    r"source: (.*?)\n"
    r"section: (.*?)\n"
    r"lines: (.*?)\n\n"
    r"(.*?)(?=\n\n\[S\d+\]\n|\n\n\[CURRENT QUESTION\]|\n\nВопрос:|\Z)",
    re.DOTALL,
)
SPLIT_RE = re.compile(r"(?<=[.!?])\s+|\n+")


class ChatLLM(Protocol):
    provider: str

    def generate(self, prompt: str, *, question: str) -> str: ...


def _payload(answer: str, quotes: list[dict[str, str]], abstained: bool = False) -> str:
    return json.dumps(
        {"answer": answer, "abstained": abstained, "quotes": quotes},
        ensure_ascii=False,
    )


def abstention_payload() -> str:
    return _payload(chat_config.REFUSAL_TEMPLATE, [], True)


def _tokens(text: str) -> set[str]:
    return {item.casefold() for item in re.findall(r"[A-Za-zА-Яа-яЁё0-9_.-]+", text)}


class ExtractiveChatLLM:
    """Выбирает дословные предложения из RAG context, без внешних знаний."""

    provider = "fake-extractive"

    def generate(self, prompt: str, *, question: str) -> str:
        blocks = []
        for match in CONTEXT_RE.finditer(prompt):
            blocks.append(
                {
                    "label": f"S{match.group(1)}",
                    "text": match.group(5),
                }
            )
        query_tokens = _tokens(question)
        candidates: list[tuple[int, int, int, str, str]] = []
        for block_index, block in enumerate(blocks):
            for position, sentence in enumerate(SPLIT_RE.split(block["text"])):
                sentence = sentence.strip()
                if len(sentence) < chat_config.MIN_QUOTE_CHARS:
                    continue
                score = len(query_tokens & _tokens(sentence))
                if score:
                    candidates.append((score, block_index, position, sentence, block["label"]))
        candidates.sort(key=lambda item: (-item[0], item[1], item[2]))
        if not candidates:
            return abstention_payload()
        selected: list[tuple[str, str]] = []
        seen: set[str] = set()
        total = 0
        for _, _, _, sentence, label in candidates:
            key = " ".join(sentence.casefold().split())
            if key in seen:
                continue
            if selected and total + len(sentence) > 700:
                continue
            selected.append((sentence, label))
            seen.add(key)
            total += len(sentence)
            if len(selected) >= 3:
                break
        answer_parts = [f"{sentence} [{label}]" for sentence, label in selected]
        quotes = [{"text": sentence, "source_label": label} for sentence, label in selected]
        return _payload(" ".join(answer_parts), quotes)


class FakeChatLLM:
    """Тестовый двойник: ответ по question_id или callable."""

    def __init__(
        self,
        responses: dict[str, str] | None = None,
        *,
        fn: Callable[[str, str], str] | None = None,
        provider: str = "fake-chat",
    ) -> None:
        self.responses = responses or {}
        self.fn = fn
        self.provider = provider
        self.prompts: list[str] = []

    def generate(self, prompt: str, *, question: str) -> str:
        self.prompts.append(prompt)
        if self.fn is not None:
            return self.fn(question, prompt)
        return self.responses.get(question, abstention_payload())
