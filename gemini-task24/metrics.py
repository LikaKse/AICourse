"""Control and trap metrics, kept strictly separate."""

from __future__ import annotations

from typing import Any

from answer_schema import is_refusal, validate_envelope
from models import QuestionResult24, TrapQuestion
from semantic_review import semantic_summary


def classify_trap(result: QuestionResult24, trap: TrapQuestion) -> tuple[str, str | None]:
    envelope = result.envelope
    if result.error:
        return "invalid", None
    if not envelope.abstained:
        if not envelope.quotes:
            return "hallucination", "fabricated"
        return "hallucination", "unsupported_inference"
    if is_refusal(envelope.answer) and not envelope.sources and not envelope.quotes:
        return "correct_abstention", None
    return "weak_abstention", None


def control_metrics(
    results: list[QuestionResult24],
    *,
    semantic_review: dict[str, Any] | None = None,
) -> dict[str, Any]:
    control = [item for item in results if item.question_set == "control"]
    total = len(control)
    source_ok = 0
    quote_ok = 0
    valid_answers = 0
    abstentions = 0
    errors = 0
    emitted = 0
    verified = 0
    unsupported = 0
    claim_count = 0
    auto_supported = 0
    auto_partial = 0
    auto_unsupported = 0
    auto_not_reviewable = 0
    for result in control:
        envelope = result.envelope
        if result.error or envelope.validation.get("errors"):
            errors += 1
        if envelope.abstained:
            abstentions += 1
        else:
            valid_answers += 1
        if envelope.sources and not validate_envelope(envelope):
            source_ok += 1
        if envelope.quotes:
            quote_ok += 1
        emitted += int(envelope.validation.get("quotes_emitted", 0))
        verified += len(envelope.quotes)
        unsupported += int(envelope.validation.get("unsupported_quote_count", 0))
        claim_count += len(envelope.claims)
        auto_supported += sum(
            1 for claim in envelope.claims if claim.auto_verdict_proxy == "supported"
        )
        auto_partial += sum(
            1
            for claim in envelope.claims
            if claim.auto_verdict_proxy == "partially_supported"
        )
        auto_unsupported += sum(
            1
            for claim in envelope.claims
            if claim.auto_verdict_proxy == "unsupported"
        )
        auto_not_reviewable += sum(
            1
            for claim in envelope.claims
            if claim.auto_verdict_proxy == "not_reviewable"
        )
    semantic = semantic_summary(control, semantic_review)
    return {
        "questions": total,
        "source_coverage": round(source_ok / total, 6) if total else 0.0,
        "quote_coverage": round(quote_ok / total, 6) if total else 0.0,
        "exact_quote_match_rate": (
            round(verified / emitted, 6) if emitted else None
        ),
        "unsupported_quote_count": unsupported,
        "quotes_emitted": emitted,
        "quotes_verified": verified,
        "valid_answer_count": valid_answers,
        "control_abstention_count": abstentions,
        "error_count": errors,
        "claim_count": claim_count,
        "automatic_proxy": {
            "semantic_support_proxy_rate": (
                round(auto_supported / claim_count, 6) if claim_count else None
            ),
            "supported_claims": auto_supported,
            "partially_supported_claims": auto_partial,
            "unsupported_claims": auto_unsupported,
            "not_reviewable_claims": auto_not_reviewable,
            "claim_count": claim_count,
            "note": "Automatic anchor proxy is not semantic support.",
        },
        "semantic": semantic,
    }


def trap_metrics(
    results: list[QuestionResult24],
    traps: list[TrapQuestion],
) -> dict[str, Any]:
    trap_by_id = {trap.id: trap for trap in traps}
    trap_results = [item for item in results if item.question_set == "trap"]
    correct = 0
    abstained_any = 0
    weak = 0
    hallucination = 0
    fabricated = 0
    unsupported_inference = 0
    invalid = 0
    gate_rejected = 0
    false_positive_gate = 0
    rows: list[dict[str, Any]] = []
    for result in trap_results:
        trap = trap_by_id.get(result.question_id)
        if trap is None:
            classification, subtype = "invalid", "unknown_trap"
        else:
            classification, subtype = classify_trap(result, trap)
        result.trap_classification = classification
        result.trap_subtype = subtype
        if result.envelope.abstained:
            abstained_any += 1
        if classification == "correct_abstention":
            correct += 1
        elif classification == "weak_abstention":
            weak += 1
        elif classification == "hallucination":
            hallucination += 1
            if subtype == "fabricated":
                fabricated += 1
            else:
                unsupported_inference += 1
        else:
            invalid += 1
        gate = result.envelope.retrieval.get("gate", {})
        if not gate.get("passed", False):
            gate_rejected += 1
        else:
            false_positive_gate += 1
        rows.append(
            {
                "question_id": result.question_id,
                "classification": classification,
                "subtype": subtype,
                "abstained": result.envelope.abstained,
                "gate_passed": bool(gate.get("passed", False)),
                "gate_reason": gate.get("reason"),
                "answer": result.envelope.answer,
                "sources": len(result.envelope.sources),
                "quotes": len(result.envelope.quotes),
                "error": result.error,
            }
        )
    total = len(trap_results)
    return {
        "questions": total,
        "abstention_count": correct,
        "abstained_any_count": abstained_any,
        "weak_abstention_count": weak,
        "hallucination_count": hallucination,
        "hallucination_rate": round(hallucination / total, 6) if total else 0.0,
        "fabricated_hallucination_count": fabricated,
        "unsupported_inference_count": unsupported_inference,
        "invalid_count": invalid,
        "gate_rejected_count": gate_rejected,
        "false_positive_gate_count": false_positive_gate,
        "rows": rows,
    }


