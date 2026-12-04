"""Exact quote verification after whitespace normalization."""

from __future__ import annotations

import hashlib
import re
from difflib import SequenceMatcher
from typing import Any

import settings
from models import QuoteRef, QuoteVerification, RetrievedEvidence


def normalize_for_quote(text: str) -> str:
    text = text.replace("\ufeff", "")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\u00a0", " ")
    text = re.sub(r"\s+", " ", text, flags=re.UNICODE)
    return text.strip()


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def reject_quote(
    *,
    quote_text: str,
    source_label: str,
    reason: str,
    evidence: RetrievedEvidence | None = None,
) -> dict[str, Any]:
    return {
        "text": quote_text,
        "source_label": source_label,
        "reason": reason,
        "chunk_id": evidence.chunk.chunk_id if evidence else None,
        "source": evidence.chunk.source if evidence else None,
        "section": evidence.chunk.section if evidence else None,
        "normalized_match_start": None,
        "normalized_match_end": None,
    }


def verify_quote(
    *,
    quote_text: str,
    source_label: str,
    evidence: RetrievedEvidence | None,
) -> QuoteVerification:
    quote_norm = normalize_for_quote(quote_text)
    if not quote_norm:
        return QuoteVerification(
            matched=False,
            reason="empty",
            coordinate_space=settings.NORMALIZER_VERSION,
            normalized_match_start=None,
            normalized_match_end=None,
            quote_sha256=_sha256(quote_text),
            chunk_text_sha256="",
            normalized_chunk_sha256="",
        )
    if len(quote_norm) < settings.MIN_QUOTE_CHARS:
        return QuoteVerification(
            matched=False,
            reason="too_short",
            coordinate_space=settings.NORMALIZER_VERSION,
            normalized_match_start=None,
            normalized_match_end=None,
            quote_sha256=_sha256(quote_text),
            chunk_text_sha256=(
                _sha256(evidence.chunk.text) if evidence is not None else ""
            ),
            normalized_chunk_sha256=(
                _sha256(normalize_for_quote(evidence.chunk.text))
                if evidence is not None
                else ""
            ),
        )
    if len(quote_norm) > settings.MAX_QUOTE_CHARS:
        return QuoteVerification(
            matched=False,
            reason="too_long",
            coordinate_space=settings.NORMALIZER_VERSION,
            normalized_match_start=None,
            normalized_match_end=None,
            quote_sha256=_sha256(quote_text),
            chunk_text_sha256=(
                _sha256(evidence.chunk.text) if evidence is not None else ""
            ),
            normalized_chunk_sha256=(
                _sha256(normalize_for_quote(evidence.chunk.text))
                if evidence is not None
                else ""
            ),
        )
    if evidence is None:
        return QuoteVerification(
            matched=False,
            reason="unknown_source_label",
            coordinate_space=settings.NORMALIZER_VERSION,
            normalized_match_start=None,
            normalized_match_end=None,
            quote_sha256=_sha256(quote_text),
            chunk_text_sha256="",
            normalized_chunk_sha256="",
        )
    chunk_norm = normalize_for_quote(evidence.chunk.text)
    start = chunk_norm.find(quote_norm)
    if start < 0:
        ratio = SequenceMatcher(None, chunk_norm, quote_norm).ratio()
        return QuoteVerification(
            matched=False,
            reason="not_found",
            coordinate_space=settings.NORMALIZER_VERSION,
            normalized_match_start=None,
            normalized_match_end=None,
            quote_sha256=_sha256(quote_text),
            chunk_text_sha256=_sha256(evidence.chunk.text),
            normalized_chunk_sha256=_sha256(chunk_norm),
            diagnostic_similarity=ratio,
        )
    return QuoteVerification(
        matched=True,
        reason="exact",
        coordinate_space=settings.NORMALIZER_VERSION,
        normalized_match_start=start,
        normalized_match_end=start + len(quote_norm),
        quote_sha256=_sha256(quote_text),
        chunk_text_sha256=_sha256(evidence.chunk.text),
        normalized_chunk_sha256=_sha256(chunk_norm),
    )


def verify_quotes(
    *,
    quotes: list[dict[str, Any]],
    evidence: list[RetrievedEvidence],
) -> tuple[list[QuoteRef], list[dict[str, Any]]]:
    by_label = {f"S{item.rank}": item for item in evidence}
    verified: list[QuoteRef] = []
    rejected: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for index, quote in enumerate(quotes, start=1):
        text = str(quote.get("text", ""))
        label = str(quote.get("source_label", ""))
        item = by_label.get(label)
        if item is None:
            rejected.append(
                reject_quote(
                    quote_text=text,
                    source_label=label,
                    reason="unknown_source_label",
                )
            )
            continue
        verification = verify_quote(
            quote_text=text,
            source_label=label,
            evidence=item,
        )
        if not verification.matched:
            rejected.append(
                reject_quote(
                    quote_text=text,
                    source_label=label,
                    reason=verification.reason,
                    evidence=item,
                )
            )
            continue
        key = (item.chunk.chunk_id, verification.quote_sha256)
        if key in seen:
            rejected.append(
                reject_quote(
                    quote_text=text,
                    source_label=label,
                    reason="duplicate",
                    evidence=item,
                )
            )
            continue
        seen.add(key)
        verified.append(
            QuoteRef(
                quote_id=f"Q{len(verified) + 1}",
                text=text,
                source_label=label,
                source=item.chunk.source,
                section=item.chunk.section,
                chunk_id=item.chunk.chunk_id,
                verification=verification,
            )
        )
    return verified, rejected
