"""Claim splitting and claim-level support auditing."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

import settings
from models import ClaimAudit, QuoteRef
from relevance_gate import STOPWORDS, anchor_matches, is_identifier, is_number, tokenize

PROTECTED_PATTERNS = (
    re.compile(r"https?://\S+"),
    re.compile(r"\b\d{4}-\d{2}-\d{2}\b"),
    re.compile(r"\bv?\d+(?:\.\d+){1,4}(?:[-+][A-Za-z0-9_.-]+)?\b"),
    re.compile(
        r"(?:\.{0,2}/)?(?:[A-Za-z0-9_.-]+/)+"
        r"[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*"
    ),
    re.compile(
        r"\b[A-Za-z0-9_-]+\.(?:py|md|json|txt|db|sh|yaml|yml|toml|lock)\b"
    ),
    re.compile(r"\b(?:т\.\s*[её]\.|т\.\s*д\.|т\.\s*п\.|e\.g\.|i\.e\.|etc\.|рис\.|см\.|др\.|г\.)"),
    re.compile(r"\b[A-Za-z_][A-Za-z0-9_]*_[A-Za-z0-9_]+\b"),
    re.compile(r"\b[A-Z][a-z]+[A-Z][A-Za-z0-9]*\b"),
    re.compile(r"\b[A-Za-z_][A-Za-z0-9_]*=[A-Za-z0-9_]+\b"),
)

SPLIT_RE = re.compile(r"(?<=[.!?;])\s+|\n+")
LABEL_RE = re.compile(r"\[S\d+\]")
MASK_RE = re.compile(r"\u0000(\d+)\u0001")


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _merge_intervals(intervals: list[tuple[int, int]]) -> list[tuple[int, int]]:
    ordered = sorted(intervals)
    merged: list[tuple[int, int]] = []
    for start, end in ordered:
        if not merged or start > merged[-1][1]:
            merged.append((start, end))
        else:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
    return merged


def _protected_intervals(text: str) -> list[tuple[int, int]]:
    intervals: list[tuple[int, int]] = []
    for pattern in PROTECTED_PATTERNS:
        intervals.extend((match.start(), match.end()) for match in pattern.finditer(text))
    return _merge_intervals(intervals)


def _mask(text: str) -> tuple[str, dict[str, str]]:
    intervals = _protected_intervals(text)
    if not intervals:
        return text, {}
    pieces: list[str] = []
    mapping: dict[str, str] = {}
    cursor = 0
    for index, (start, end) in enumerate(intervals):
        pieces.append(text[cursor:start])
        placeholder = f"\u0000{index}\u0001"
        pieces.append(placeholder)
        mapping[str(index)] = text[start:end]
        cursor = end
    pieces.append(text[cursor:])
    return "".join(pieces), mapping


def _restore(text: str, mapping: dict[str, str]) -> str:
    return MASK_RE.sub(lambda match: mapping.get(match.group(1), match.group(0)), text)


@dataclass(frozen=True)
class SplitClaim:
    text: str
    start: int | None
    end: int | None
    reason: str = ""


def split_claims(answer: str) -> list[SplitClaim]:
    masked, mapping = _mask(answer)
    claims: list[SplitClaim] = []
    cursor = 0
    for segment in SPLIT_RE.split(masked):
        if not segment:
            continue
        restored = _restore(segment, mapping)
        cleaned = LABEL_RE.sub(" ", restored)
        cleaned = " ".join(cleaned.split()).strip(" \t-—:;")
        if not cleaned:
            continue
        if "\u0000" in cleaned or "\u0001" in cleaned:
            claims.append(
                SplitClaim(cleaned, None, None, reason="ambiguous_protected_span")
            )
            continue
        if len(cleaned) < 5:
            continue
        start = answer.find(cleaned, cursor)
        if start < 0:
            claims.append(
                SplitClaim(cleaned, None, None, reason="offset_mapping_failed")
            )
        else:
            cursor = start + len(cleaned)
            claims.append(SplitClaim(cleaned, start, start + len(cleaned)))
    return claims


def _claim_atoms(text: str) -> list[str]:
    atoms: list[str] = []
    seen: set[str] = set()
    for token in tokenize(text):
        if token in seen or token in STOPWORDS:
            continue
        if len(token) < 3 and not is_number(token):
            continue
        seen.add(token)
        atoms.append(token)
    return atoms


def _quote_tokens(quotes: list[QuoteRef]) -> dict[str, set[str]]:
    return {quote.quote_id: set(tokenize(quote.text)) for quote in quotes}


def _quote_contains(atom: str, tokens: set[str]) -> bool:
    return any(anchor_matches(atom, token) for token in tokens)


def select_supporting_quotes(claim: str, quotes: list[QuoteRef]) -> list[str]:
    atoms = _claim_atoms(claim)
    if not atoms:
        return []
    scored: list[tuple[int, str]] = []
    for quote_id, tokens in _quote_tokens(quotes).items():
        hits = sum(1 for atom in atoms if _quote_contains(atom, tokens))
        if hits:
            scored.append((hits, quote_id))
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [quote_id for _, quote_id in scored]


def auto_verdict(claim: str, supporting_quote_ids: list[str], quotes: list[QuoteRef]) -> str:
    if not supporting_quote_ids:
        return "unsupported"
    atoms = _claim_atoms(claim)
    if not atoms:
        return "not_reviewable"
    by_id = {quote.quote_id: set(tokenize(quote.text)) for quote in quotes}
    covered = 0
    for atom in atoms:
        if any(
            _quote_contains(atom, by_id.get(quote_id, set()))
            for quote_id in supporting_quote_ids
        ):
            covered += 1
    if covered == len(atoms):
        return "supported"
    if covered > 0:
        return "partially_supported"
    return "unsupported"


def audit_claims(answer: str, quotes: list[QuoteRef]) -> list[ClaimAudit]:
    result: list[ClaimAudit] = []
    for index, claim in enumerate(split_claims(answer), start=1):
        supporting = select_supporting_quotes(claim.text, quotes)
        verdict = auto_verdict(claim.text, supporting, quotes)
        if claim.reason:
            verdict = "not_reviewable"
        result.append(
            ClaimAudit(
                claim_id=f"C{index}",
                text=claim.text,
                answer_char_start=claim.start,
                answer_char_end=claim.end,
                claim_sha256=_sha256(claim.text),
                supporting_quote_ids=supporting,
                auto_verdict_proxy=verdict,
                reason=claim.reason,
            )
        )
    return result


def answer_claim_verdict(claims: list[ClaimAudit]) -> str:
    if not claims:
        return "not_reviewable"
    manual = [claim.manual_verdict for claim in claims]
    if any(value is None for value in manual):
        return "not_reviewable"
    if any(value == "not_reviewable" for value in manual):
        return "not_reviewable"
    if all(value == "supported" for value in manual):
        return "supported"
    if any(value in {"supported", "partially_supported"} for value in manual):
        return "partially_supported"
    return "unsupported"
