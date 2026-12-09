"""Offline tests for the M2 HTTP backend against a local fake server."""

from __future__ import annotations

import http.server
import json
import socket
import threading
import unittest
from pathlib import Path
from unittest import mock

from config import AppPaths
from errors import (
    BusyError,
    ConfigError,
    PreflightError,
    ProcessCancelledError,
    ProcessError,
    ProcessTimeoutError,
)
from local_llm import GenerationRequest
from preflight import ArtifactCheck
from server_llm import ServerLLM

MODEL_NAME = "qwen2.5-0.5b-instruct-q4_k_m.gguf"


class FakeHandler(http.server.BaseHTTPRequestHandler):
    """Configurable fake llama-server.

    ``post_mode`` selects the behaviour of ``/v1/chat/completions``:
    ``ok`` (default), ``http_500``, ``disconnect`` (EOF before [DONE]),
    or ``slow_stream`` (one delta, then wait for ``stream_gate``).
    """

    model_name = MODEL_NAME
    post_mode = "ok"
    stream_started = threading.Event()
    stream_gate = threading.Event()

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return

    def _json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _sse_headers(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()

    def _delta(self, text: str) -> None:
        event = {"choices": [{"delta": {"content": text}}]}
        self.wfile.write(f"data: {json.dumps(event)}\n\n".encode("utf-8"))
        self.wfile.flush()

    def do_GET(self) -> None:  # noqa: N802 - http.server API
        if self.path == "/health":
            self._json(200, {"status": "ok"})
        elif self.path == "/v1/models":
            self._json(200, {"data": [{"id": self.model_name}]})
        else:
            self._json(404, {"error": "not found"})

    def do_POST(self) -> None:  # noqa: N802 - http.server API
        length = int(self.headers.get("Content-Length", "0"))
        self.rfile.read(length)
        mode = type(self).post_mode

        if mode == "http_500":
            self._json(500, {"error": "boom"})
            return

        if mode == "disconnect":
            self._sse_headers()
            self._delta("Par")
            self.close_connection = True
            return

        if mode == "slow_stream":
            self._sse_headers()
            self._delta("Par")
            type(self).stream_started.set()
            type(self).stream_gate.wait(5.0)
            return

        self._sse_headers()
        for piece in ("Hel", "lo"):
            self._delta(piece)
        self.wfile.write(b"data: [DONE]\n\n")
        self.wfile.flush()


class ServerLLMTest(unittest.TestCase):
    def setUp(self) -> None:
        FakeHandler.post_mode = "ok"
        FakeHandler.stream_started = threading.Event()
        FakeHandler.stream_gate = threading.Event()
        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeHandler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        host, port = self.httpd.server_address
        self.base_url = f"http://{host}:{port}"
        self.paths = AppPaths(model=Path("/tmp") / MODEL_NAME)
        self.check_patch = mock.patch(
            "server_llm.check_artifact",
            return_value=ArtifactCheck(
                label="model",
                path=self.paths.model,
                exists=True,
                regular=True,
                not_symlink=True,
            ),
        )
        self.check_patch.start()

    def tearDown(self) -> None:
        FakeHandler.stream_gate.set()
        FakeHandler.post_mode = "ok"
        self.check_patch.stop()
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2.0)

    def make_llm(self) -> ServerLLM:
        return ServerLLM(base_url=self.base_url, paths=self.paths)

    def test_invalid_url_rejected(self) -> None:
        with self.assertRaises(ConfigError):
            ServerLLM(base_url="localhost:8080")
        with self.assertRaises(ConfigError):
            ServerLLM(base_url="file:///tmp/socket")

    def test_preflight_ok(self) -> None:
        report = self.make_llm().preflight()
        self.assertTrue(report.ok)
        text = "\n".join(report.status_lines())
        self.assertIn("llama-server: OK", text)
        self.assertIn(f"server-model: OK ({MODEL_NAME})", text)

    def test_generate_requires_preflight(self) -> None:
        with self.assertRaises(PreflightError):
            self.make_llm().generate(GenerationRequest(prompt="hello"))

    def test_generate_streams_sse_deltas(self) -> None:
        llm = self.make_llm()
        self.assertTrue(llm.preflight().ok)
        chunks: list[str] = []
        statuses: list[str] = []
        result = llm.generate(
            GenerationRequest(prompt="hello", max_tokens=8),
            on_text=chunks.append,
            on_status=statuses.append,
        )
        self.assertEqual(result.answer, "Hello")
        self.assertEqual(chunks, ["Hel", "lo"])
        self.assertEqual(result.parser_name, "ServerSSE")
        self.assertIn("Connecting to llama-server...", statuses)
        self.assertIn("Streaming output...", statuses)

    def test_server_model_mismatch_fails_preflight(self) -> None:
        FakeHandler.model_name = "some-other-model.gguf"
        self.addCleanup(setattr, FakeHandler, "model_name", MODEL_NAME)
        report = self.make_llm().preflight()
        self.assertFalse(report.ok)
        self.assertTrue(
            any("expected" in error for error in report.errors),
            report.errors,
        )

    def test_second_generation_is_busy(self) -> None:
        llm = self.make_llm()
        self.assertTrue(llm.preflight().ok)
        llm._run_lock.acquire()
        try:
            with self.assertRaises(BusyError):
                llm.generate(GenerationRequest(prompt="second"))
        finally:
            llm._run_lock.release()

    def test_unreachable_server_fails_preflight(self) -> None:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        # The socket is closed now, so the port refuses connections.
        llm = ServerLLM(
            base_url=f"http://127.0.0.1:{port}",
            paths=self.paths,
            connect_timeout=0.3,
        )
        report = llm.preflight()
        self.assertFalse(report.ok)
        self.assertTrue(
            any("cannot reach llama-server" in error for error in report.errors),
            report.errors,
        )

    def test_http_error_is_controlled(self) -> None:
        FakeHandler.post_mode = "http_500"
        llm = self.make_llm()
        self.assertTrue(llm.preflight().ok)
        with self.assertRaises(ProcessError) as caught:
            llm.generate(GenerationRequest(prompt="hello", max_tokens=8))
        self.assertIn("HTTP 500", str(caught.exception))

    def test_disconnect_before_done_is_an_error(self) -> None:
        FakeHandler.post_mode = "disconnect"
        llm = self.make_llm()
        self.assertTrue(llm.preflight().ok)
        with self.assertRaises(ProcessError) as caught:
            llm.generate(GenerationRequest(prompt="hello", max_tokens=8))
        self.assertIn("before [DONE]", str(caught.exception))

    def test_stream_timeout_is_controlled(self) -> None:
        FakeHandler.post_mode = "slow_stream"
        llm = self.make_llm()
        self.assertTrue(llm.preflight().ok)
        try:
            with self.assertRaises(ProcessTimeoutError):
                llm.generate(
                    GenerationRequest(prompt="hello", max_tokens=8, timeout=1)
                )
        finally:
            FakeHandler.stream_gate.set()

    def test_cancel_stops_active_generation(self) -> None:
        FakeHandler.post_mode = "slow_stream"
        llm = self.make_llm()
        self.assertTrue(llm.preflight().ok)
        errors: list[BaseException] = []
        chunks: list[str] = []
        chunk_seen = threading.Event()

        def on_text(text: str) -> None:
            chunks.append(text)
            chunk_seen.set()

        def target() -> None:
            try:
                llm.generate(
                    GenerationRequest(prompt="cancel me", max_tokens=8, timeout=5),
                    on_text=on_text,
                )
            except BaseException as exc:  # noqa: BLE001 - asserted below
                errors.append(exc)

        thread = threading.Thread(target=target)
        thread.start()
        try:
            self.assertTrue(FakeHandler.stream_started.wait(2.0))
            self.assertTrue(chunk_seen.wait(2.0))
            llm.cancel()
            thread.join(timeout=5.0)
            self.assertFalse(thread.is_alive())
            self.assertEqual(len(errors), 1)
            self.assertIsInstance(errors[0], ProcessCancelledError)
            self.assertEqual(chunks, ["Par"])
        finally:
            FakeHandler.stream_gate.set()
            thread.join(timeout=5.0)


if __name__ == "__main__":
    unittest.main()
