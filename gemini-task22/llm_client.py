"""Единый LLM-интерфейс: FakeLLM offline и GeminiLLM только по явному разрешению."""

from __future__ import annotations

import os
import time
from dataclasses import dataclass
from typing import Any, Protocol

import settings
from models import LLMRequest, LLMResponse


class LLMError(RuntimeError):
    pass


class LiveLLMDisabled(LLMError):
    pass


class LiveBudget:
    def __init__(self, planned: int, hard_limit: int) -> None:
        if planned < 0 or hard_limit <= 0:
            raise ValueError("Некорректный бюджет live-запросов")
        if planned > hard_limit:
            raise LiveLLMDisabled(
                f"planned_requests={planned} превышает hard_limit={hard_limit}"
            )
        self.planned = planned
        self.hard_limit = hard_limit
        self.used = 0

    def consume(self) -> None:
        if self.used >= self.hard_limit:
            raise LiveLLMDisabled(
                f"Достигнут hard_limit live-запросов: {self.hard_limit}"
            )
        self.used += 1


class LLMClient(Protocol):
    is_live: bool

    def generate(self, request: LLMRequest) -> LLMResponse: ...


class FakeLLM:
    is_live = False

    def __init__(self, responses: dict[tuple[str, str], str] | None = None) -> None:
        self.responses = responses or {}
        self.calls: list[LLMRequest] = []

    def generate(self, request: LLMRequest) -> LLMResponse:
        self.calls.append(request)
        question_id = str(request.metadata.get("question_id", ""))
        mode = str(request.metadata.get("mode", ""))
        answer = self.responses.get(
            (question_id, mode),
            "Я не располагаю проверенной информацией об этом проекте.",
        )
        if isinstance(answer, Exception):
            return LLMResponse(
                text="",
                model=request.model,
                params=_params(request),
                error=str(answer),
            )
        return LLMResponse(
            text=answer,
            model=request.model,
            params=_params(request),
            usage={"input_tokens": None, "output_tokens": None, "total_tokens": None},
            latency_ms=0.0,
        )


class GeminiLLM:
    is_live = True

    def __init__(
        self,
        *,
        allow_live: bool,
        api_key: str | None = None,
        budget: LiveBudget | None = None,
    ) -> None:
        if not allow_live:
            raise LiveLLMDisabled("GeminiLLM требует --allow-live")
        key = api_key or os.environ.get("GEMINI_API_KEY")
        if not key:
            raise LiveLLMDisabled("GEMINI_API_KEY не задан")
        try:
            from google import genai
            from google.genai import types
        except ImportError as exc:
            raise LiveLLMDisabled(
                "google-genai не установлен; offline-режим использует FakeLLM"
            ) from exc
        self._genai = genai
        self._types = types
        self._client = genai.Client(api_key=key)
        self._budget = budget or LiveBudget(0, settings.HARD_LIVE_REQUEST_LIMIT)

    def generate(self, request: LLMRequest) -> LLMResponse:
        self._budget.consume()
        started = time.monotonic()
        last_error: str | None = None
        for attempt in range(1, settings.LLM_RETRY_ATTEMPTS + 1):
            try:
                config = self._types.GenerateContentConfig(
                    temperature=request.temperature,
                    top_p=request.top_p,
                    max_output_tokens=request.max_output_tokens,
                    thinking_config=self._types.ThinkingConfig(
                        thinking_level=request.thinking_level
                    ),
                )
                response = self._client.models.generate_content(
                    model=request.model,
                    contents=request.user_prompt,
                    config=config,
                )
                text = getattr(response, "text", "") or ""
                usage = getattr(response, "usage_metadata", None)
                usage_payload = {}
                if usage is not None:
                    for name in ("prompt_token_count", "candidates_token_count", "total_token_count"):
                        value = getattr(usage, name, None)
                        if value is not None:
                            usage_payload[name] = value
                return LLMResponse(
                    text=text,
                    model=request.model,
                    params=_params(request),
                    usage=usage_payload,
                    latency_ms=round((time.monotonic() - started) * 1000, 1),
                )
            except Exception as exc:  # pragma: no cover - live-only
                last_error = f"{type(exc).__name__}: {exc}"
                if attempt >= settings.LLM_RETRY_ATTEMPTS:
                    break
                time.sleep(min(2 ** (attempt - 1), 4))
        return LLMResponse(
            text="",
            model=request.model,
            params=_params(request),
            latency_ms=round((time.monotonic() - started) * 1000, 1),
            error=last_error or "unknown live LLM error",
        )


def _params(request: LLMRequest) -> dict[str, Any]:
    return {
        "temperature": request.temperature,
        "top_p": request.top_p,
        "max_output_tokens": request.max_output_tokens,
        "thinking_level": request.thinking_level,
    }


def scripted_fake_answers(questions) -> dict[tuple[str, str], str]:
    """Offline-сценарий: RAG почти корректен, Q09 — generation miss, Q10 — partial."""
    answers: dict[tuple[str, str], str] = {}
    for question in questions:
        answers[(question.id, "no-rag")] = (
            "Я не располагаю проверенной информацией об этом проекте."
        )
        if question.id == "q09_demo_observations":
            answers[(question.id, "rag")] = (
                "Demo показывает 3 наблюдения и 1 отчёт; observation_ids=[1, 2, 3]. [S1]"
            )
        elif question.id == "q10_model_payload":
            answers[(question.id, "rag")] = (
                "При is_error=True возвращается error; при is_error=False — source=mcp и tool. [S1]"
            )
        else:
            answers[(question.id, "rag")] = question.expected_answer + " [S1]"
    return answers
