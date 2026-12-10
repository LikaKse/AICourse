"""LLM backend-интерфейс и offline FakeBackend.

Активный CloudBackend и локальный Qwen backend в M1 не реализуются.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Protocol

from models import LLMRequest, LLMResponse


class BackendNotConfigured(RuntimeError):
    """Backend намеренно недоступен в M1."""


class LLMBackend(Protocol):
    backend_id: str

    def generate(self, request: LLMRequest) -> LLMResponse: ...


def json_payload(
    answer: str,
    quotes: Sequence[dict[str, str]] = (),
    *,
    abstained: bool = False,
) -> str:
    return json.dumps(
        {
            "answer": answer,
            "abstained": abstained,
            "quotes": list(quotes),
        },
        ensure_ascii=False,
    )


@dataclass
class FakeBackend:
    """Scripted backend для offline-тестов и pipeline.

    responses: question_id -> строка или список строк по попыткам.
    """

    responses: Mapping[str, str | Sequence[str]] | Callable[[LLMRequest], str]
    backend_id: str = "fake"
    requests: list[LLMRequest] = field(default_factory=list)

    def generate(self, request: LLMRequest) -> LLMResponse:
        self.requests.append(request)
        if callable(self.responses):
            text = self.responses(request)
        else:
            scripted = self.responses.get(request.question_id)
            if scripted is None:
                return LLMResponse(
                    text="",
                    backend_id=self.backend_id,
                    error=f"no scripted response for {request.question_id}",
                )
            if isinstance(scripted, str):
                text = scripted
            else:
                index = min(request.attempt, len(scripted) - 1)
                text = scripted[index]
        if isinstance(text, BaseException):
            return LLMResponse(
                text="",
                backend_id=self.backend_id,
                error=f"{type(text).__name__}: {text}",
            )
        return LLMResponse(text=text, backend_id=self.backend_id)


@dataclass
class CloudBackendDisabled:
    """Заглушка: облачные вызовы в M1 запрещены."""

    backend_id: str = "cloud-disabled"
    reason: str = "cloud backend is disabled in M1; separate approval required"

    def generate(self, request: LLMRequest) -> LLMResponse:
        raise BackendNotConfigured(self.reason)


@dataclass
class LocalQwenBackendUnavailable:
    """Заглушка: реальный Day27 backend появится в M3."""

    backend_id: str = "local-qwen-unavailable"
    reason: str = "local Qwen generation is not implemented in M1"

    def generate(self, request: LLMRequest) -> LLMResponse:
        raise BackendNotConfigured(self.reason)
