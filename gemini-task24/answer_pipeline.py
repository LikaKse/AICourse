"""Question -> retrieval -> gate -> answer -> citations -> claims."""

from __future__ import annotations

import hashlib

import settings
from answer_schema import (
    SchemaError,
    abstention_envelope_fields,
    build_source_refs,
    extract_labels,
    is_refusal,
    parse_model_payload,
    validate_envelope,
)
from citation_verifier import verify_quotes
from claim_audit import audit_claims
from llm_client import LLMClient
from models import (
    AnswerEnvelope,
    GateThresholds,
    QuestionResult24,
    RetrievedEvidence,
)
from prompts import build_request, prompt_sha256
from relevance_gate import evaluate_gate


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _abstention(
    *,
    question_id: str,
    question: str,
    evidence: list[RetrievedEvidence],
    gate,
    reason: str,
    stage: str,
    provider: str,
    prompt_hash: str = "",
    validation: dict | None = None,
    error: str | None = None,
) -> AnswerEnvelope:
    errors = [error] if error else []
    if validation is None:
        validation = {}
    validation = {
        "schema_ok": not errors,
        "sources_ok": True,
        "quotes_emitted": 0,
        "quotes_verified": 0,
        "unsupported_quote_count": 0,
        "warnings": [],
        "errors": errors,
        **validation,
    }
    return AnswerEnvelope(
        schema_version=settings.SCHEMA_VERSION,
        question_id=question_id,
        question=question,
        answer=settings.REFUSAL_TEMPLATE,
        sources=[],
        quotes=[],
        rejected_quotes=[],
        claims=[],
        abstained=True,
        abstention=abstention_envelope_fields(reason, stage),
        retrieval={
            "family": settings.DEFAULT_FAMILY,
            "gate": gate.to_dict(),
            "evidence": [item.to_dict() for item in evidence],
        },
        validation=validation,
        generation={
            "provider": provider,
            "prompt_sha256": prompt_hash,
            "error": error,
        },
    )


