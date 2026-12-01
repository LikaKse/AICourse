"""Нормализация текста и позиционные утилиты."""

from __future__ import annotations

import bisect
import re
from dataclasses import dataclass

ABBREVIATIONS = {
    "т.е.",
    "т.д.",
    "т.п.",
    "г.",
    "гг.",
    "рис.",
    "см.",
    "др.",
    "пр.",
    "e.g.",
    "i.e.",
    "etc.",
    "mr.",
    "mrs.",
    "dr.",
    "vs.",
}

SENTENCE_END = re.compile(r"[.!?…]+[»\"')\]]*\s+")


def normalize_text(raw: str) -> str:
    text = raw.replace("\ufeff", "")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = [line.rstrip() for line in text.split("\n")]
    text = "\n".join(lines)
    if text and not text.endswith("\n"):
        text += "\n"
    return text


@dataclass(frozen=True)
class LineIndex:
    line_starts: tuple[int, ...]
    text_length: int

    @classmethod
    def from_text(cls, text: str) -> "LineIndex":
        starts = [0]
        for idx, char in enumerate(text):
            if char == "\n":
                starts.append(idx + 1)
        return cls(tuple(starts), len(text))

    def line_for_char(self, offset: int) -> int:
        if not self.line_starts:
            return 1
        offset = max(0, min(offset, self.text_length))
        return bisect.bisect_right(self.line_starts, offset)

    def line_span(self, start: int, end: int) -> tuple[int, int]:
        return self.line_for_char(start), self.line_for_char(max(start, end - 1))


def sentence_spans(text: str, start: int = 0, end: int | None = None) -> list[tuple[int, int]]:
    """Простое разбиение прозы на предложения с учётом частых сокращений."""
    end = len(text) if end is None else end
    segment = text[start:end]
    if not segment.strip():
        return []
    spans: list[tuple[int, int]] = []
    cursor = 0
    for match in SENTENCE_END.finditer(segment):
        cut = match.end()
        before = segment[cursor:match.start()].strip().lower()
        next_char = segment[cut:cut + 1]
        if next_char and not (next_char.isupper() or next_char.isdigit() or next_char in "«\"'("):
            continue
        if any(before.endswith(abbr) for abbr in ABBREVIATIONS):
            continue
        if cut > cursor:
            spans.append((start + cursor, start + cut))
            cursor = cut
    if cursor < len(segment):
        spans.append((start + cursor, start + len(segment)))
    return [(a, b) for a, b in spans if text[a:b].strip()]


def merge_intervals(intervals: list[tuple[int, int]]) -> list[tuple[int, int]]:
    if not intervals:
        return []
    ordered = sorted((max(0, a), max(0, b)) for a, b in intervals if b > a)
    merged: list[tuple[int, int]] = []
    for start, end in ordered:
        if not merged or start > merged[-1][1]:
            merged.append((start, end))
        else:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
    return merged


def union_length(intervals: list[tuple[int, int]]) -> int:
    return sum(end - start for start, end in merge_intervals(intervals))
