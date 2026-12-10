"""Prompt-сборка Day28 M1.

Оценочные поля датасета сюда не попадают.
"""

from __future__ import annotations

import hashlib

from models import ContextItem

RAG_POLICY = (
    "Ты отвечаешь только по предоставленному контексту.\n"
    "Верни СТРОГО один JSON-объект без markdown и пояснений:\n"
    '{"answer":"текст ответа со ссылками [S1]","abstained":false,'
    '"quotes":[{"text":"дословная цитата","source_label":"S1"}]}\n'
    "Правила:\n"
    "1. Не используй внешние знания.\n"
    "2. Цитаты должны быть дословными фрагментами указанного фрагмента.\n"
    "3. Не придумывай source, section, chunk_id и номера источников.\n"
    "4. Если в контексте нет ответа, верни abstained=true, пустые quotes и отказ.\n"
    "5. Каждая ссылка [Sx] в answer должна иметь подтверждённую цитату."
)

NO_CONTEXT = "(контекст не найден)"


def format_evidence(item: ContextItem) -> str:
    chunk = item.chunk
    return "\n".join(
        [
            f"[{item.label}]",
            f"source: {chunk.source}",
            f"section: {chunk.section}",
            f"lines: {chunk.line_start}-{chunk.line_end}",
            "",
            chunk.text,
        ]
    )


def build_user_prompt(question: str, evidence: tuple[ContextItem, ...] | list[ContextItem]) -> str:
    blocks = [format_evidence(item) for item in evidence]
    context = "\n\n".join(blocks) if blocks else NO_CONTEXT
    if len(context) > 1_000_000:
        raise ValueError("context exceeds MAX_PROMPT_CHARS")
    return (
        f"{RAG_POLICY}\n\n"
        f"Контекст:\n{context}\n\n"
        f"Вопрос:\n{question}\n\n"
        "Ответ:"
    )


def build_retry_user_prompt(
    question: str,
    evidence: tuple[ContextItem, ...] | list[ContextItem],
    reason: str,
) -> str:
    base = build_user_prompt(question, evidence)
    return (
        base
        + "\n\nПредыдущая попытка не прошла проверку: "
        + reason
        + ". Верни только исправленный JSON-объект по схеме."
    )


def prompt_sha256(prompt: str) -> str:
    return hashlib.sha256(prompt.encode("utf-8")).hexdigest()
