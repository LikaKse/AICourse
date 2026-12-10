"""Строгая JSON-схема и парсинг ответа модели.

Модель возвращает только answer/abstained/quotes. source/section/chunk_id
добавляет harness из retrieval, поэтому модель не может их придумать.
"""

from __future__ import annotations

import json
import re

import settings
from models import ModelPayload, ModelQuote

LABEL_RE = re.compile(r"\[S(\d+)\]")


class SchemaError(ValueError):
    """Ответ модели не соответствует строгой схеме."""


MODEL_JSON_SCHEMA = {
    "type": "object",
    "properties": {
        "answer": {"type": "string"},
        "abstained": {"type": "boolean"},
        "quotes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "source_label": {"type": "string"},
                },
                "required": ["text", "source_label"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["answer", "abstained", "quotes"],
    "additionalProperties": False,
}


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
        label = item["source_label"]
        if not isinstance(label, str) or not re.fullmatch(r"S[1-9]\d*", label):
            raise SchemaError(f"quote[{index}].source_label must be S<n>")
        quotes.append(ModelQuote(text=item["text"], source_label=label))
    return ModelPayload(
        answer=payload["answer"],
        abstained=payload["abstained"],
        quotes=tuple(quotes),
    )


def extract_labels(answer: str) -> tuple[str, ...]:
    return tuple(dict.fromkeys(f"S{number}" for number in LABEL_RE.findall(answer)))


def normalize_text(text: str) -> str:
    return " ".join(text.casefold().split())


def is_refusal(answer: str) -> bool:
    normalized = normalize_text(answer)
    refusal = normalize_text(settings.REFUSAL_TEMPLATE)
    if normalized == refusal:
        return True
    return (
        "не знаю" in normalized
        and ("уточните" in normalized or "уточнить" in normalized)
        and "[s" not in normalized
    )
