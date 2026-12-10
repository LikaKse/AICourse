"""Проверка источников и дословных цитат.

Цитата принимается только как точная подстрока текста указанного чанка после
нормализации пробелов/переносов. Это не fuzzy matching.
"""

from __future__ import annotations

import hashlib
import re

import settings
from models import (
    CitationValidation,
    ContextItem,
    ModelPayload,
    QuoteVerification,
    SourceRef,
    VerifiedQuote,
)
from schema import SchemaError, extract_labels, is_refusal


def normalize_for_quote(text: str) -> str:
    text = text.replace("\ufeff", "")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\u00a0", " ")
    text = re.sub(r"\s+", " ", text, flags=re.UNICODE)
    return text.strip()


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def verify_quote(
    quote_text: str,
    source_label: str,
    item: ContextItem | None,
) -> QuoteVerification:
    quote_norm = normalize_for_quote(quote_text)
    if not quote_norm:
        return QuoteVerification(
            matched=False,
            reason="empty",
            normalized_match_start=None,
            normalized_match_end=None,
            quote_sha256=_sha256(quote_text),
            chunk_text_sha256="",
        )
    if len(quote_norm) < settings.MIN_QUOTE_CHARS:
        return QuoteVerification(
            matched=False,
            reason="too_short",
            normalized_match_start=None,
            normalized_match_end=None,
            quote_sha256=_sha256(quote_text),
            chunk_text_sha256="" if item is None else _sha256(item.chunk.text),
        )
    if len(quote_norm) > settings.MAX_QUOTE_CHARS:
        return QuoteVerification(
            matched=False,
            reason="too_long",
            normalized_match_start=None,
            normalized_match_end=None,
            quote_sha256=_sha256(quote_text),
            chunk_text_sha256="" if item is None else _sha256(item.chunk.text),
        )
    if item is None:
        return QuoteVerification(
            matched=False,
            reason="unknown_source_label",
            normalized_match_start=None,
            normalized_match_end=None,
            quote_sha256=_sha256(quote_text),
            chunk_text_sha256="",
        )
    chunk_norm = normalize_for_quote(item.chunk.text)
    start = chunk_norm.find(quote_norm)
    if start < 0:
        return QuoteVerification(
            matched=False,
            reason="not_found",
            normalized_match_start=None,
            normalized_match_end=None,
            quote_sha256=_sha256(quote_text),
            chunk_text_sha256=_sha256(item.chunk.text),
        )
    return QuoteVerification(
        matched=True,
        reason="exact",
        normalized_match_start=start,
        normalized_match_end=start + len(quote_norm),
        quote_sha256=_sha256(quote_text),
        chunk_text_sha256=_sha256(item.chunk.text),
    )


def validate_citations(
    payload: ModelPayload,
    evidence: tuple[ContextItem, ...] | list[ContextItem],
) -> CitationValidation:
    by_label = {item.label: item for item in evidence}
    answer_labels = extract_labels(payload.answer)

    if payload.abstained:
        errors: list[str] = []
        if payload.quotes:
            errors.append("abstained_with_quotes")
        if answer_labels:
            errors.append("abstained_answer_has_labels")
        if not is_refusal(payload.answer):
            errors.append("invalid_refusal")
        return CitationValidation(
            ok=not errors,
            errors=tuple(errors),
            sources=(),
            quotes=(),
            rejected_quotes=(),
            answer_labels=answer_labels,
        )

    verified: list[VerifiedQuote] = []
    rejected: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for quote in payload.quotes:
        item = by_label.get(quote.source_label)
        if item is None:
            rejected.append(
                {
                    "text": quote.text,
                    "source_label": quote.source_label,
                    "reason": "unknown_source_label",
                    "chunk_id": None,
                }
            )
            continue
        verification = verify_quote(quote.text, quote.source_label, item)
        if not verification.matched:
            rejected.append(
                {
                    "text": quote.text,
                    "source_label": quote.source_label,
                    "reason": verification.reason,
                    "chunk_id": item.chunk.chunk_id,
                }
            )
            continue
        key = (item.chunk.chunk_id, verification.quote_sha256)
        if key in seen:
            rejected.append(
                {
                    "text": quote.text,
                    "source_label": quote.source_label,
                    "reason": "duplicate",
                    "chunk_id": item.chunk.chunk_id,
                }
            )
            continue
        seen.add(key)
        verified.append(
            VerifiedQuote(
                text=quote.text,
                source_label=quote.source_label,
                chunk_id=item.chunk.chunk_id,
                verification=verification,
            )
        )

    errors = []
    if not verified:
        errors.append("no_verified_quotes")
    if not answer_labels:
        errors.append("no_answer_labels")
    verified_labels = {item.source_label for item in verified}
    for label in answer_labels:
        if label not in by_label:
            errors.append(f"unknown_answer_label:{label}")
        elif label not in verified_labels:
            errors.append(f"answer_label_without_quote:{label}")

    source_labels: list[str] = []
    for label in answer_labels + tuple(item.source_label for item in verified):
        if label not in source_labels:
            source_labels.append(label)
    sources: list[SourceRef] = []
    for label in source_labels:
        item = by_label.get(label)
        if item is None:
            continue
        sources.append(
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

    return CitationValidation(
        ok=not errors,
        errors=tuple(errors),
        sources=tuple(sources),
        quotes=tuple(verified),
        rejected_quotes=tuple(rejected),
        answer_labels=answer_labels,
    )


def require_valid(validation: CitationValidation) -> None:
    if not validation.ok:
        raise SchemaError("; ".join(validation.errors))
