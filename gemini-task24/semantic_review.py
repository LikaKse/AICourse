"""Manual claim-level semantic review with hash-bound verdicts."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from claim_audit import answer_claim_verdict
from models import QuestionResult24

VALID_VERDICTS = {"supported", "partially_supported", "unsupported", "not_reviewable"}


class SemanticReviewError(RuntimeError):
    pass


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def answer_sha256(result: QuestionResult24) -> str:
    return _sha256(result.envelope.answer)


def quotes_sha256(result: QuestionResult24) -> str:
    payload = [quote.to_dict() for quote in result.envelope.quotes]
    return _sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True))


def build_review_template(results: list[QuestionResult24], *, run_id: str) -> dict[str, Any]:
    items: list[dict[str, Any]] = []
    for result in results:
        if result.question_set != "control":
            continue
        if result.envelope.abstained or result.error:
            continue
        items.append(
            {
                "question_id": result.question_id,
                "answer_sha256": answer_sha256(result),
                "quotes_sha256": quotes_sha256(result),
                "answer_verdict": None,
                "reviewer": None,
                "reviewed_at": None,
                "notes": "",
                "claims": [
                    {
                        "claim_id": claim.claim_id,
                        "claim_sha256": claim.claim_sha256,
                        "supporting_quote_ids": list(claim.supporting_quote_ids),
                        "verdict": None,
                        "notes": "",
                    }
                    for claim in result.envelope.claims
                ],
            }
        )
    return {
        "schema_version": "day24-semantic-review-v1",
        "run_id": run_id,
        "status": "pending",
        "items": items,
    }


def load_review(path: str | Path) -> dict[str, Any]:
    path = Path(path)
    if not path.is_file():
        raise SemanticReviewError(f"Нет semantic review: {path}")
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise SemanticReviewError(f"Битый semantic review JSON: {exc}") from exc
    if not isinstance(payload.get("items"), list):
        raise SemanticReviewError("semantic review должен содержать items[]")
    return payload


def _validate_verdict(value: Any, where: str) -> str:
    if value not in VALID_VERDICTS:
        raise SemanticReviewError(f"{where}: неверный verdict {value!r}")
    return str(value)


def apply_review(
    results: list[QuestionResult24],
    review: dict[str, Any],
) -> dict[str, Any]:
    by_id = {item["question_id"]: item for item in review["items"]}
    control_results = [
        result
        for result in results
        if result.question_set == "control"
        and not result.envelope.abstained
        and not result.error
    ]
    reviewed = 0
    any_review = False
    all_claims_reviewed = True
    for result in control_results:
        item = by_id.get(result.question_id)
        if item is None:
            all_claims_reviewed = False
            continue
        if item.get("answer_sha256") != answer_sha256(result):
            raise SemanticReviewError(
                f"{result.question_id}: answer_sha256 не совпадает"
            )
        if item.get("quotes_sha256") != quotes_sha256(result):
            raise SemanticReviewError(
                f"{result.question_id}: quotes_sha256 не совпадает"
            )
        review_claims = {
            claim["claim_id"]: claim for claim in item.get("claims", [])
        }
        if len(review_claims) != len(result.envelope.claims):
            raise SemanticReviewError(
                f"{result.question_id}: состав claims не совпадает"
            )
        for claim in result.envelope.claims:
            review_claim = review_claims.get(claim.claim_id)
            if review_claim is None:
                raise SemanticReviewError(
                    f"{result.question_id}/{claim.claim_id}: claim отсутствует в review"
                )
            if review_claim.get("claim_sha256") != claim.claim_sha256:
                raise SemanticReviewError(
                    f"{result.question_id}/{claim.claim_id}: claim_sha256 не совпадает"
                )
            verdict = review_claim.get("verdict")
            if verdict is None:
                all_claims_reviewed = False
                continue
            any_review = True
            claim.manual_verdict = _validate_verdict(
                verdict, f"{result.question_id}/{claim.claim_id}"
            )
            quote_ids = review_claim.get("supporting_quote_ids", [])
            valid_ids = {quote.quote_id for quote in result.envelope.quotes}
            if any(quote_id not in valid_ids for quote_id in quote_ids):
                raise SemanticReviewError(
                    f"{result.question_id}/{claim.claim_id}: неизвестный quote_id"
                )
            if claim.manual_verdict == "supported" and not quote_ids:
                raise SemanticReviewError(
                    f"{result.question_id}/{claim.claim_id}: supported без цитаты"
                )
            claim.supporting_quote_ids = list(quote_ids)
            claim.notes = str(review_claim.get("notes", ""))
        if item.get("answer_verdict") is None:
            all_claims_reviewed = False
            continue
        any_review = True
        expected = _validate_verdict(
            item["answer_verdict"], f"{result.question_id}/answer"
        )
        actual = answer_claim_verdict(result.envelope.claims)
        if expected == "supported" and actual != "supported":
            raise SemanticReviewError(
                f"{result.question_id}: supported answer требует все claims supported"
            )
        if expected == "partially_supported" and actual not in {
            "supported",
            "partially_supported",
        }:
            raise SemanticReviewError(
                f"{result.question_id}: partially_supported answer не имеет "
                "подтверждённых claims"
            )
        result.semantic_answer_verdict = expected
        reviewed += 1

    total = len(control_results)
    if reviewed >= total and total > 0 and all_claims_reviewed:
        status = "complete"
    elif any_review:
        status = "partial"
    else:
        status = "pending"
    return {
        "status": status,
        "reviewed_answers": reviewed,
        "total_answers": total,
        "all_claims_reviewed": all_claims_reviewed,
    }


def _empty_semantic_summary(total_answers: int, total_claims: int) -> dict[str, Any]:
    return {
        "status": "pending",
        "answer_level": {
            "total_eligible_answers": total_answers,
            "reviewed_answers": 0,
            "answer_review_coverage": (
                round(0 / total_answers, 6) if total_answers else None
            ),
            "fully_supported_answer_count": 0,
            "at_least_partially_supported_answer_count": 0,
            "fully_supported_answer_rate": None,
            "at_least_partially_supported_answer_rate": None,
            "denominator": "reviewed_answers",
            "answer_verdict_counts": {
                "supported": 0,
                "partially_supported": 0,
                "unsupported": 0,
                "not_reviewable": 0,
            },
        },
        "claim_level": {
            "total_claims": total_claims,
            "reviewed_claims": 0,
            "reviewable_claims": 0,
            "claim_review_coverage": (
                round(0 / total_claims, 6) if total_claims else None
            ),
            "supported_claims": 0,
            "partially_supported_claims": 0,
            "unsupported_claims": 0,
            "not_reviewable_claims": 0,
            "claim_support_rate": None,
            "claim_support_rate_denominator": (
                "reviewed_claims_including_not_reviewable"
            ),
            "reviewable_claim_support_rate": None,
            "reviewable_claim_support_rate_denominator": (
                "reviewed_claims_excluding_not_reviewable"
            ),
        },
        "review_status_definition": (
            "complete = all answers and all claims are reviewed or explicitly "
            "marked not_reviewable; complete does not mean all claims are supported"
        ),
    }


def semantic_summary(
    results: list[QuestionResult24],
    review: dict[str, Any] | None,
) -> dict[str, Any]:
    control_results = [
        result
        for result in results
        if result.question_set == "control"
        and not result.envelope.abstained
        and not result.error
    ]
    total_answers = len(control_results)
    claims = [claim for result in control_results for claim in result.envelope.claims]
    total_claims = len(claims)
    if review is None:
        return _empty_semantic_summary(total_answers, total_claims)
    apply_status = apply_review(results, review)
    reviewed_claims = [claim for claim in claims if claim.manual_verdict is not None]
    supported = [
        claim for claim in reviewed_claims if claim.manual_verdict == "supported"
    ]
    partial = [
        claim
        for claim in reviewed_claims
        if claim.manual_verdict == "partially_supported"
    ]
    unsupported = [
        claim for claim in reviewed_claims if claim.manual_verdict == "unsupported"
    ]
    not_reviewable = [
        claim
        for claim in reviewed_claims
        if claim.manual_verdict == "not_reviewable"
    ]
    answer_counts = {
        "supported": 0,
        "partially_supported": 0,
        "unsupported": 0,
        "not_reviewable": 0,
    }
    for result in control_results:
        verdict = result.semantic_answer_verdict
        if verdict in answer_counts:
            answer_counts[verdict] += 1
    reviewed_answers = apply_status["reviewed_answers"]
    fully_supported_answers = answer_counts["supported"]
    at_least_partial_answers = (
        answer_counts["supported"] + answer_counts["partially_supported"]
    )
    reviewable_claims = len(reviewed_claims) - len(not_reviewable)
    complete = apply_status["status"] == "complete"
    return {
        "status": apply_status["status"],
        "answer_level": {
            "total_eligible_answers": total_answers,
            "reviewed_answers": reviewed_answers,
            "answer_review_coverage": (
                round(reviewed_answers / total_answers, 6)
                if total_answers
                else None
            ),
            "fully_supported_answer_count": fully_supported_answers,
            "at_least_partially_supported_answer_count": at_least_partial_answers,
            "fully_supported_answer_rate": (
                round(fully_supported_answers / reviewed_answers, 6)
                if complete and reviewed_answers
                else None
            ),
            "at_least_partially_supported_answer_rate": (
                round(at_least_partial_answers / reviewed_answers, 6)
                if complete and reviewed_answers
                else None
            ),
            "denominator": "reviewed_answers",
            "answer_verdict_counts": answer_counts,
        },
        "claim_level": {
            "total_claims": total_claims,
            "reviewed_claims": len(reviewed_claims),
            "reviewable_claims": reviewable_claims,
            "claim_review_coverage": (
                round(len(reviewed_claims) / total_claims, 6)
                if total_claims
                else None
            ),
            "supported_claims": len(supported),
            "partially_supported_claims": len(partial),
            "unsupported_claims": len(unsupported),
            "not_reviewable_claims": len(not_reviewable),
            "claim_support_rate": (
                round(len(supported) / len(reviewed_claims), 6)
                if complete and reviewed_claims
                else None
            ),
            "claim_support_rate_denominator": (
                "reviewed_claims_including_not_reviewable"
            ),
            "reviewable_claim_support_rate": (
                round(len(supported) / reviewable_claims, 6)
                if complete and reviewable_claims
                else None
            ),
            "reviewable_claim_support_rate_denominator": (
                "reviewed_claims_excluding_not_reviewable"
            ),
        },
        "review_status_definition": (
            "complete = all answers and all claims are reviewed or explicitly "
            "marked not_reviewable; complete does not mean all claims are supported"
        ),
    }
