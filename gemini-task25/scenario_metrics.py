"""Метрики сценариев Day25."""

from __future__ import annotations

from typing import Any


def _rank(evidence: list[dict[str, Any]], chunk_id: str) -> int | None:
    for item in evidence:
        if item.get("chunk_id") == chunk_id:
            rank = item.get("rank")
            return int(rank) if rank is not None else None
    return None


def scenario_metrics(rows: list[dict[str, Any]]) -> dict[str, Any]:
    controls = [row for row in rows if row.get("control_id")]
    original_hits = 0
    rewrite_hits = 0
    original_at1 = 0
    rewrite_at1 = 0
    original_at5 = 0
    rewrite_at5 = 0
    original_mrr = 0.0
    rewrite_mrr = 0.0
    control_rows: list[dict[str, Any]] = []
    for row in controls:
        original_rank = row.get("original_rank")
        rewrite_rank = row.get("rewrite_rank")
        original_hit = original_rank is not None
        rewrite_hit = rewrite_rank is not None
        original_hits += int(original_hit)
        rewrite_hits += int(rewrite_hit)
        original_at1 += int(original_rank == 1)
        rewrite_at1 += int(rewrite_rank == 1)
        original_at5 += int(original_hit and original_rank <= 5)
        rewrite_at5 += int(rewrite_hit and rewrite_rank <= 5)
        if original_hit:
            original_mrr += 1.0 / original_rank
        if rewrite_hit:
            rewrite_mrr += 1.0 / rewrite_rank
        control_rows.append(
            {
                "control_id": row.get("control_id"),
                "message_index": row.get("message_index"),
                "original_question": row.get("original_question"),
                "rewrite_query": row.get("rewrite_query"),
                "expected_chunk_id": row.get("expected_chunk_id"),
                "original_rank": original_rank,
                "rewrite_rank": rewrite_rank,
                "original_hit": original_hit,
                "rewrite_hit": rewrite_hit,
                "original_top5": row.get("original_top5", []),
                "rewrite_top5": row.get("rewrite_top5", []),
            }
        )
    total = len(controls)
    return {
        "control_count": total,
        "original_hit_count": original_hits,
        "rewrite_hit_count": rewrite_hits,
        "delta": rewrite_hits - original_hits,
        "original_hit_at_1": original_at1,
        "rewrite_hit_at_1": rewrite_at1,
        "original_hit_at_5": original_at5,
        "rewrite_hit_at_5": rewrite_at5,
        "original_mrr": round(original_mrr / total, 6) if total else 0.0,
        "rewrite_mrr": round(rewrite_mrr / total, 6) if total else 0.0,
        "controls": control_rows,
    }
