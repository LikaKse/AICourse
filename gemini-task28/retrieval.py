"""Retrieval-интерфейсы M1.

E5/cosine будет в M2. Здесь только:
* StaticRetriever для детерминированных offline-тестов;
* LexicalRetriever для offline dry-run/demo по полным чанкам Day21.

LexicalRetriever — не E5 и не оценка качества retrieval.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Protocol

from models import Question, RetrievedChunk, SourceChunk

TOKEN_RE = re.compile(r"[A-Za-zА-Яа-яЁё0-9_]+")


class Retriever(Protocol):
    def retrieve(
        self, question: Question | str, *, top_k: int = 5
    ) -> list[RetrievedChunk]: ...


def question_text(question: Question | str) -> str:
    return question.question if isinstance(question, Question) else str(question)


def normalize_tokens(text: str) -> list[str]:
    return [item.casefold() for item in TOKEN_RE.findall(text)]


def dedupe_chunks(chunks: Sequence[RetrievedChunk]) -> list[RetrievedChunk]:
    seen: set[tuple[str, int, int]] = set()
    result: list[RetrievedChunk] = []
    for item in chunks:
        key = (item.chunk.source, item.chunk.char_start, item.chunk.char_end)
        if key in seen:
            continue
        seen.add(key)
        result.append(item)
    return result


class StaticRetriever:
    """Возвращает заранее заданные чанки; полезен для тестов pipeline."""

    def __init__(
        self,
        by_question: Mapping[str, Sequence[RetrievedChunk]],
        *,
        default: Sequence[RetrievedChunk] | None = None,
    ) -> None:
        self.by_question = by_question
        self.default = list(default or [])

    def retrieve(
        self, question: Question | str, *, top_k: int = 5
    ) -> list[RetrievedChunk]:
        key = question.id if isinstance(question, Question) else str(question)
        items = list(self.by_question.get(key, self.default))
        return items[:top_k]


class LexicalRetriever:
    """Детерминированный offline-retrieval по пересечению слов.

    Это только M1-заглушка для demo/test, не E5 и не метрика качества.
    """

    def __init__(self, chunks: Sequence[SourceChunk]) -> None:
        self.chunks = list(chunks)

    def retrieve(
        self, question: Question | str, *, top_k: int = 5
    ) -> list[RetrievedChunk]:
        query_tokens = set(normalize_tokens(question_text(question)))
        scored: list[tuple[float, str, SourceChunk]] = []
        for chunk in self.chunks:
            chunk_tokens = set(normalize_tokens(chunk.text))
            overlap = len(query_tokens & chunk_tokens)
            if not query_tokens:
                score = 0.0
            else:
                score = overlap / len(query_tokens)
            scored.append((score, chunk.chunk_id, chunk))
        scored.sort(key=lambda item: (-item[0], item[1]))
        candidates = [
            RetrievedChunk(rank=index + 1, score=score, chunk=chunk)
            for index, (score, _, chunk) in enumerate(scored)
        ]
        return dedupe_chunks(candidates)[:top_k]
