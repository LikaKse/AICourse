"""Общие offline-фикстуры для тестов Day28 M1."""

from __future__ import annotations

from backends import json_payload
from models import (
    EvidenceGroup,
    FactGroup,
    Question,
    RetrievedChunk,
    SourceChunk,
)


def make_chunk(
    chunk_id: str = "chunk-1",
    *,
    text: str = (
        "Локальная языковая модель работает на компьютере пользователя "
        "и не требует облачного API."
    ),
    source: str = "gemini-task20/README.md",
    section: str = "День 20. Orchestration MCP",
    line_start: int = 1,
    line_end: int = 5,
    ordinal: int = 0,
) -> SourceChunk:
    return SourceChunk(
        chunk_id=chunk_id,
        document_id=f"doc-{source}",
        source=source,
        title="Тестовый документ",
        format="markdown",
        section=section,
        section_path=(section,),
        chunk_type="paragraph",
        text=text,
        context_header="",
        char_start=0,
        char_end=len(text),
        line_start=line_start,
        line_end=line_end,
        token_count=max(1, len(text.split())),
        token_limit=508,
        ordinal=ordinal,
    )


def make_retrieved(chunk: SourceChunk, *, rank: int = 1, score: float = 0.9) -> RetrievedChunk:
    return RetrievedChunk(rank=rank, score=score, chunk=chunk)


def make_question(
    question_id: str = "q_test",
    *,
    text: str = "Что такое локальная модель?",
    expected_source: str = "gemini-task20/README.md",
    required: tuple[FactGroup, ...] | None = None,
) -> Question:
    facts = required or (
        FactGroup(id="local", all_of=("локальная", "компьютере")),
    )
    return Question(
        id=question_id,
        category="test",
        question=text,
        expected_answer="Локальная модель работает на компьютере.",
        expected_source=expected_source,
        expected_section="День 20. Orchestration MCP",
        evidence_groups=(
            EvidenceGroup(name="local", all_of=("локальная", "компьютере")),
        ),
        required_facts=facts,
        forbidden=("облачного api",),
    )


def model_json(
    answer: str,
    quotes: list[dict[str, str]] | None = None,
    *,
    abstained: bool = False,
) -> str:
    return json_payload(answer, quotes or [], abstained=abstained)


def quote(text: str, label: str = "S1") -> dict[str, str]:
    return {"text": text, "source_label": label}
