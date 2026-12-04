"""Prompts for Day24. Evaluation fields are never included."""

from __future__ import annotations

import hashlib

import settings
from models import LLMRequest, RetrievedEvidence

RAG_SYSTEM = (
    "Ты отвечаешь только по предоставленному контексту. Каждый фрагмент помечен "
    "[S1], [S2] и т.д. Верни СТРОГО один JSON-объект без markdown и пояснений:\n"
    '{"answer": "текст ответа со ссылками [S1]", "abstained": false, '
    '"quotes": [{"text": "дословная цитата", "source_label": "S1"}]}\n'
    "Правила:\n"
    "1. Не используй внешние знания.\n"
    "2. Цитаты должны быть дословными фрагментами указанного фрагмента, "
    "включая регистр и пунктуацию.\n"
    "3. Не придумывай source, section, chunk_id и номера источников.\n"
    "4. Если в контексте нет ответа, верни abstained=true, пустые quotes и текст: "
    f'"{settings.REFUSAL_TEMPLATE}".\n'
    "5. Если ответа нет, не создавай фиктивные цитаты и источники."
)


def build_context(evidence: list[RetrievedEvidence]) -> str:
    blocks: list[str] = []
    for item in evidence:
        blocks.append(
            "\n".join(
                [
                    f"[S{item.rank}]",
                    f"source: {item.chunk.source}",
                    f"section: {item.chunk.section}",
                    f"lines: {item.chunk.line_start}-{item.chunk.line_end}",
                    "",
                    item.chunk.text,
                ]
            )
        )
    return "\n\n".join(blocks)


def build_request(
    *,
    question_id: str,
    question: str,
    evidence: list[RetrievedEvidence],
) -> LLMRequest:
    context = build_context(evidence) if evidence else "(контекст не найден)"
    prompt = f"Контекст:\n{context}\n\nВопрос:\n{question}\n\nОтвет:"
    return LLMRequest(
        system_instruction=RAG_SYSTEM,
        user_prompt=prompt,
        model="fake-deterministic",
        temperature=0.0,
        max_output_tokens=1024,
        metadata={"question_id": question_id},
    )


def prompt_sha256(prompt: str) -> str:
    return hashlib.sha256(prompt.encode("utf-8")).hexdigest()
