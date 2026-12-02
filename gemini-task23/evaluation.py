"""Evaluation of retrieval strategies and relevance auditing."""

from __future__ import annotations

import re
from collections import Counter
from typing import Any

from models import CandidateAudit, Question, RetrievalOutcome, ScoredChunk


def normalize_text(text: str) -> str:
    return " ".join(text.casefold().split())


def group_matches(text: str, group) -> bool:
    normalized = normalize_text(text)
    if group.all_of and not all(normalize_text(item) in normalized for item in group.all_of):
        return False
    if group.any_of and not any(normalize_text(item) in normalized for item in group.any_of):
        return False
    return True


def group_partial(text: str, group) -> bool:
    normalized = normalize_text(text)
    anchors = list(group.all_of) + list(group.any_of)
    return any(normalize_text(item) in normalized for item in anchors)


def covered_groups(question: Question, chunks: list[ScoredChunk], top_k: int) -> list[str]:
    covered: list[str] = []
    for group in question.evidence_groups:
        if any(
            item.chunk.source == question.expected_source
            and group_matches(item.chunk.text, group)
            for item in chunks[:top_k]
        ):
            covered.append(group.name)
    return covered


def relevance_for_chunk(question: Question, chunk: ScoredChunk) -> str:
    if chunk.chunk.source == question.expected_source:
        if any(group_matches(chunk.chunk.text, group) for group in question.evidence_groups):
            return "relevant"
        if any(group_partial(chunk.chunk.text, group) for group in question.evidence_groups):
            return "partially_relevant"
        return "irrelevant"
    if any(group_matches(chunk.chunk.text, group) for group in question.evidence_groups):
        return "other_source_evidence"
    return "irrelevant"


def apply_outcome(
    question: Question,
    outcome: RetrievalOutcome,
    *,
    top_k: int = 5,
) -> RetrievalOutcome:
    final = outcome.final[:top_k]
    covered = covered_groups(question, final, top_k)
    all_groups = [group.name for group in question.evidence_groups]
    rank_complete = None
    for k in range(1, min(top_k, len(final)) + 1):
        if len(covered_groups(question, final, k)) == len(all_groups):
            rank_complete = k
            break
    outcome.covered_groups = covered
    outcome.rank_complete = rank_complete
    outcome.evidence_hit = rank_complete is not None
    outcome.partial_coverage = len(covered) / len(all_groups) if all_groups else 0.0
    outcome.status = "hit" if outcome.evidence_hit else "miss"
    outcome.relevant_count = sum(1 for item in final if relevance_for_chunk(question, item) == "relevant")
    outcome.partially_relevant_count = sum(
        1 for item in final if relevance_for_chunk(question, item) == "partially_relevant"
    )
    outcome.other_source_evidence_count = sum(
        1 for item in final if relevance_for_chunk(question, item) == "other_source_evidence"
    )
    outcome.irrelevant_count = sum(1 for item in final if relevance_for_chunk(question, item) == "irrelevant")
    outcome.candidates_after = len(final)
    for audit in outcome.audit:
        audit.evidence_groups_covered = [
            group.name for group in question.evidence_groups
            if group_matches(audit_text(outcome, audit), group)
            and audit.source == question.expected_source
        ]
        audit.relevance = relevance_for_audit(question, audit)
    return outcome


# Audit helpers keep the text out of CandidateAudit (which is metadata-oriented).
_AUDIT_TEXT: dict[int, str] = {}


def register_audit_text(audit: CandidateAudit, text: str) -> CandidateAudit:
    _AUDIT_TEXT[id(audit)] = text
    return audit


def audit_text(outcome: RetrievalOutcome, audit: CandidateAudit) -> str:
    if id(audit) in _AUDIT_TEXT:
        return _AUDIT_TEXT[id(audit)]
    for item in outcome.candidates + outcome.final:
        if (item.chunk.source, item.chunk.char_start, item.chunk.char_end) == audit.key:
            return item.chunk.text
    return ""


def relevance_for_audit(question: Question, audit: CandidateAudit) -> str:
    text = _AUDIT_TEXT.get(id(audit), "")
    if audit.source == question.expected_source:
        if any(group_matches(text, group) for group in question.evidence_groups):
            return "relevant"
        if any(group_partial(text, group) for group in question.evidence_groups):
            return "partially_relevant"
        return "irrelevant"
    if any(group_matches(text, group) for group in question.evidence_groups):
        return "other_source_evidence"
    return "irrelevant"


def compare_outcome(baseline: RetrievalOutcome, candidate: RetrievalOutcome) -> dict[str, Any]:
    baseline_rank = baseline.rank_complete
    candidate_rank = candidate.rank_complete
    if baseline_rank is None and candidate_rank is not None:
        status = "improved"
    elif baseline_rank is not None and candidate_rank is None:
        status = "worsened"
    elif baseline_rank is None and candidate_rank is None:
        status = "unchanged"
    elif candidate_rank < baseline_rank:
        status = "improved"
    elif candidate_rank > baseline_rank:
        status = "worsened"
    else:
        status = "unchanged"
    base_keys = {key(item) for item in baseline.final}
    cand_keys = {key(item) for item in candidate.final}
    added = [item for item in candidate.final if key(item) not in base_keys]
    removed = [item for item in baseline.final if key(item) not in cand_keys]
    new_groups = sorted(set(candidate.covered_groups) - set(baseline.covered_groups))
    lost_groups = sorted(set(baseline.covered_groups) - set(candidate.covered_groups))
    explanation = (
        f"rank {baseline_rank}->{candidate_rank}; "
        f"new_groups={new_groups}; lost_groups={lost_groups}; "
        f"added={[item.chunk.chunk_id for item in added]}; "
        f"removed={[item.chunk.chunk_id for item in removed]}"
    )
    return {
        "status": status,
        "baseline_rank": baseline_rank,
        "candidate_rank": candidate_rank,
        "new_groups": new_groups,
        "lost_groups": lost_groups,
        "added_chunks": [item.chunk.chunk_id for item in added],
        "removed_chunks": [item.chunk.chunk_id for item in removed],
        "explanation": explanation,
    }


