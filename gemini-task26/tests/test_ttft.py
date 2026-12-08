import hashlib
import io
import json
import socket
import sys
import threading
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from measure_ttft import (  # noqa: E402
    DeadlineWatcher,
    _first_content,
    _mark_failure,
    iter_limited_lines,
    main,
    make_ttft_result,
    parse_sse_stream,
    prompt_hash_matches,
)


class FakeResponse:
    def __init__(self, lines):
        self.lines = list(lines)

    def readline(self, limit):
        if not self.lines:
            return b""
        return self.lines.pop(0)


def base_result():
    return make_ttft_result(
        run_id="r",
        model_id="m",
        model_revision="rev",
        runtime_name="llama.cpp",
        runtime_version="b13044",
        runtime_build="x64",
        runtime_commit="c",
        context_size=2048,
        prompt_sha256="a" * 64,
    )


class TtftTest(unittest.TestCase):
    def test_first_content_filters_empty_and_service_fields(self):
        self.assertIsNone(_first_content({"content": ""}))
        self.assertIsNone(_first_content({"stop": True}))
        self.assertIsNone(_first_content({"choices": [{"finish_reason": "stop"}]}))
        self.assertEqual(_first_content({"content": "Hi"}), "Hi")
        self.assertEqual(
            _first_content({"choices": [{"delta": {"content": "Hi"}}]}),
            "Hi",
        )

    def test_empty_stream_is_failure(self):
        result = parse_sse_stream(
            [], result=base_result(), started=0.0, clock=lambda: 1.0
        )
        self.assertFalse(result["first_token_seen"])
        self.assertEqual(result["status"], "aborted")
        self.assertEqual(result["experiment_status"], "failed_aborted")
        self.assertEqual(result["stop_reason"], "ttft_missing")
        self.assertIsNone(result["server_ttft_ms"])

    def test_empty_content_service_event_done_and_malformed(self):
        lines = [
            b"\n",
            b": keepalive\n",
            b"data: {\"content\": \"\"}\n",
            b"data: {\"stop\": true}\n",
            b"data: not-json\n",
            b"data: [DONE]\n",
        ]
        result = parse_sse_stream(
            lines, result=base_result(), started=0.0, clock=lambda: 1.0
        )
        self.assertFalse(result["first_token_seen"])
        self.assertEqual(result["stop_reason"], "ttft_missing")
        self.assertEqual(result["chunks"], 0)

    def test_first_real_token_sets_ttft_once(self):
        clock_values = iter([0.123, 0.5])
        lines = [
            b"data: {\"content\": \"\"}\n",
            b"data: {\"content\": \"Hello\"}\n",
            b"data: {\"content\": \" world\"}\n",
            b"data: [DONE]\n",
        ]
        result = parse_sse_stream(
            lines,
            result=base_result(),
            started=0.0,
            clock=lambda: next(clock_values),
        )
        self.assertTrue(result["first_token_seen"])
        self.assertEqual(result["server_ttft_ms"], 123.0)
        self.assertEqual(result["chunks"], 2)
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["experiment_status"], "success")
        self.assertIsNone(result["stop_reason"])

    def test_timeout_is_distinct_reason(self):
        def lines():
            yield b"data: {\"content\": \"\"}\n"
            raise TimeoutError("socket")

        result = parse_sse_stream(
            lines(), result=base_result(), started=0.0, clock=lambda: 1.0
        )
        self.assertFalse(result["first_token_seen"])
        self.assertEqual(result["stop_reason"], "ttft_timeout")
        self.assertEqual(result["status"], "aborted")

    def test_error_after_first_token_is_not_success(self):
        def lines():
            yield b"data: {\"content\": \"Hi\"}\n"
            raise OSError("broken pipe")

        result = parse_sse_stream(
            lines(), result=base_result(), started=0.0, clock=lambda: 1.0
        )
        self.assertTrue(result["first_token_seen"])
        self.assertEqual(result["status"], "aborted")
        self.assertEqual(result["experiment_status"], "failed_aborted")
        self.assertEqual(result["stop_reason"], "ttft_error_after_first_token")
        self.assertIn("broken pipe", result["error"])

    def test_infinite_keepalive_hits_deadline(self):
        def lines():
            while True:
                yield b": keepalive\n"

        ticks = iter([0.0, 1.0, 2.0, 3.0, 4.0])
        result = parse_sse_stream(
            lines(),
            result=base_result(),
            started=0.0,
            deadline=2.5,
            clock=lambda: next(ticks, 10.0),
        )
        self.assertFalse(result["first_token_seen"])
        self.assertEqual(result["status"], "aborted")
        self.assertEqual(result["stop_reason"], "ttft_deadline_exceeded")

    def test_deadline_after_first_token_is_not_success(self):
        def lines():
            yield b"data: {\"content\": \"Hi\"}\n"
            while True:
                yield b": keepalive\n"

        ticks = iter([0.1, 0.2, 0.3, 0.4])
        result = parse_sse_stream(
            lines(),
            result=base_result(),
            started=0.0,
            deadline=0.25,
            clock=lambda: next(ticks, 10.0),
        )
        self.assertTrue(result["first_token_seen"])
        self.assertEqual(result["status"], "aborted")
        self.assertEqual(result["stop_reason"], "ttft_deadline_after_first_token")

    def test_prompt_hash_matching(self):
        prompt = "hello"
        correct = hashlib.sha256(prompt.encode("utf-8")).hexdigest()
        self.assertTrue(prompt_hash_matches(prompt, correct))
        self.assertFalse(prompt_hash_matches(prompt, "0" * 64))
        self.assertFalse(prompt_hash_matches(prompt, correct.upper() + "x"))

    def test_connection_failure_before_request_is_not_run(self):
        result = base_result()
        _mark_failure(
            result,
            reason="ttft_connection_failed",
            error="connection refused",
            aborted=False,
        )
        self.assertEqual(result["status"], "NOT RUN")
        self.assertEqual(result["experiment_status"], "not_run")
        self.assertEqual(result["stop_reason"], "ttft_connection_failed")
        self.assertFalse(result["first_token_seen"])

    def test_main_rejects_prompt_hash_mismatch_before_request(self):
        argv = [
            "measure_ttft.py",
            "--allow-local",
            "--host",
            "127.0.0.1",
            "--prompt",
            "hello",
            "--run-id",
            "r",
            "--model-id",
            "m",
            "--model-revision",
            "rev",
            "--runtime-version",
            "v",
            "--runtime-build",
            "b",
            "--runtime-commit",
            "c",
            "--context-size",
            "512",
            "--prompt-sha256",
            "0" * 64,
        ]
        with mock.patch.object(sys, "argv", argv), redirect_stdout(
            io.StringIO()
        ), redirect_stderr(io.StringIO()):
            code = main()
        self.assertEqual(code, 8)

    def test_sse_line_and_total_limits(self):
        oversized = b"data: " + b"x" * 100 + b"\n"
        result = parse_sse_stream(
            [oversized],
            result=base_result(),
            started=0.0,
            max_line_bytes=32,
            max_total_bytes=1024,
            clock=lambda: 1.0,
        )
        self.assertEqual(result["stop_reason"], "ttft_stream_limit_exceeded")
        self.assertEqual(result["status"], "aborted")

        result = parse_sse_stream(
            [
                b"data: {\"content\": \"Hi\"}\n",
                oversized,
            ],
            result=base_result(),
            started=0.0,
            max_line_bytes=32,
            max_total_bytes=1024,
            clock=lambda: 1.0,
        )
        self.assertTrue(result["first_token_seen"])
        self.assertEqual(
            result["stop_reason"], "ttft_stream_limit_after_first_token"
        )

        with self.assertRaises(Exception):
            list(
                iter_limited_lines(
                    FakeResponse([b"a" * 10, b"b" * 10]),
                    max_line_bytes=100,
                    max_total_bytes=15,
                )
            )

        with self.assertRaises(Exception):
            list(
                iter_limited_lines(
                    FakeResponse([b"x" * 50]),
                    max_line_bytes=10,
                    max_total_bytes=100,
                )
            )

        no_newline = parse_sse_stream(
            [b"data: {\"content\": \"Hi\"}"],
            result=base_result(),
            started=0.0,
            clock=lambda: 1.0,
        )
        self.assertTrue(no_newline["first_token_seen"])
        self.assertEqual(no_newline["status"], "completed")

    def test_deadline_watcher_closes_blocked_stream(self):
        closed = threading.Event()
        watcher = DeadlineWatcher(0.05, closed.set)
        watcher.start()
        try:
            self.assertTrue(closed.wait(1.0))
            self.assertTrue(watcher.hit)
        finally:
            watcher.cancel()

        class BlockingLines:
            def __iter__(self):
                return self

            def __next__(self):
                closed.wait(2.0)
                raise OSError("connection closed by deadline")

        result = parse_sse_stream(
            BlockingLines(),
            result=base_result(),
            started=time.monotonic(),
            deadline_hit=lambda: watcher.hit,
            clock=time.monotonic,
        )
        self.assertEqual(result["stop_reason"], "ttft_deadline_exceeded")
        self.assertEqual(result["status"], "aborted")

    def test_server_holding_partial_line_hits_overall_deadline(self):
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        port = listener.getsockname()[1]
        release = threading.Event()

        def serve():
            try:
                connection, _ = listener.accept()
                try:
                    connection.recv(65536)
                    connection.sendall(
                        b"HTTP/1.1 200 OK\r\n"
                        b"Content-Type: text/event-stream\r\n\r\n"
                    )
                    connection.sendall(b'data: {"content": "partial')
                    release.wait(4.0)
                finally:
                    connection.close()
            finally:
                listener.close()

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        prompt = "hello"
        argv = [
            "measure_ttft.py",
            "--allow-local",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--prompt",
            prompt,
            "--run-id",
            "r",
            "--model-id",
            "m",
            "--model-revision",
            "rev",
            "--runtime-version",
            "v",
            "--runtime-build",
            "b",
            "--runtime-commit",
            "c",
            "--context-size",
            "512",
            "--prompt-sha256",
            hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
            "--deadline-seconds",
            "1.0",
        ]
        out = io.StringIO()
        started = time.monotonic()
        try:
            with mock.patch.object(sys, "argv", argv), redirect_stdout(
                out
            ), redirect_stderr(io.StringIO()):
                code = main()
        finally:
            release.set()
            thread.join(1.0)
        elapsed = time.monotonic() - started
        self.assertEqual(code, 1)
        self.assertLess(elapsed, 3.0)
        result = json.loads(out.getvalue())
        self.assertEqual(result["stop_reason"], "ttft_deadline_exceeded")
        self.assertEqual(result["status"], "aborted")
        self.assertFalse(result["first_token_seen"])

    def _run_local_server(self, serve, *, deadline="1.0"):
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        port = listener.getsockname()[1]
        stop = threading.Event()

        def target():
            try:
                connection, _ = listener.accept()
                try:
                    serve(connection, stop)
                finally:
                    connection.close()
            finally:
                listener.close()

        thread = threading.Thread(target=target, daemon=True)
        thread.start()
        prompt = "hello"
        argv = [
            "measure_ttft.py", "--allow-local", "--host", "127.0.0.1",
            "--port", str(port), "--prompt", prompt, "--run-id", "r",
            "--model-id", "m", "--model-revision", "rev",
            "--runtime-version", "v", "--runtime-build", "b",
            "--runtime-commit", "c", "--context-size", "512",
            "--prompt-sha256", hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
            "--deadline-seconds", deadline,
        ]
        out = io.StringIO()
        started = time.monotonic()
        try:
            with mock.patch.object(sys, "argv", argv), redirect_stdout(
                out
            ), redirect_stderr(io.StringIO()):
                code = main()
        finally:
            stop.set()
            thread.join(1.0)
        return code, time.monotonic() - started, json.loads(out.getvalue())

    def test_server_slow_trickle_hits_overall_deadline(self):
        def serve(connection, stop):
            connection.recv(65536)
            connection.sendall(
                b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n\r\n"
            )
            for char in b'data: {"content": "x"}':
                if stop.is_set():
                    break
                connection.sendall(bytes([char]))
                time.sleep(0.4)
            stop.wait(0.5)

        code, elapsed, result = self._run_local_server(serve)
        self.assertEqual(code, 1)
        self.assertLess(elapsed, 2.5)
        self.assertEqual(result["stop_reason"], "ttft_deadline_exceeded")
        self.assertGreater(result["total_time_s"], 0.9)

    def test_server_without_body_hits_overall_deadline(self):
        def serve(connection, stop):
            connection.recv(65536)
            connection.sendall(
                b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n\r\n"
            )
            stop.wait(3.0)

        code, elapsed, result = self._run_local_server(serve)
        self.assertEqual(code, 1)
        self.assertLess(elapsed, 2.5)
        self.assertEqual(result["stop_reason"], "ttft_deadline_exceeded")

    def test_server_token_then_hang_is_not_success(self):
        def serve(connection, stop):
            connection.recv(65536)
            connection.sendall(
                b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n\r\n"
            )
            connection.sendall(b'data: {"content": "Hi"}\n')
            stop.wait(3.0)

        code, elapsed, result = self._run_local_server(serve)
        self.assertEqual(code, 1)
        self.assertLess(elapsed, 2.5)
        self.assertEqual(result["stop_reason"], "ttft_deadline_after_first_token")

    def test_server_closes_without_valid_response(self):
        def serve(connection, stop):
            connection.recv(65536)
            connection.sendall(b"not an http response\r\n\r\n")
            connection.close()

        code, elapsed, result = self._run_local_server(serve)
        self.assertEqual(code, 1)
        self.assertNotEqual(result["experiment_status"], "success")

    def test_metadata_present(self):
        result = base_result()
        for field in (
            "run_id",
            "model_id",
            "model_revision",
            "runtime_name",
            "runtime_version",
            "runtime_build",
            "runtime_commit",
            "context_size",
            "prompt_sha256",
            "server_ttft_ms",
            "first_token_seen",
            "status",
            "stop_reason",
        ):
            self.assertIn(field, result)


if __name__ == "__main__":
    unittest.main()
