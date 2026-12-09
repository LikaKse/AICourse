"""HTTP transport for an already running llama-server (M2 backend).

This backend does not start a second model.  It talks to the verified
``llama-server`` over localhost and streams OpenAI-compatible SSE deltas.  The
process runner from Day 26 and the production runner are not used.
"""

from __future__ import annotations

import http.client
import json
import socket
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlsplit

from config import (
    DEFAULT_PATHS,
    MAX_STDOUT_BYTES,
    AppPaths,
)
from errors import (
    BusyError,
    ConfigError,
    OutputLimitError,
    PreflightError,
    ProcessCancelledError,
    ProcessError,
    ProcessTimeoutError,
)
from local_llm import GenerationRequest, GenerationResult, validate_request
from preflight import ArtifactCheck, check_artifact


@dataclass(frozen=True)
class ServerPreflightReport:
    """Preflight result for the HTTP backend."""

    lines: tuple[str, ...]
    errors: tuple[str, ...]
    warnings: tuple[str, ...] = field(default_factory=tuple)

    @property
    def ok(self) -> bool:
        return not self.errors

    def status_lines(self) -> list[str]:
        output = list(self.lines)
        output.extend(f"[preflight] warning: {item}" for item in self.warnings)
        output.extend(f"[preflight] error: {item}" for item in self.errors)
        return output


