"""Prompt'ы Day22. Expected answer и criteria здесь не используются."""

from __future__ import annotations

import hashlib

import settings
from models import LLMRequest, Question, RetrievedChunk

NO_RAG_SYSTEM = (
    "Ты отвечаешь на вопросы без доступа к базе знаний проекта. "
    "Используй только собственные знания. Если не знаешь точного ответа, "
    "скажи об этом прямо и не выдумывай факты."
)

RAG_SYSTEM = (
    "Ты отвечаешь на вопрос только по предоставленному контексту. "
    "Каждый фрагмент помечен [S1], [S2] и т.д. Если в контексте нет ответа, "
    "скажи, что в предоставленных фрагментах его нет. Не используй внешние "
    "знания и не выдумывай. Ссылайся на источники в формате [S1]."
)


def build_context(chunks: list[RetrievedChunk]) -> str:
    blocks: list[str] = []
    for index, chunk in enumerate(chunks, start=1):
        blocks.append(
            "\n".join(
                [
                    f"[S{index}]",
                    f"source: {chunk.source}",
                    f"section: {chunk.section}",
                    f"chunk_id: {chunk.chunk_id}",
                    f"lines: {chunk.line_start}-{chunk.line_end}",
                    "",
                    chunk.text,
                ]
            )
        )
    return "\n\n".join(blocks)


def build_prompt(question: Question, mode: str, chunks: list[RetrievedChunk] | None = None) -> str:
    if mode == "no-rag":
        return f"Вопрос:\n{question.question}\n\nОтвет:"
    if mode != "rag":
        raise ValueError(f"Неизвестный mode: {mode}")
    if not chunks:
        context = "(контекст не найден)"
    else:
        context = build_context(chunks)
    return f"Контекст:\n{context}\n\nВопрос:\n{question.question}\n\nОтвет:"


def build_request(question: Question, mode: str, chunks: list[RetrievedChunk] | None = None) -> LLMRequest:
    system = NO_RAG_SYSTEM if mode == "no-rag" else RAG_SYSTEM
    prompt = build_prompt(question, mode, chunks)
    return LLMRequest(
        system_instruction=system,
        user_prompt=prompt,
        model=settings.LLM_MODEL,
        temperature=settings.LLM_TEMPERATURE,
        top_p=settings.LLM_TOP_P,
        max_output_tokens=settings.LLM_MAX_OUTPUT_TOKENS,
        thinking_level=settings.LLM_THINKING_LEVEL,
        metadata={"question_id": question.id, "mode": mode},
    )


def prompt_sha256(prompt: str) -> str:
    return hashlib.sha256(prompt.encode("utf-8")).hexdigest()