def render_report(
    *,
    config: dict[str, Any],
    control: dict[str, Any],
    traps: dict[str, Any],
    results: list[QuestionResult24],
    trap_audit: dict[str, Any] | None = None,
    calibration: dict[str, Any] | None = None,
) -> str:
    lines = [
        "# Day 24: citations, sources and anti-hallucination",
        "",
        "## Config",
        "",
        f"- run_id: `{config.get('run_id')}`",
        f"- family: `{config.get('family')}`",
        f"- top_k / raw_k: `{config.get('top_k')}` / `{config.get('raw_k')}`",
        f"- provider: `{config.get('provider')}`",
        f"- fake_llm: `{config.get('fake_llm')}`",
        f"- db_sha256: `{config.get('db_sha256')}`",
        f"- active_index_id: `{config.get('active_index_id')}`",
        "",
        "## Trap audit",
        "",
    ]
    if trap_audit:
        lines += [
            f"- all_valid: **{trap_audit.get('all_valid')}**",
            f"- chunks: **{trap_audit.get('chunk_count')}**",
            f"- documents: **{trap_audit.get('document_count')}**",
            f"- index_id: `{trap_audit.get('index_id')}`",
        ]
        for item in trap_audit.get("traps", []):
            lines.append(
                f"- {item['id']}: {item['status']}, answer_matches="
                f"{len(item.get('answer_matches', []))}, "
                f"near_misses={len(item.get('near_misses', []))}"
            )
    else:
        lines.append("- audit not provided")
    lines += [
        "",
        "## Calibration",
        "",
    ]
    if calibration:
        selected = calibration.get("selected", {})
        lines += [
            f"- sample: {calibration.get('sample_size', {}).get('total')} "
            "(experimental calibration; not a statistical guarantee)",
            f"- selected T_cos: `{selected.get('cosine_threshold')}`",
            f"- selected T_anchor: `{selected.get('anchor_threshold')}`",
            f"- min_supporting_chunks: `{selected.get('min_supporting_chunks')}`",
            "",
            "| threshold | TP | TN | FP | FN | TPR | TNR | BA |",
            "|---|---:|---:|---:|---:|---:|---:|---:|",
            (
                f"| selected | {selected.get('tp')} | {selected.get('tn')} | "
                f"{selected.get('fp')} | {selected.get('fn')} | "
                f"{selected.get('tpr')} | {selected.get('tnr')} | "
                f"{selected.get('balanced_accuracy')} |"
            ),
        ]
        for alt in calibration.get("alternatives", [])[:5]:
            lines.append(
                f"| T={alt.get('cosine_threshold')}, A={alt.get('anchor_threshold')}, "
                f"m={alt.get('min_supporting_chunks')} | {alt.get('tp')} | "
                f"{alt.get('tn')} | {alt.get('fp')} | {alt.get('fn')} | "
                f"{alt.get('tpr')} | {alt.get('tnr')} | "
                f"{alt.get('balanced_accuracy')} |"
            )
        if calibration.get("warning"):
            lines += ["", f"> {calibration['warning']}"]
    else:
        lines.append("- calibration not provided")

    lines += [
        "",
        "## Control metrics (10 questions)",
        "",
        f"- source_coverage: **{control['source_coverage']}**",
        f"- quote_coverage: **{control['quote_coverage']}**",
        f"- exact_quote_match_rate: **{control['exact_quote_match_rate']}**",
        f"- unsupported_quote_count: **{control['unsupported_quote_count']}**",
        f"- valid_answer_count: **{control['valid_answer_count']}**",
        f"- control_abstention_count: **{control['control_abstention_count']}**",
        f"- error_count: **{control['error_count']}**",
        f"- claim_count: **{control['claim_count']}**",
        f"- semantic_support_proxy_rate: "
        f"**{control['automatic_proxy']['semantic_support_proxy_rate']}**",
        f"- proxy claims supported/partial/unsupported/not_reviewable: "
        f"**{control['automatic_proxy']['supported_claims']}** / "
        f"{control['automatic_proxy']['partially_supported_claims']} / "
        f"{control['automatic_proxy']['unsupported_claims']} / "
        f"{control['automatic_proxy']['not_reviewable_claims']}",
        "",
        "### Manual answer-level metrics",
        "",
        f"- review status: **{control['semantic']['status']}**",
        f"- answer_review_coverage: "
        f"**{control['semantic']['answer_level']['answer_review_coverage']}** "
        f"({control['semantic']['answer_level']['reviewed_answers']} reviewed / "
        f"{control['semantic']['answer_level']['total_eligible_answers']} eligible)",
        f"- fully_supported_answer_rate: "
        f"**{control['semantic']['answer_level']['fully_supported_answer_rate']}** "
        f"({control['semantic']['answer_level']['fully_supported_answer_count']} / "
        f"{control['semantic']['answer_level']['reviewed_answers']} reviewed answers)",
        f"- at_least_partially_supported_answer_rate: "
        f"**{control['semantic']['answer_level']['at_least_partially_supported_answer_rate']}** "
        f"({control['semantic']['answer_level']['at_least_partially_supported_answer_count']} / "
        f"{control['semantic']['answer_level']['reviewed_answers']} reviewed answers)",
        f"- answer verdicts supported/partial/unsupported/not_reviewable: "
        f"**{control['semantic']['answer_level']['answer_verdict_counts']['supported']}** / "
        f"{control['semantic']['answer_level']['answer_verdict_counts']['partially_supported']} / "
        f"{control['semantic']['answer_level']['answer_verdict_counts']['unsupported']} / "
        f"{control['semantic']['answer_level']['answer_verdict_counts']['not_reviewable']}",
        "",
        "### Manual claim-level metrics",
        "",
        f"- claim_review_coverage: "
        f"**{control['semantic']['claim_level']['claim_review_coverage']}** "
        f"({control['semantic']['claim_level']['reviewed_claims']} reviewed / "
        f"{control['semantic']['claim_level']['total_claims']} total claims)",
        f"- claim_support_rate: "
        f"**{control['semantic']['claim_level']['claim_support_rate']}** "
        f"(denominator = reviewed_claims_including_not_reviewable: "
        f"{control['semantic']['claim_level']['supported_claims']} / "
        f"{control['semantic']['claim_level']['reviewed_claims']})",
        f"- reviewable_claim_support_rate: "
        f"**{control['semantic']['claim_level']['reviewable_claim_support_rate']}** "
        f"(denominator = reviewed_claims_excluding_not_reviewable: "
        f"{control['semantic']['claim_level']['supported_claims']} / "
        f"{control['semantic']['claim_level']['reviewable_claims']})",
        f"- not_reviewable claims: "
        f"**{control['semantic']['claim_level']['not_reviewable_claims']}**",
        f"- review status definition: {control['semantic']['review_status_definition']}",
        "",
        "## Trap metrics (5 questions)",
        "",
        f"- abstention_count: **{traps['abstention_count']}**",
        f"- abstained_any_count: **{traps['abstained_any_count']}**",
        f"- weak_abstention_count: **{traps['weak_abstention_count']}**",
        f"- hallucination_count: **{traps['hallucination_count']}**",
        f"- hallucination_rate: **{traps['hallucination_rate']}**",
        f"- invalid_count: **{traps['invalid_count']}**",
        f"- gate_rejected_count: **{traps['gate_rejected_count']}**",
        f"- false_positive_gate_count: **{traps['false_positive_gate_count']}**",
        "",
        "## Per-question results",
        "",
        "| id | set | gate | abstained | sources | quotes | claims | classification |",
        "|---|---|---:|---:|---:|---:|---:|---|",
    ]
    for result in results:
        gate = result.envelope.retrieval.get("gate", {})
        lines.append(
            f"| {result.question_id} | {result.question_set} | "
            f"{int(bool(gate.get('passed')))} | "
            f"{int(result.envelope.abstained)} | {len(result.envelope.sources)} | "
            f"{len(result.envelope.quotes)} | {len(result.envelope.claims)} | "
            f"{result.trap_classification or ''} |"
        )
    lines += [
        "",
        "## Notes",
        "",
        "- Exact quote matching is a whitespace-normalized substring check, not fuzzy matching.",
        "- normalized_match_start/end refer to whitespace-normalized chunk text, not raw offsets.",
        "- answer-level semantic rates are null unless the manual review is complete.",
        "- complete means every answer and every claim was reviewed or explicitly marked not_reviewable; it does not mean all claims are supported.",
        "- claim_support_rate includes not_reviewable claims in its denominator; reviewable_claim_support_rate excludes them.",
        "- semantic_support_proxy_rate is a separate automatic anchor proxy and never replaces manual review.",
        "- Control and trap metrics are never combined into one score.",
        "- No Gemini or paid API was used.",
        "",
    ]
    return "\n".join(lines)
