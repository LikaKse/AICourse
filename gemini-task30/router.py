"""Программный router: local-first, проверка ответа, cloud fallback.

Private-ветка завершается до любого обращения к cloud provider. Это
обеспечивается кодом, а не системным промптом.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

from metrics import estimate_cost
from policy import Decision, Request, ValidationResult, classify, validate_local_answer
from provider_base import ProviderError, ProviderResponse


@dataclass
class RouteResult:
    request: Request
    decision: Decision
    local: ProviderResponse | None
    local_validation: ValidationResult | None
    local_error: str | None
    cloud: ProviderResponse | None
    cloud_error: str | None
    final_provider: str
    final_answer: str
    private: bool
    privacy_protected: bool
    category: str
    cloud_attempted: bool
    mode: str
    reason: str
    elapsed_ms: float
    cost_estimate: float = 0.0
    mock_cloud: bool = False

    def safe_metadata(self) -> dict:
        """Метаданные без текста запроса/ответа (для CSV/логов)."""

        return {
            "id": self.request.id,
            "category": self.category,
            "policy_category": self.decision.category,
            "private": self.private,
            "privacy_protected": self.privacy_protected,
            "local_valid": bool(self.local_validation and self.local_validation.ok),
            "local_error": bool(self.local_error),
            "cloud_attempted": self.cloud_attempted,
            "cloud_error": bool(self.cloud_error),
            "final_provider": self.final_provider,
            "mode": self.mode,
            "reason": self.reason,
            "elapsed_ms": round(self.elapsed_ms, 1),
            "local_tokens_in": self.local.tokens_in if self.local else None,
            "local_tokens_out": self.local.tokens_out if self.local else None,
            "cloud_tokens_in": self.cloud.tokens_in if self.cloud else None,
            "cloud_tokens_out": self.cloud.tokens_out if self.cloud else None,
            "cost_estimate": self.cost_estimate,
            "mock_cloud": self.mock_cloud,
        }


class Router:
    def __init__(
        self,
        local_provider: Any,
        cloud_provider: Any | None,
        *,
        online: bool,
        force_offline: bool = False,
        cost_input_per_1m: float = 0.27,
        cost_output_per_1m: float = 1.10,
    ) -> None:
        self.local = local_provider
        self.cloud = cloud_provider
        self.online = bool(online)
        self.force_offline = bool(force_offline)
        self.cost_input_per_1m = float(cost_input_per_1m)
        self.cost_output_per_1m = float(cost_output_per_1m)

    def handle(self, request: Request) -> RouteResult:
        started = time.monotonic()
        decision = classify(request.text, private_flag=request.private)
        mode = "OFFLINE" if (self.force_offline or not self.online) else "ONLINE"

        local: ProviderResponse | None = None
        local_validation: ValidationResult | None = None
        local_error: str | None = None
        try:
            if self.local is None:
                raise ProviderError("local provider is not configured")
            local = self.local.complete(request)
            local_validation = validate_local_answer(
                request.text,
                local.text,
                required_format=request.required_format,
            )
        except ProviderError as exc:
            local_error = str(exc)
        except Exception as exc:  # fail closed, but keep a safe message
            local_error = f"local provider error: {type(exc).__name__}"

        # Private: never touch cloud, regardless of local answer quality.
        if decision.private:
            return self._finish(
                request=request,
                decision=decision,
                local=local,
                local_validation=local_validation,
                local_error=local_error,
                cloud=None,
                cloud_error=None,
                final_provider="local" if local is not None else "none",
                final_answer=local.text if local is not None else "",
                cloud_attempted=False,
                mode=mode,
                reason="private: local only; cloud blocked by policy",
                started=started,
                privacy_protected=True,
            )

        if local is not None and local_validation is not None and local_validation.ok:
            return self._finish(
                request=request,
                decision=decision,
                local=local,
                local_validation=local_validation,
                local_error=None,
                cloud=None,
                cloud_error=None,
                final_provider="local",
                final_answer=local.text,
                cloud_attempted=False,
                mode=mode,
                reason="local answer passed technical validation",
                started=started,
                privacy_protected=False,
            )

        # No cloud in offline mode: keep local answer/error and report it.
        if mode == "OFFLINE":
            reason = (
                "OFFLINE: local answer invalid; cloud fallback disabled"
                if local is not None
                else "OFFLINE: local provider unavailable; cloud fallback disabled"
            )
            return self._finish(
                request=request,
                decision=decision,
                local=local,
                local_validation=local_validation,
                local_error=local_error,
                cloud=None,
                cloud_error=None,
                final_provider="local" if local is not None else "none",
                final_answer=local.text if local is not None else "",
                cloud_attempted=False,
                mode="OFFLINE",
                reason=reason,
                started=started,
                privacy_protected=False,
            )

        if self.cloud is None:
            return self._finish(
                request=request,
                decision=decision,
                local=local,
                local_validation=local_validation,
                local_error=local_error,
                cloud=None,
                cloud_error="cloud provider is not configured",
                final_provider="local" if local is not None else "none",
                final_answer=local.text if local is not None else "",
                cloud_attempted=False,
                mode=mode,
                reason="local invalid; cloud not configured; local retained",
                started=started,
                privacy_protected=False,
            )

        cloud: ProviderResponse | None = None
        cloud_error: str | None = None
        cloud_validation: ValidationResult | None = None
        try:
            cloud = self.cloud.complete(request)
            cloud_validation = validate_local_answer(
                request.text,
                cloud.text,
                required_format=request.required_format,
            )
            if not cloud_validation.ok:
                cloud_error = "cloud answer failed technical validation"
        except ProviderError as exc:
            cloud_error = str(exc)
        except Exception as exc:
            cloud_error = f"cloud provider error: {type(exc).__name__}"

        if cloud is not None and cloud_error is None:
            cost = estimate_cost(
                cloud.tokens_in,
                cloud.tokens_out,
                input_per_1m=self.cost_input_per_1m,
                output_per_1m=self.cost_output_per_1m,
            )
            return self._finish(
                request=request,
                decision=decision,
                local=local,
                local_validation=local_validation,
                local_error=local_error,
                cloud=cloud,
                cloud_error=None,
                final_provider="cloud",
                final_answer=cloud.text,
                cloud_attempted=True,
                mode=mode,
                reason=(
                    "local answer invalid; cloud fallback used"
                    if local is not None
                    else "local provider unavailable; cloud fallback used"
                ),
                started=started,
                privacy_protected=False,
                cost_estimate=cost,
            )

        # Cloud failed or was invalid: preserve local answer/error.
        return self._finish(
            request=request,
            decision=decision,
            local=local,
            local_validation=local_validation,
            local_error=local_error,
            cloud=cloud,
            cloud_error=cloud_error or "cloud fallback failed",
            final_provider="local" if local is not None else "none",
            final_answer=local.text if local is not None else "",
            cloud_attempted=True,
            mode=mode,
            reason=(
                "local invalid; cloud fallback failed; local retained"
                if local is not None
                else "local unavailable; cloud fallback failed"
            ),
            started=started,
            privacy_protected=False,
        )

    def _finish(
        self,
        *,
        request: Request,
        decision: Decision,
        local: ProviderResponse | None,
        local_validation: ValidationResult | None,
        local_error: str | None,
        cloud: ProviderResponse | None,
        cloud_error: str | None,
        final_provider: str,
        final_answer: str,
        cloud_attempted: bool,
        mode: str,
        reason: str,
        started: float,
        privacy_protected: bool,
        cost_estimate: float = 0.0,
    ) -> RouteResult:
        if decision.private:
            assert not cloud_attempted, "private query reached cloud provider"
            assert cloud is None, "private query has a cloud response"
        return RouteResult(
            request=request,
            decision=decision,
            local=local,
            local_validation=local_validation,
            local_error=local_error,
            cloud=cloud,
            cloud_error=cloud_error,
            final_provider=final_provider,
            final_answer=final_answer,
            private=decision.private,
            privacy_protected=privacy_protected,
            category=request.category,
            cloud_attempted=cloud_attempted,
            mode=mode,
            reason=reason,
            elapsed_ms=(time.monotonic() - started) * 1000.0,
            cost_estimate=cost_estimate,
            mock_cloud=bool(cloud and cloud.mock),
        )
