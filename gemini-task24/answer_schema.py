"""Strict model-output schema and final answer validation."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

import settings
from models import AnswerEnvelope, RetrievedEvidence, SourceRef

LABEL_RE = re.compile(r"\[S(\d+)\]")


class SchemaError(ValueError):
    pass


@dataclass(frozen=True)
class ModelQuote:
    text: str
    source_label: str


@dataclass(frozen=True)
class ModelPayload:
    answer: str
    abstained: bool
    quotes: tuple[ModelQuote, ...]


def parse_model_payload(text: str) -> ModelPayload:
    raw = (text or "").strip()
    if not raw:
        raise SchemaError("empty model output")
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise SchemaError(f"invalid JSON: {exc}") from exc
    if not isinstance(payload, dict):
        raise SchemaError("top-level JSON must be an object")
    expected = {"answer", "abstained", "quotes"}
    extra = set(payload) - expected
    missing = expected - set(payload)
    if extra:
        raise SchemaError(f"extra keys: {sorted(extra)}")
    if missing:
        raise SchemaError(f"missing keys: {sorted(missing)}")
    if not isinstance(payload["answer"], str) or not payload["answer"].strip():
        raise SchemaError("answer must be a non-empty string")
    if not isinstance(payload["abstained"], bool):
        raise SchemaError("abstained must be bool")
    if not isinstance(payload["quotes"], list):
        raise SchemaError("quotes must be a list")
    quotes: list[ModelQuote] = []
    for index, item in enumerate(payload["quotes"]):
        if not isinstance(item, dict):
            raise SchemaError(f"quote[{index}] must be an object")
        if set(item) != {"text", "source_label"}:
            raise SchemaError(
                f"quote[{index}] must contain exactly text and source_label"
            )
        if not isinstance(item["text"], str) or not item["text"].strip():
            raise SchemaError(f"quote[{index}].text must be non-empty")
        if not isinstance(item["source_label"], str) or not re.fullmatch(
            r"S\d+", item["source_label"]
        ):
            raise SchemaError(f"quote[{index}].source_label must be S<number>")
        quotes.append(
            ModelQuote(text=item["text"], source_label=item["source_label"])
        )
    return ModelPayload(
        answer=payload["answer"],
        abstained=payload["abstained"],
        quotes=tuple(quotes),
    )


def extract_labels(answer: str) -> list[str]:
    return [f"S{number}" for number in LABEL_RE.findall(answer)]


def is_refusal(answer: str) -> bool:
    normalized = " ".join(answer.casefold().split())
    return (
        "не знаю" in normalized
        and ("уточните" in normalized or "уточнить" in normalized)
        and "[s" not in normalized
    )


def build_source_refs(
    labels: list[str],
    evidence: list[RetrievedEvidence],
) -> list[SourceRef]:
    by_label = {f"S{item.rank}": item for item in evidence}
    result: list[SourceRef] = []
    seen: set[str] = set()
    for label in labels:
        if label in seen:
            continue
        seen.add(label)
        item = by_label.get(label)
        if item is None:
            raise SchemaError(f"unknown source label: {label}")
        result.append(
            SourceRef(
                label=label,
                source=item.chunk.source,
                section=item.chunk.section,
                chunk_id=item.chunk.chunk_id,
                document_id=item.chunk.document_id,
                line_start=item.chunk.line_start,
                line_end=item.chunk.line_end,
                rank=item.rank,
                score=item.score,
            )
        )
    return result


def validate_envelope(envelope: AnswerEnvelope) -> list[str]:
    errors: list[str] = []
    if envelope.schema_version != settings.SCHEMA_VERSION:
        errors.append("wrong schema_version")
    if not envelope.question_id:
        errors.append("empty question_id")
    if not envelope.answer.strip():
        errors.append("empty answer")
    if envelope.abstained:
        if envelope.sources:
            errors.append("abstained answer has sources")
        if envelope.quotes:
            errors.append("abstained answer has quotes")
        if not is_refusal(envelope.answer):
            errors.append("abstained answer does not match refusal template")
    else:
        if not envelope.sources:
            errors.append("non-abstained answer has no sources")
        if not envelope.quotes:
            errors.append("non-abstained answer has no verified quotes")
        labels = extract_labels(envelope.answer)
        if not labels:
            errors.append("non-abstained answer has no source labels")
        source_labels = {item.label for item in envelope.sources}
        if any(label not in source_labels for label in labels):
            errors.append("answer references a label absent from sources")
        quote_labels = {item.source_label for item in envelope.quotes}
        if any(label not in quote_labels for label in labels):
            errors.append("answer label has no verified quote")
        for quote in envelope.quotes:
            if not quote.verification.matched:
                errors.append(f"{quote.quote_id}: unverified quote in final envelope")
            if quote.verification.coordinate_space != settings.NORMALIZER_VERSION:
                errors.append(f"{quote.quote_id}: wrong coordinate space")
    return errors


def abstention_envelope_fields(reason: str, stage: str) -> dict[str, Any]:
    return {
        "reason": reason,
        "stage": stage,
        "message": settings.REFUSAL_TEMPLATE,
    }
