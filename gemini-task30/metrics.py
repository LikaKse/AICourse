"""Метрики и ориентировочная стоимость Day30."""

from __future__ import annotations

from typing import Any, Iterable

from config import CLOUD_PRICE_INPUT_PER_1M, CLOUD_PRICE_OUTPUT_PER_1M


def estimate_cost(
    tokens_in: int | None,
    tokens_out: int | None,
    *,
    input_per_1m: float = CLOUD_PRICE_INPUT_PER_1M,
    output_per_1m: float = CLOUD_PRICE_OUTPUT_PER_1M,
) -> float:
    return round(
        (max(0, tokens_in or 0) / 1_000_000.0) * input_per_1m
        + (max(0, tokens_out or 0) / 1_000_000.0) * output_per_1m,
        8,
    )


def _tokens_for_estimate(result: Any) -> tuple[int, int]:
    if result.local is not None:
        return (
            int(result.local.tokens_in or max(1, len(result.request.text) // 4)),
            int(result.local.tokens_out or 1),
        )
    if result.cloud is not None:
        return (
            int(result.cloud.tokens_in or max(1, len(result.request.text) // 4)),
            int(result.cloud.tokens_out or 1),
        )
    return (max(1, len(result.request.text) // 4), 64)


def aggregate(
    results: Iterable[Any],
    *,
    input_per_1m: float = CLOUD_PRICE_INPUT_PER_1M,
    output_per_1m: float = CLOUD_PRICE_OUTPUT_PER_1M,
) -> dict:
    rows = list(results)
    total = len(rows)
    local_final = sum(1 for r in rows if r.final_provider == "local")
    cloud_final = sum(1 for r in rows if r.final_provider == "cloud")
    privacy_protected = sum(1 for r in rows if r.private)
    privacy_kept = sum(1 for r in rows if not r.cloud_attempted)
    cloud_attempted = sum(1 for r in rows if r.cloud_attempted)
    cloud_failed = sum(1 for r in rows if r.cloud_attempted and r.cloud is None)
    local_valid = sum(1 for r in rows if r.local_validation and r.local_validation.ok)
    offline = sum(1 for r in rows if r.mode == "OFFLINE")
    online = total - offline
    mock_cloud = sum(1 for r in rows if r.cloud is not None and r.cloud.mock)

    all_cloud_cost = 0.0
    cloud_cost_all_attempts = 0.0
    real_cloud_cost = 0.0
    for r in rows:
        tin, tout = _tokens_for_estimate(r)
        all_cloud_cost += estimate_cost(
            tin, tout, input_per_1m=input_per_1m, output_per_1m=output_per_1m
        )
        if r.cloud is not None:
            cost = estimate_cost(
                r.cloud.tokens_in,
                r.cloud.tokens_out,
                input_per_1m=input_per_1m,
                output_per_1m=output_per_1m,
            )
            cloud_cost_all_attempts += cost
            if not r.cloud.mock:
                real_cloud_cost += cost

    local_tokens_in = sum(
        int(r.local.tokens_in or 0) for r in rows if r.local is not None
    )
    local_tokens_out = sum(
        int(r.local.tokens_out or 0) for r in rows if r.local is not None
    )
    cloud_tokens_in = sum(
        int(r.cloud.tokens_in or 0) for r in rows if r.cloud is not None
    )
    cloud_tokens_out = sum(
        int(r.cloud.tokens_out or 0) for r in rows if r.cloud is not None
    )

    return {
        "total": total,
        "local_final": local_final,
        "cloud_final": cloud_final,
        "local_share": round(local_final / total, 4) if total else None,
        "cloud_attempted": cloud_attempted,
        "cloud_failed": cloud_failed,
        "privacy_protected": privacy_protected,
        "privacy_kept": privacy_kept,
        "privacy_kept_share": round(privacy_kept / total, 4) if total else None,
        "local_valid": local_valid,
        "offline": offline,
        "online": online,
        "mock_cloud_calls": mock_cloud,
        "all_cloud_cost_estimate": round(all_cloud_cost, 8),
        "cloud_cost_all_attempts": round(cloud_cost_all_attempts, 8),
        "real_cloud_cost_estimate": round(real_cloud_cost, 8),
        "estimated_savings": round(all_cloud_cost - real_cloud_cost, 8),
        "local_tokens_in": local_tokens_in,
        "local_tokens_out": local_tokens_out,
        "cloud_tokens_in": cloud_tokens_in,
        "cloud_tokens_out": cloud_tokens_out,
        "avg_elapsed_ms": round(
            sum(float(r.elapsed_ms) for r in rows) / total, 1
        )
        if total
        else None,
        "pricing_per_1m": {
            "input": input_per_1m,
            "output": output_per_1m,
        },
    }