class ServerLLM:
    """Generation backend that uses a running llama-server."""

    def __init__(
        self,
        *,
        base_url: str = "http://127.0.0.1:8080",
        paths: AppPaths = DEFAULT_PATHS,
        connect_timeout: float = 5.0,
    ) -> None:
        parts = urlsplit(base_url)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise ConfigError(f"invalid server URL: {base_url}")
        self.base_url = base_url.rstrip("/")
        self._scheme = parts.scheme
        self._host = parts.hostname
        self._port = parts.port
        self.paths = paths
        self.connect_timeout = connect_timeout
        self._report: ServerPreflightReport | None = None
        self._model_id: str | None = None
        self._run_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._conn: http.client.HTTPConnection | None = None
        self._cancel_event = threading.Event()

    @property
    def is_busy(self) -> bool:
        return self._run_lock.locked()

    # -- HTTP helpers -----------------------------------------------------

    def _new_connection(self, timeout: float) -> http.client.HTTPConnection:
        factory = (
            http.client.HTTPSConnection
            if self._scheme == "https"
            else http.client.HTTPConnection
        )
        return factory(self._host, self._port, timeout=timeout)

    def _get_json(self, path: str, timeout: float) -> dict[str, Any]:
        conn = self._new_connection(timeout)
        try:
            conn.request("GET", path, headers={"Accept": "application/json"})
            response = conn.getresponse()
            body = response.read()
        except socket.timeout as exc:
            raise ProcessTimeoutError(f"timeout talking to {path}") from exc
        except OSError as exc:
            raise ProcessError(f"cannot reach llama-server: {exc}") from exc
        finally:
            conn.close()
        if response.status != 200:
            location = response.getheader("Location")
            redirect = f" (redirect to {location})" if location else ""
            raise ProcessError(
                f"llama-server returned HTTP {response.status} for {path}{redirect}; "
                "another service may be listening on this port"
            )
        try:
            payload = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ProcessError(f"invalid JSON from llama-server: {exc}") from exc
        if not isinstance(payload, dict):
            raise ProcessError("unexpected JSON payload from llama-server")
        return payload

    # -- Preflight --------------------------------------------------------

    def preflight(self, *, require_tokenizer: bool = False) -> ServerPreflightReport:
        lines: list[str] = []
        errors: list[str] = []
        warnings: list[str] = []

        model_check: ArtifactCheck = check_artifact(
            label="model",
            path=self.paths.model,
            expected_sha256=self.paths.model_sha256,
            expected_size=self.paths.model_size_bytes,
        )
        lines.append(model_check.status_line())
        errors.extend(model_check.errors)

        server_line = f"[preflight] llama-server: OK ({self.base_url})"
        try:
            health = self._get_json("/health", self.connect_timeout)
            if health.get("status") != "ok":
                raise ProcessError(f"unexpected health status: {health!r}")
        except (ProcessError, ProcessTimeoutError) as exc:
            server_line = f"[preflight] llama-server: FAIL ({self.base_url})"
            errors.append(str(exc))
        lines.append(server_line)

        model_id: str | None = None
        if not errors:
            try:
                listing = self._get_json("/v1/models", self.connect_timeout)
                model_id = self._first_model_id(listing)
                if model_id is None:
                    raise ProcessError("llama-server reports no loaded model")
            except (ProcessError, ProcessTimeoutError) as exc:
                errors.append(str(exc))
                model_id = None

        if model_id is not None:
            served = Path(model_id).name
            expected = self.paths.model.name
            state = "OK" if served == expected else "FAIL"
            lines.append(f"[preflight] server-model: {state} ({model_id})")
            if served != expected:
                errors.append(
                    f"server serves {served!r}, expected {expected!r}"
                )
            else:
                self._model_id = model_id

        if require_tokenizer:
            warnings.append(
                "tokenizer is not used by the server backend; "
                "token counts are reported by llama-server"
            )

        report = ServerPreflightReport(
            lines=tuple(lines),
            errors=tuple(errors),
            warnings=tuple(warnings),
        )
        self._report = report
        return report

    @staticmethod
    def _first_model_id(listing: dict[str, Any]) -> str | None:
        data = listing.get("data")
        if isinstance(data, list):
            for entry in data:
                if isinstance(entry, dict):
                    for key in ("id", "name", "model"):
                        value = entry.get(key)
                        if isinstance(value, str) and value:
                            return value
        models = listing.get("models")
        if isinstance(models, list):
            for entry in models:
                if isinstance(entry, dict):
                    for key in ("name", "model", "id"):
                        value = entry.get(key)
                        if isinstance(value, str) and value:
                            return value
        return None

    def require_preflight(self) -> None:
        if self._report is None:
            raise PreflightError("preflight has not been run")
        if not self._report.ok:
            raise PreflightError("; ".join(self._report.errors))

    # -- Cancellation -----------------------------------------------------

    def cancel(self) -> None:
        self._cancel_event.set()
        with self._state_lock:
            conn = self._conn
        if conn is not None:
            # Shut the socket down to wake a blocked readline().  The connection
            # itself is closed exactly once in generate()'s finally block; a
            # concurrent conn.close() here races with it inside http.client.
            try:
                sock = conn.sock
                if sock is not None:
                    sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    # -- Generation -------------------------------------------------------

    def generate(
        self,
        request: GenerationRequest,
        *,
        on_text: Callable[[str], None] | None = None,
        on_status: Callable[[str], None] | None = None,
        on_stderr: Callable[[str], None] | None = None,
    ) -> GenerationResult:
        validate_request(request)
        if not self._run_lock.acquire(blocking=False):
            raise BusyError("Model is busy")
        try:
            self._cancel_event.clear()
            self.require_preflight()
            if self._model_id is None:
                raise PreflightError("llama-server model is not known")
            if self._cancel_event.is_set():
                raise ProcessCancelledError("generation was cancelled")
            if on_status is not None:
                on_status("Connecting to llama-server...")

            payload = {
                "model": self._model_id,
                "messages": [{"role": "user", "content": request.prompt}],
                "max_tokens": request.max_tokens,
                "temperature": request.temperature,
                "top_p": request.top_p,
                "seed": request.seed,
                "stream": True,
            }
            body = json.dumps(payload).encode("utf-8")
            conn = self._new_connection(request.timeout)
            with self._state_lock:
                self._conn = conn
            started = time.monotonic()
            try:
                try:
                    conn.request(
                        "POST",
                        "/v1/chat/completions",
                        body=body,
                        headers={
                            "Content-Type": "application/json",
                            "Accept": "text/event-stream",
                        },
                    )
                    response = conn.getresponse()
                except socket.timeout as exc:
                    raise ProcessTimeoutError(
                        f"llama-server did not answer within {request.timeout:.1f}s"
                    ) from exc
                except OSError as exc:
                    if self._cancel_event.is_set():
                        raise ProcessCancelledError("generation was cancelled") from exc
                    raise ProcessError(f"cannot reach llama-server: {exc}") from exc

                if response.status != 200:
                    detail = response.read(4096).decode("utf-8", "replace").strip()
                    location = response.getheader("Location")
                    redirect = f" (redirect to {location})" if location else ""
                    raise ProcessError(
                        f"llama-server returned HTTP {response.status}{redirect}: "
                        f"{detail}; another service may own the port"
                    )

                chunks = self._read_stream(
                    response,
                    request,
                    started,
                    on_text=on_text,
                    on_status=on_status,
                )
            finally:
                with self._state_lock:
                    self._conn = None
                try:
                    conn.close()
                except OSError:
                    pass

            wall_s = time.monotonic() - started
            answer = "".join(chunks).strip()
            return GenerationResult(
                answer=answer,
                returncode=0,
                wall_s=wall_s,
                stdout="".join(chunks),
                stderr="",
                parser_name="ServerSSE",
            )
        finally:
            self._run_lock.release()

    def _read_stream(
        self,
        response: http.client.HTTPResponse,
        request: GenerationRequest,
        started: float,
        *,
        on_text: Callable[[str], None] | None,
        on_status: Callable[[str], None] | None,
    ) -> list[str]:
        chunks: list[str] = []
        total_bytes = 0
        streaming = False
        deadline = started + request.timeout
        while True:
            if self._cancel_event.is_set():
                raise ProcessCancelledError("generation was cancelled")
            if time.monotonic() >= deadline:
                raise ProcessTimeoutError(
                    f"generation exceeded timeout of {request.timeout:.1f}s"
                )
            try:
                raw = response.readline()
            except socket.timeout as exc:
                if self._cancel_event.is_set():
                    raise ProcessCancelledError("generation was cancelled") from exc
                raise ProcessTimeoutError(
                    f"generation exceeded timeout of {request.timeout:.1f}s"
                ) from exc
            except OSError as exc:
                if self._cancel_event.is_set():
                    raise ProcessCancelledError("generation was cancelled") from exc
                raise ProcessError(f"stream read failed: {exc}") from exc
            if not raw:
                if self._cancel_event.is_set():
                    raise ProcessCancelledError("generation was cancelled")
                raise ProcessError(
                    "stream ended before [DONE]; connection closed mid-stream"
                )
            line = raw.decode("utf-8", "replace").strip()
            if not line or line.startswith(":"):
                continue
            if not line.startswith("data:"):
                continue
            data = line[len("data:") :].strip()
            if data == "[DONE]":
                break
            try:
                event = json.loads(data)
            except json.JSONDecodeError:
                continue
            if not isinstance(event, dict):
                continue
            if event.get("error"):
                raise ProcessError(f"llama-server error: {event['error']}")
            choices = event.get("choices")
            if not isinstance(choices, list) or not choices:
                continue
            delta = choices[0].get("delta")
            if not isinstance(delta, dict):
                continue
            text = delta.get("content")
            if not isinstance(text, str) or not text:
                continue
            total_bytes += len(text.encode("utf-8"))
            if total_bytes > MAX_STDOUT_BYTES:
                raise OutputLimitError(
                    f"answer exceeded {MAX_STDOUT_BYTES} bytes"
                )
            if not streaming:
                streaming = True
                if on_status is not None:
                    on_status("Streaming output...")
            chunks.append(text)
            if on_text is not None:
                on_text(text)
        return chunks