def key(item: ScoredChunk) -> tuple[str, int, int]:
    return (item.chunk.source, item.chunk.char_start, item.chunk.char_end)


def build_audit(
    question: Question,
    *,
    vector: list[ScoredChunk],
    lexical: list[ScoredChunk],
    final: list[ScoredChunk],
    strategy: str,
    threshold_retained: set[tuple[str, int, int]] | None = None,
) -> list[CandidateAudit]:
    final_keys = {key(item) for item in final}
    seen: set[tuple[str, int, int]] = set()
    audits: list[CandidateAudit] = []
    for item in vector + lexical + final:
        item_key = key(item)
        if item_key in seen:
            continue
        seen.add(item_key)
        text = item.chunk.text
        vector_item = next((v for v in vector if key(v) == item_key), None)
        lexical_item = next((l for l in lexical if key(l) == item_key), None)
        final_item = next((f for f in final if key(f) == item_key), None)
        if final_item:
            decision = "selected"
            reason = "final_top_k"
        elif threshold_retained is not None and item_key not in threshold_retained:
            decision = "excluded"
            reason = "threshold"
        else:
            decision = "excluded"
            reason = "below_final_top_k" if strategy != "B" else "mmr_not_selected"
        audit = CandidateAudit(
            key=item_key,
            chunk_ids=list(dict.fromkeys(
                [x.chunk.chunk_id for x in (vector_item, lexical_item, final_item) if x]
            )),
            source=item.chunk.source,
            section=item.chunk.section,
            char_start=item.chunk.char_start,
            char_end=item.chunk.char_end,
            vector_rank=vector_item.vector_rank if vector_item else None,
            lexical_rank=lexical_item.lexical_rank if lexical_item else None,
            final_rank=final_item.final_rank if final_item else None,
            vector_score=vector_item.vector_score if vector_item else None,
            bm25_score=lexical_item.lexical_score if lexical_item else None,
            rrf_score=final_item.rrf_score if final_item else None,
            mmr_score=final_item.mmr_score if final_item else None,
            origin=final_item.origin if final_item else ("both" if vector_item and lexical_item else "vector" if vector_item else "lexical"),
            exact_coverage=lexical_item.exact_coverage if lexical_item else 0.0,
            exact_hits=lexical_item.exact_hits if lexical_item else 0,
            relevance=relevance_for_text(question, item.chunk.source, text),
            decision=decision,
            reason=reason,
        )
        register_audit_text(audit, text)
        audits.append(audit)
    return audits


def relevance_for_text(question: Question, source: str, text: str) -> str:
    if source == question.expected_source:
        if any(group_matches(text, group) for group in question.evidence_groups):
            return "relevant"
        if any(group_partial(text, group) for group in question.evidence_groups):
            return "partially_relevant"
        return "irrelevant"
    if any(group_matches(text, group) for group in question.evidence_groups):
        return "other_source_evidence"
    return "irrelevant"


def summarize_family(
    results: list[RetrievalOutcome],
    *,
    baseline: dict[str, RetrievalOutcome],
) -> dict[str, Any]:
    ranks = [item.rank_complete for item in results]
    hit_count = sum(1 for rank in ranks if rank is not None)
    return {
        "questions": len(results),
        "hit_count": hit_count,
        "hit_at_1": round(sum(1 for rank in ranks if rank == 1) / len(results), 6) if results else 0.0,
        "hit_at_3": round(sum(1 for rank in ranks if rank is not None and rank <= 3) / len(results), 6) if results else 0.0,
        "hit_at_5": round(sum(1 for rank in ranks if rank is not None and rank <= 5) / len(results), 6) if results else 0.0,
        "mrr": round(sum(1.0 / rank for rank in ranks if rank is not None) / len(results), 6) if results else 0.0,
        "avg_context_chunks": round(sum(len(item.final) for item in results) / len(results), 3) if results else 0.0,
        "avg_relevant": round(sum(item.relevant_count for item in results) / len(results), 3) if results else 0.0,
        "avg_partially_relevant": round(sum(item.partially_relevant_count for item in results) / len(results), 3) if results else 0.0,
        "avg_irrelevant": round(sum(item.irrelevant_count for item in results) / len(results), 3) if results else 0.0,
        "avg_candidates_before": round(sum(item.candidates_before for item in results) / len(results), 3) if results else 0.0,
        "avg_candidates_after": round(sum(item.candidates_after for item in results) / len(results), 3) if results else 0.0,
        "improved": sum(1 for item in results if (item.comparison_to_a or {}).get("status") == "improved"),
        "worsened": sum(1 for item in results if (item.comparison_to_a or {}).get("status") == "worsened"),
        "unchanged": sum(1 for item in results if (item.comparison_to_a or {}).get("status") == "unchanged"),
    }
