"""Offline RAG pipeline: retrieval → gate → context → fake LLM → validation.

Retry: не более одной повторной попытки при ошибке формата/цитирования.
После второго провала возвращается abstain. Gate rejection не вызывает LLM.
"""

from __future__ import annotations

from typing import Protocol

import settings
from backends import LLMBackend
from citations import validate_citations
from context_manager import ContextManager
from models import (
    CitationValidation,
    GateDecision,
    LLMRequest,
    QuestionResult,
    RetrievedChunk,
)
from prompts import build_retry_user_prompt
from retrieval import Retriever
from schema import SchemaError, parse_model_payload
from token_accounting import render_chatml


class Gate(Protocol):
    def evaluate(self, question: str, retrieved: list[RetrievedChunk]) -> GateDecision: ...


class AllowAllGate:
    def evaluate(self, question: str, retrieved: list[RetrievedChunk]) -> GateDecision:
        return GateDecision(passed=True, reason="allow_all")


class RejectAllGate:
    def __init__(self, reason: str = "rejected") -> None:
        self.reason = reason

    def evaluate(self, question: str, retrieved: list[RetrievedChunk]) -> GateDecision:
        return GateDecision(passed=False, reason=self.reason)


def _abstain_result(
    *,
    question_id: str,
    question: str,
    question_set: str,
    top_k: int,
    retrieval: list[RetrievedChunk],
    gate: GateDecision,
    context,
    prompt: str,
    prompt_tokens: int,
    attempts: int,
    backend_id: str,
    stage: str,
    errors: tuple[str, ...],
    validation_ok: bool,
) -> QuestionResult:
    return QuestionResult(
        question_id=question_id,
        question=question,
        question_set=question_set,
        top_k=top_k,
        retrieval=tuple(retrieval),
        gate=gate,
        context=context,
        prompt=prompt,
        prompt_tokens=prompt_tokens,
        answer=settings.REFUSAL_TEMPLATE,
        abstained=True,
        sources=(),
        quotes=(),
        validation_ok=validation_ok,
        validation_errors=errors,
        attempts=attempts,
        retries=max(0, attempts - 1),
        backend_id=backend_id,
        stage=stage,
    )


class RAGPipeline:
    def __init__(
        self,
        *,
        retriever: Retriever,
        context_manager: ContextManager,
        backend: LLMBackend,
        gate: Gate | None = None,
    ) -> None:
        self.retriever = retriever
        self.context_manager = context_manager
        self.backend = backend
        self.gate = gate or AllowAllGate()

    def run(
        self,
        *,
        question_id: str,
        question: str,
        question_set: str = "control",
        top_k: int = settings.DEFAULT_TOP_K,
    ) -> QuestionResult:
        retrieved = self.retriever.retrieve(question, top_k=top_k)
        gate = self.gate.evaluate(question, retrieved)
        if not gate.passed:
            return _abstain_result(
                question_id=question_id,
                question=question,
                question_set=question_set,
                top_k=top_k,
                retrieval=retrieved,
                gate=gate,
                context=None,
                prompt="",
                prompt_tokens=0,
                attempts=0,
                backend_id="none",
                stage="gate",
                errors=(f"gate:{gate.reason}",),
                validation_ok=True,
            )

        context = self.context_manager.select(question, retrieved, top_k=top_k)
        if context.context_overflow:
            return _abstain_result(
                question_id=question_id,
                question=question,
                question_set=question_set,
                top_k=top_k,
                retrieval=retrieved,
                gate=gate,
                context=context,
                prompt=context.user_prompt,
                prompt_tokens=context.prompt_tokens,
                attempts=0,
                backend_id="none",
                stage="context_overflow",
                errors=("context_overflow",),
                validation_ok=True,
            )

        prompt = context.user_prompt
        prompt_tokens = context.prompt_tokens
        attempts = 0
        validation: CitationValidation | None = None
        payload = None
        backend_id = "none"
        retry_reason = ""

        while True:
            request = LLMRequest(
                question_id=question_id,
                prompt=prompt,
                attempt=attempts,
                retry_reason=retry_reason,
                top_k=top_k,
                context_size=context.budget.context_size,
            )
            response = self.backend.generate(request)
            attempts += 1
            backend_id = response.backend_id
            if response.error:
                errors = (f"backend_error:{response.error}",)
                if attempts >= 2:
                    return _abstain_result(
                        question_id=question_id,
                        question=question,
                        question_set=question_set,
                        top_k=top_k,
                        retrieval=retrieved,
                        gate=gate,
                        context=context,
                        prompt=prompt,
                        prompt_tokens=prompt_tokens,
                        attempts=attempts,
                        backend_id=backend_id,
                        stage="backend_error",
                        errors=errors,
                        validation_ok=False,
                    )
                retry_reason = errors[0]
                prompt = build_retry_user_prompt(
                    question, context.included, retry_reason
                )
                prompt_tokens = self.context_manager.tokenizer.count(
                    render_chatml(self.context_manager.system_prompt, prompt)
                )
                continue

            try:
                payload = parse_model_payload(response.text)
            except SchemaError as exc:
                errors = (f"schema:{exc}",)
                validation = None
            else:
                validation = validate_citations(payload, context.included)
                errors = validation.errors

            if validation is not None and validation.ok:
                if payload.abstained:
                    return _abstain_result(
                        question_id=question_id,
                        question=question,
                        question_set=question_set,
                        top_k=top_k,
                        retrieval=retrieved,
                        gate=gate,
                        context=context,
                        prompt=prompt,
                        prompt_tokens=prompt_tokens,
                        attempts=attempts,
                        backend_id=backend_id,
                        stage="model_abstained",
                        errors=(),
                        validation_ok=True,
                    )
                return QuestionResult(
                    question_id=question_id,
                    question=question,
                    question_set=question_set,
                    top_k=top_k,
                    retrieval=tuple(retrieved),
                    gate=gate,
                    context=context,
                    prompt=prompt,
                    prompt_tokens=prompt_tokens,
                    answer=payload.answer,
                    abstained=False,
                    sources=validation.sources,
                    quotes=validation.quotes,
                    validation_ok=True,
                    validation_errors=(),
                    attempts=attempts,
                    retries=max(0, attempts - 1),
                    backend_id=backend_id,
                    stage="ok",
                )

            if attempts >= 2:
                return _abstain_result(
                    question_id=question_id,
                    question=question,
                    question_set=question_set,
                    top_k=top_k,
                    retrieval=retrieved,
                    gate=gate,
                    context=context,
                    prompt=prompt,
                    prompt_tokens=prompt_tokens,
                    attempts=attempts,
                    backend_id=backend_id,
                    stage="validation",
                    errors=tuple(errors),
                    validation_ok=False,
                )
            retry_reason = errors[0] if errors else "validation_error"
            prompt = build_retry_user_prompt(
                question, context.included, retry_reason
            )
            prompt_tokens = self.context_manager.tokenizer.count(
                render_chatml(self.context_manager.system_prompt, prompt)
            )
