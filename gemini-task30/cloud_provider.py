"""Облачный провайдер-клиент: только HTTP-вызов локального proxy.

Ключ API здесь отсутствует. Клиент не умеет обращаться к облачному
провайдеру напрямую.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request

import config
from policy import Request
from provider_base import ProviderError, ProviderResponse


class CloudProxyError(ProviderError):
    pass


class ProxyCloudProvider:
    def __init__(
        self,
        *,
        proxy_url: str = config.CLOUD_PROXY_URL,
        model: str = config.CLOUD_MODEL,
        timeout_s: float = config.CLOUD_TIMEOUT_S,
        max_tokens: int = config.CLOUD_MAX_TOKENS,
    ) -> None:
        self.proxy_url = proxy_url.rstrip("/")
        self.model = model
        self.timeout_s = float(timeout_s)
        self.max_tokens = int(max_tokens)

    def health(self, timeout: float = 1.0) -> bool:
        try:
            with urllib.request.urlopen(
                f"{self.proxy_url}/health", timeout=timeout
            ) as response:
                payload = json.loads(response.read().decode("utf-8"))
            return payload.get("status") == "ok"
        except (OSError, ValueError, urllib.error.URLError):
            return False

    def complete(self, request: Request) -> ProviderResponse:
        payload = {
            "id": request.id,
            "text": request.text,
            "model": self.model,
            "max_tokens": self.max_tokens,
            "required_format": request.required_format,
            "private": False,  # router must never call this for private
        }
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            f"{self.proxy_url}/cloud",
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        started = time.monotonic()
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_s) as response:
                data = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            # Never echo the server's internals or any secret.
            detail = ""
            try:
                detail = json.loads(exc.read().decode("utf-8")).get("error", "")
            except Exception:
                pass
            raise CloudProxyError(
                f"cloud proxy HTTP {exc.code}: {detail or 'request failed'}"
            ) from exc
        except (OSError, ValueError, urllib.error.URLError) as exc:
            raise CloudProxyError(f"cloud proxy unavailable: {exc}") from exc

        elapsed_ms = round((time.monotonic() - started) * 1000.0, 1)
        if not data.get("ok", True):
            raise CloudProxyError(str(data.get("error") or "cloud request failed"))
        answer = data.get("answer")
        if not isinstance(answer, str) or not answer.strip():
            raise CloudProxyError("cloud proxy returned no answer")
        usage = data.get("usage") or {}
        return ProviderResponse(
            text=answer,
            provider="cloud",
            model=str(data.get("model") or self.model),
            tokens_in=usage.get("prompt_tokens"),
            tokens_out=usage.get("completion_tokens"),
            elapsed_ms=elapsed_ms,
            mock=bool(data.get("mock")),
            meta={"timings": data.get("timings") or {}},
        )


class MockCloudProvider:
    """Mock для unit-тестов и routing demo; не реальный облачный вызов."""

    def __init__(
        self,
        answers: dict[str, str] | None = None,
        *,
        default: str = "Mock cloud answer with sufficient detail.",
        fail: bool = False,
        mock: bool = True,
    ) -> None:
        self.answers = answers or {}
        self.default = default
        self.fail = fail
        self.mock = mock
        self.calls: list[str] = []

    def health(self, timeout: float = 1.0) -> bool:
        return not self.fail

    def complete(self, request: Request) -> ProviderResponse:
        self.calls.append(request.id)
        if self.fail:
            raise CloudProxyError("mock cloud unavailable")
        answer = self.answers.get(request.id, self.default)
        return ProviderResponse(
            text=answer,
            provider="cloud",
            model="mock-cloud",
            tokens_in=max(1, len(request.text) // 4),
            tokens_out=max(1, len(answer) // 4),
            elapsed_ms=2.0,
            mock=self.mock,
        )
