"""Локальный провайдер: llama-server с уже имеющейся GGUF-моделью."""

from __future__ import annotations

import json
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

import config
from policy import Request
from provider_base import ProviderError, ProviderResponse


class LocalProviderError(ProviderError):
    pass


class LlamaServerProvider:
    """Запускает llama-server один раз и обслуживает запросы через HTTP.

    Модель и runtime берутся из существующих артефактов репозитория; ничего
    не скачивается. Сервер слушает только localhost.
    """

    def __init__(
        self,
        *,
        model_path: Path | None = None,
        server_bin: Path | None = None,
        host: str = config.LOCAL_HOST,
        port: int = config.LOCAL_PORT,
        ctx: int = config.LOCAL_CTX,
        threads: int = config.LOCAL_THREADS,
        max_tokens: int = config.LOCAL_MAX_TOKENS,
        temperature: float = config.LOCAL_TEMPERATURE,
        timeout_s: float = config.LOCAL_TIMEOUT_S,
    ) -> None:
        self.model_path = Path(model_path or config.LOCAL_MODEL_PATH)
        self.server_bin = Path(server_bin or config.LOCAL_SERVER_BIN)
        self.host = host
        self.port = int(port)
        self.ctx = int(ctx)
        self.threads = int(threads)
        self.max_tokens = int(max_tokens)
        self.temperature = float(temperature)
        self.timeout_s = float(timeout_s)
        self.process: subprocess.Popen | None = None
        self._log_handle = None

    @property
    def base_url(self) -> str:
        return f"http://{self.host}:{self.port}"

    def health(self, timeout: float = 1.0) -> bool:
        try:
            with urllib.request.urlopen(
                f"{self.base_url}/health", timeout=timeout
            ) as response:
                payload = json.loads(response.read().decode("utf-8"))
            return payload.get("status") == "ok"
        except (OSError, ValueError, urllib.error.URLError):
            return False

    def start(self, wait_s: float = 30.0) -> None:
        if self.health():
            return
        if not self.model_path.is_file():
            raise LocalProviderError(f"local model not found: {self.model_path}")
        if not self.server_bin.is_file():
            raise LocalProviderError(f"llama-server not found: {self.server_bin}")

        log_path = config.PROJECT_ROOT / "runtime" / "local_server.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        self._log_handle = log_path.open("ab")
        command = [
            str(self.server_bin),
            "-m",
            str(self.model_path),
            "--host",
            self.host,
            "--port",
            str(self.port),
            "-c",
            str(self.ctx),
            "-t",
            str(self.threads),
            "-b",
            "64",
            "-ngl",
            "0",
            "--no-webui",
            "--log-verbosity",
            "1",
        ]
        self.process = subprocess.Popen(
            command,
            stdout=self._log_handle,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            cwd=str(config.PROJECT_ROOT),
        )
        deadline = time.monotonic() + wait_s
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                raise LocalProviderError(
                    f"llama-server exited with code {self.process.returncode}"
                )
            if self.health():
                return
            time.sleep(0.2)
        self.close()
        raise LocalProviderError("llama-server did not become healthy in time")

    def close(self) -> None:
        if self.process is not None:
            if self.process.poll() is None:
                self.process.terminate()
                try:
                    self.process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    self.process.kill()
                    self.process.wait(timeout=5)
            self.process = None
        if self._log_handle is not None:
            self._log_handle.close()
            self._log_handle = None

    def complete(
        self, request: Request, *, max_tokens: int | None = None
    ) -> ProviderResponse:
        self.start()
        system = (
            "Ты локальный ассистент. Отвечай кратко, по существу и только "
            "по запросу пользователя."
        )
        if request.required_format:
            system += f" Требуемый формат ответа: {request.required_format}."
        payload = {
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": request.text},
            ],
            "max_tokens": int(max_tokens or self.max_tokens),
            "temperature": self.temperature,
            "stream": False,
        }
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        started = time.monotonic()
        req = urllib.request.Request(
            f"{self.base_url}/v1/chat/completions",
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_s) as response:
                data = json.loads(response.read().decode("utf-8"))
        except (OSError, ValueError, urllib.error.URLError) as exc:
            raise LocalProviderError(f"local request failed: {exc}") from exc
        elapsed_ms = round((time.monotonic() - started) * 1000.0, 1)
        try:
            text = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise LocalProviderError("local response has no message content") from exc
        usage = data.get("usage") or {}
        timings = data.get("timings") or {}
        return ProviderResponse(
            text=str(text),
            provider="local",
            model=self.model_path.name,
            tokens_in=usage.get("prompt_tokens"),
            tokens_out=usage.get("completion_tokens"),
            elapsed_ms=elapsed_ms,
            meta={"timings": timings},
        )


class MockLocalProvider:
    """Mock для unit-тестов и routing demo; не выдаётся за реальный прогон."""

    def __init__(
        self,
        answers: dict[str, str] | None = None,
        *,
        default: str = "Mock local answer with enough detail.",
        fail: bool = False,
        max_tokens: int = 160,
    ) -> None:
        self.answers = answers or {}
        self.default = default
        self.fail = fail
        self.max_tokens = max_tokens
        self.calls: list[str] = []

    def start(self) -> None:
        return

    def close(self) -> None:
        return

    def complete(self, request: Request, *, max_tokens: int | None = None) -> ProviderResponse:
        self.calls.append(request.id)
        if self.fail:
            raise LocalProviderError("mock local provider unavailable")
        text = self.answers.get(request.id, self.default)
        return ProviderResponse(
            text=text,
            provider="local",
            model="mock-local",
            tokens_in=max(1, len(request.text) // 4),
            tokens_out=max(1, len(text) // 4),
            elapsed_ms=1.0,
            mock=True,
        )