def run_question(
    *,
    question_id: str,
    question: str,
    question_set: str,
    evidence: list[RetrievedEvidence],
    llm: LLMClient,
    thresholds: GateThresholds,
    top_k: int = settings.TOP_K,
) -> QuestionResult24:
    gate = evaluate_gate(question, evidence, thresholds, top_k=top_k)
    if not gate.passed:
        envelope = _abstention(
            question_id=question_id,
            question=question,
            evidence=evidence[:top_k],
            gate=gate,
            reason="insufficient_relevance",
            stage="retrieval_gate",
            provider=getattr(llm, "provider", "unknown"),
        )
        return QuestionResult24(
            question_id=question_id,
            question_set=question_set,
            question=question,
            envelope=envelope,
        )

    request = build_request(
        question_id=question_id,
        question=question,
        evidence=evidence[:top_k],
    )
    prompt_hash = prompt_sha256(request.user_prompt)
    response = llm.generate(request)
    provider = getattr(llm, "provider", response.provider)
    if response.error:
        envelope = _abstention(
            question_id=question_id,
            question=question,
            evidence=evidence[:top_k],
            gate=gate,
            reason="llm_error",
            stage="generation",
            provider=provider,
            prompt_hash=prompt_hash,
            error=response.error,
        )
        return QuestionResult24(
            question_id=question_id,
            question_set=question_set,
            question=question,
            envelope=envelope,
            error=response.error,
        )

    try:
        payload = parse_model_payload(response.text)
    except SchemaError as exc:
        envelope = _abstention(
            question_id=question_id,
            question=question,
            evidence=evidence[:top_k],
            gate=gate,
            reason="invalid_output",
            stage="schema",
            provider=provider,
            prompt_hash=prompt_hash,
            error=str(exc),
        )
        return QuestionResult24(
            question_id=question_id,
            question_set=question_set,
            question=question,
            envelope=envelope,
            error=str(exc),
        )

    if payload.abstained:
        if payload.quotes:
            envelope = _abstention(
                question_id=question_id,
                question=question,
                evidence=evidence[:top_k],
                gate=gate,
                reason="invalid_output",
                stage="schema",
                provider=provider,
                prompt_hash=prompt_hash,
                error="abstained answer contains quotes",
            )
            return QuestionResult24(
                question_id=question_id,
                question_set=question_set,
                question=question,
                envelope=envelope,
                error="abstained answer contains quotes",
            )
        envelope = _abstention(
            question_id=question_id,
            question=question,
            evidence=evidence[:top_k],
            gate=gate,
            reason="model_abstained",
            stage="generation",
            provider=provider,
            prompt_hash=prompt_hash,
        )
        envelope.answer = payload.answer.strip() or settings.REFUSAL_TEMPLATE
        if not is_refusal(envelope.answer):
            envelope.answer = settings.REFUSAL_TEMPLATE
        return QuestionResult24(
            question_id=question_id,
            question_set=question_set,
            question=question,
            envelope=envelope,
        )

    verified, rejected = verify_quotes(
        quotes=[
            {"text": item.text, "source_label": item.source_label}
            for item in payload.quotes
        ],
        evidence=evidence[:top_k],
    )
    emitted = len(payload.quotes)
    if not verified:
        validation = {
            "quotes_emitted": emitted,
            "quotes_verified": 0,
            "unsupported_quote_count": emitted,
            "rejected_quotes": rejected,
            "warnings": ["no verified quotes"],
        }
        envelope = _abstention(
            question_id=question_id,
            question=question,
            evidence=evidence[:top_k],
            gate=gate,
            reason="no_verified_quotes",
            stage="citation_verification",
            provider=provider,
            prompt_hash=prompt_hash,
            validation=validation,
        )
        return QuestionResult24(
            question_id=question_id,
            question_set=question_set,
            question=question,
            envelope=envelope,
        )

    answer_labels = extract_labels(payload.answer)
    quote_labels = [item.source_label for item in verified]
    if not answer_labels:
        envelope = _abstention(
            question_id=question_id,
            question=question,
            evidence=evidence[:top_k],
            gate=gate,
            reason="missing_answer_labels",
            stage="citation_verification",
            provider=provider,
            prompt_hash=prompt_hash,
            validation={
                "quotes_emitted": emitted,
                "quotes_verified": len(verified),
                "unsupported_quote_count": len(rejected),
                "rejected_quotes": rejected,
                "warnings": ["answer has no source labels"],
            },
        )
        return QuestionResult24(
            question_id=question_id,
            question_set=question_set,
            question=question,
            envelope=envelope,
        )
    missing_quote_labels = [
        label for label in answer_labels if label not in set(quote_labels)
    ]
    if missing_quote_labels:
        envelope = _abstention(
            question_id=question_id,
            question=question,
            evidence=evidence[:top_k],
            gate=gate,
            reason="answer_label_without_quote",
            stage="citation_verification",
            provider=provider,
            prompt_hash=prompt_hash,
            validation={
                "quotes_emitted": emitted,
                "quotes_verified": len(verified),
                "unsupported_quote_count": len(rejected),
                "rejected_quotes": rejected,
                "warnings": [f"labels without quotes: {missing_quote_labels}"],
            },
        )
        return QuestionResult24(
            question_id=question_id,
            question_set=question_set,
            question=question,
            envelope=envelope,
        )

    labels: list[str] = []
    for label in answer_labels + quote_labels:
        if label not in labels:
            labels.append(label)
    try:
        sources = build_source_refs(labels, evidence[:top_k])
    except SchemaError as exc:
        envelope = _abstention(
            question_id=question_id,
            question=question,
            evidence=evidence[:top_k],
            gate=gate,
            reason="unknown_source_label",
            stage="source_resolution",
            provider=provider,
            prompt_hash=prompt_hash,
            error=str(exc),
        )
        return QuestionResult24(
            question_id=question_id,
            question_set=question_set,
            question=question,
            envelope=envelope,
            error=str(exc),
        )

    claims = audit_claims(payload.answer, verified)
    validation = {
        "schema_ok": True,
        "sources_ok": True,
        "quotes_emitted": emitted,
        "quotes_verified": len(verified),
        "unsupported_quote_count": len(rejected),
        "rejected_quotes": rejected,
        "warnings": [],
        "errors": [],
    }
    envelope = AnswerEnvelope(
        schema_version=settings.SCHEMA_VERSION,
        question_id=question_id,
        question=question,
        answer=payload.answer,
        sources=sources,
        quotes=verified,
        rejected_quotes=rejected,
        claims=claims,
        abstained=False,
        abstention=None,
        retrieval={
            "family": settings.DEFAULT_FAMILY,
            "gate": gate.to_dict(),
            "evidence": [item.to_dict() for item in evidence[:top_k]],
        },
        validation=validation,
        generation={
            "provider": provider,
            "prompt_sha256": prompt_hash,
            "context_sha256": _sha256(request.user_prompt),
        },
    )
    errors = validate_envelope(envelope)
    if errors:
        envelope.validation["schema_ok"] = False
        envelope.validation["errors"] = errors
    return QuestionResult24(
        question_id=question_id,
        question_set=question_set,
        question=question,
        envelope=envelope,
    )
