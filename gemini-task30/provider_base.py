"""Общие типы провайдеров Day30."""

from __future__ import annotations

from dataclasses import dataclass, field


class ProviderError(RuntimeError):
    """Провайдер недоступен или вернул ошибку."""


@dataclass
class ProviderResponse:
    text: str
    provider: str
    model: str = ""
    tokens_in: int | None = None
    tokens_out: int | None = None
    elapsed_ms: float = 0.0
    mock: bool = False
    meta: dict = field(default_factory=dict)
