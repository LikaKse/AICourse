"""Measure TTFT for a local llama-server request.

Only localhost is allowed.  The prompt hash is verified before sending, and the
whole request has an independent deadline so endless keepalives cannot prolong
the measurement forever.
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import http.client
import json
import queue
import threading
import time
from pathlib import Path
from typing import Any, Callable, Iterable

TTFT_SCHEMA_VERSION = "day26-ttft-v3"
DEFAULT_DEADLINE_SECONDS = 120.0
MAX_SSE_LINE_BYTES = 1024 * 1024
MAX_SSE_TOTAL_BYTES = 16 * 1024 * 1024


class SSEStreamLimit(RuntimeError):
    """SSE line or total stream size exceeded the safety limit."""


class DeadlineWatcher:
    """Closes a connection when the overall request budget expires."""

    def __init__(self, seconds: float, on_deadline: Callable[[], None]):
        self.hit = False
        self._on_deadline = on_deadline
        self._timer = threading.Timer(max(0.0, seconds), self._fire)

    def _fire(self) -> None:
        self.hit = True
        try:
            self._on_deadline()
        except Exception:
            pass

    def start(self) -> None:
        self._timer.daemon = True
        self._timer.start()

    def cancel(self) -> None:
        self._timer.cancel()


def _first_content(payload: dict[str, Any]) -> str | None:
    content = payload.get("content")
    if isinstance(content, str) and content:
        return content
    choices = payload.get("choices")
    if isinstance(choices, list) and choices:
        first = choices[0]
        if isinstance(first, dict):
            text = first.get("text")
            if isinstance(text, str) and text:
                return text
            delta = first.get("delta")
            if isinstance(delta, dict):
                text = delta.get("content")
                if isinstance(text, str) and text:
                    return text
    return None


def make_ttft_result(
    *,
    run_id: str,
    model_id: str,
    model_revision: str,
    runtime_name: str,
    runtime_version: str,
    runtime_build: str,
    runtime_commit: str,
    context_size: int,
    prompt_sha256: str,
) -> dict[str, Any]:
    return {
        "schema_version": TTFT_SCHEMA_VERSION,
        "run_id": run_id,
        "model_id": model_id,
        "model_revision": model_revision,
        "runtime_name": runtime_name,
        "runtime_version": runtime_version,
        "runtime_build": runtime_build,
        "runtime_commit": runtime_commit,
        "context_size": context_size,
        "prompt_sha256": prompt_sha256,
        "server_ttft_ms": None,
        "first_token_seen": False,
        "chunks": 0,
        "total_time_s": None,
        "status": "aborted",
        "experiment_status": "failed_aborted",
        "stop_reason": "ttft_missing",
        "error": None,
    }


def _decode_line(raw: Any) -> str:
    if isinstance(raw, bytes):
        return raw.decode("utf-8", errors="replace")
    return str(raw)


def _set_response_timeout(response: Any, seconds: float) -> None:
    """Bound the next blocking read by the remaining overall budget."""
    sock = getattr(
        getattr(getattr(response, "fp", None), "raw", None),
        "_sock",
        None,
    )
    if sock is None:
        return
    try:
        sock.settimeout(max(0.001, seconds))
    except OSError:
        return


def iter_limited_lines(
    response: Any,
    *,
    max_line_bytes: int = MAX_SSE_LINE_BYTES,
    max_total_bytes: int = MAX_SSE_TOTAL_BYTES,
    deadline: float | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> Iterable[Any]:
    total = 0
    while True:
        if deadline is not None:
            remaining = deadline - clock()
            if remaining <= 0:
                raise TimeoutError("overall deadline exceeded")
            _set_response_timeout(response, remaining)
        line = response.readline(max_line_bytes + 1)
        if not line:
            return
        size = len(line)
        total += size
        if size > max_line_bytes:
            raise SSEStreamLimit("sse_line_too_large")
        if total > max_total_bytes:
            raise SSEStreamLimit("sse_total_too_large")
        yield line


class DeadlineLineReader:
    """Read lines in a worker thread; the consumer waits only until deadline.

    A blocking ``readline`` on a slowly trickling socket can outlive every
    individual socket timeout.  The queue timeout is therefore the authoritative
    overall deadline.  The worker is daemonized and the socket is shut down on
    close so a blocked read cannot hold the process open.
    """

    def __init__(
        self,
        response: Any,
        *,
        deadline: float,
        max_line_bytes: int = MAX_SSE_LINE_BYTES,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.response = response
        self.deadline = deadline
        self.max_line_bytes = max_line_bytes
        self.clock = clock
        self._queue: queue.Queue[tuple[str, Any]] = queue.Queue()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._read, daemon=True)
        self._thread.start()

    def _read(self) -> None:
        try:
            while not self._stop.is_set():
                line = self.response.readline(self.max_line_bytes + 1)
                if not line:
                    break
                self._queue.put(("line", line))
        except BaseException as exc:  # propagated to the consumer
            self._queue.put(("error", exc))
        finally:
            self._queue.put(("eof", None))

    def __iter__(self) -> "DeadlineLineReader":
        return self

    def __next__(self) -> Any:
        remaining = self.deadline - self.clock()
        if remaining <= 0:
            raise TimeoutError("overall deadline exceeded")
        try:
            kind, payload = self._queue.get(timeout=remaining)
        except queue.Empty as exc:
            raise TimeoutError("overall deadline exceeded") from exc
        if kind == "line":
            return payload
        if kind == "error":
            raise payload
        raise StopIteration

    def close(self) -> None:
        self._stop.set()
        sock = getattr(
            getattr(getattr(self.response, "fp", None), "raw", None),
            "_sock",
            None,
        )
        if sock is not None:
            try:
                sock.shutdown(2)
            except OSError:
                pass


def _mark_failure(
    result: dict[str, Any],
    *,
    reason: str,
    error: str,
    aborted: bool,
) -> None:
    result["error"] = error
    result["stop_reason"] = reason
    if aborted:
        result["status"] = "aborted"
        result["experiment_status"] = "failed_aborted"
    else:
        result["status"] = "NOT RUN"
        result["experiment_status"] = "not_run"


def parse_sse_stream(
    lines: Iterable[Any],
    *,
    result: dict[str, Any],
    started: float,
    deadline: float | None = None,
    max_line_bytes: int = MAX_SSE_LINE_BYTES,
    max_total_bytes: int = MAX_SSE_TOTAL_BYTES,
    deadline_hit: Callable[[], bool] | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> dict[str, Any]:
    """Parse SSE; only the first non-empty content/token sets TTFT."""
    stream_error: str | None = None
    total_bytes = 0
    try:
        for raw_line in lines:
            if deadline is not None and clock() > deadline:
                stream_error = "deadline"
                break
            raw_size = len(raw_line) if isinstance(raw_line, bytes) else len(
                str(raw_line).encode("utf-8")
            )
            total_bytes += raw_size
            if raw_size > max_line_bytes:
                raise SSEStreamLimit("sse_line_too_large")
            if total_bytes > max_total_bytes:
                raise SSEStreamLimit("sse_total_too_large")
            text = _decode_line(raw_line).strip()
            if not text or text.startswith(":"):
                continue
            if not text.startswith("data:"):
                continue
            data = text[5:].strip()
            if data == "[DONE]":
                break
            try:
                payload = json.loads(data)
            except json.JSONDecodeError:
                continue
            if not isinstance(payload, dict):
                continue
            content = _first_content(payload)
            if content is None:
                continue
            if not result["first_token_seen"]:
                result["server_ttft_ms"] = round((clock() - started) * 1000, 3)
                result["first_token_seen"] = True
            result["chunks"] += 1
    except TimeoutError as exc:
        if (
            (deadline is not None and clock() >= deadline)
            or (deadline_hit is not None and deadline_hit())
        ):
            stream_error = "deadline"
            result["error"] = "overall deadline exceeded"
        else:
            stream_error = "timeout"
            result["error"] = f"timeout: {exc}"
    except SSEStreamLimit as exc:
        stream_error = "limit"
        result["error"] = f"sse_stream_limit: {exc}"
    except (OSError, http.client.HTTPException) as exc:
        if deadline_hit is not None and deadline_hit():
            stream_error = "deadline"
            result["error"] = "overall deadline exceeded"
        else:
            stream_error = "error"
            result["error"] = f"{type(exc).__name__}: {exc}"
    result["total_time_s"] = round(clock() - started, 6)
    if (
        stream_error is None
        and deadline_hit is not None
        and deadline_hit()
    ):
        stream_error = "deadline"
        result["error"] = "overall deadline exceeded"

    if result["first_token_seen"]:
        if stream_error == "timeout":
            _mark_failure(
                result,
                reason="ttft_timeout_after_first_token",
                error=result["error"] or "timeout",
                aborted=True,
            )
        elif stream_error == "deadline":
            _mark_failure(
                result,
                reason="ttft_deadline_after_first_token",
                error="overall deadline exceeded",
                aborted=True,
            )
        elif stream_error == "error":
            _mark_failure(
                result,
                reason="ttft_error_after_first_token",
                error=result["error"] or "stream error",
                aborted=True,
            )
        elif stream_error == "limit":
            _mark_failure(
                result,
                reason="ttft_stream_limit_after_first_token",
                error=result["error"] or "stream limit",
                aborted=True,
            )
        else:
            result["status"] = "completed"
            result["experiment_status"] = "success"
            result["stop_reason"] = None
    else:
        if stream_error == "timeout":
            _mark_failure(
                result,
                reason="ttft_timeout",
                error=result["error"] or "timeout",
                aborted=True,
            )
        elif stream_error == "deadline":
            _mark_failure(
                result,
                reason="ttft_deadline_exceeded",
                error="overall deadline exceeded",
                aborted=True,
            )
        elif stream_error == "error":
            _mark_failure(
                result,
                reason="ttft_error",
                error=result["error"] or "stream error",
                aborted=True,
            )
        elif stream_error == "limit":
            _mark_failure(
                result,
                reason="ttft_stream_limit_exceeded",
                error=result["error"] or "stream limit",
                aborted=True,
            )
        else:
            _mark_failure(
                result,
                reason="ttft_missing",
                error="no non-empty content token",
                aborted=True,
            )
    return result


def prompt_hash_matches(prompt: str, provided_sha256: str) -> bool:
    actual = hashlib.sha256(prompt.encode("utf-8")).hexdigest()
    return len(provided_sha256) == 64 and hmac.compare_digest(
        actual, provided_sha256.lower()
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Measure local llama-server TTFT")
    parser.add_argument("--allow-local", action="store_true")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--prompt", required=True)
    parser.add_argument("--n-predict", type=int, default=64)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--model-id", required=True)
    parser.add_argument("--model-revision", required=True)
    parser.add_argument("--runtime-name", default="llama.cpp")
    parser.add_argument("--runtime-version", required=True)
    parser.add_argument("--runtime-build", required=True)
    parser.add_argument("--runtime-commit", required=True)
    parser.add_argument("--context-size", type=int, required=True)
    parser.add_argument("--prompt-sha256", required=True)
    parser.add_argument("--deadline-seconds", type=float, default=DEFAULT_DEADLINE_SECONDS)
    parser.add_argument("--out")
    args = parser.parse_args()
    if not args.allow_local:
        print("REFUSED: --allow-local is required", flush=True)
        return 3
    if args.host not in {"127.0.0.1", "localhost"}:
        print("REFUSED: only localhost is allowed", flush=True)
        return 4
    if args.out and Path(args.out).exists():
        print(f"ERROR: output exists: {args.out}", flush=True)
        return 5
    if args.context_size <= 0 or args.n_predict <= 0:
        print("ERROR: context_size/n_predict must be positive", flush=True)
        return 6
    if not math_isfinite_positive(args.deadline_seconds):
        print("ERROR: deadline-seconds must be positive", flush=True)
        return 7
    if len(args.prompt_sha256) != 64 or any(
        char not in "0123456789abcdef" for char in args.prompt_sha256.lower()
    ):
        print("ERROR: prompt-sha256 must be a hex sha256", flush=True)
        return 7
    if not prompt_hash_matches(args.prompt, args.prompt_sha256):
        print("REFUSED: prompt-sha256 does not match prompt", flush=True)
        return 8

    payload = json.dumps(
        {
            "prompt": args.prompt,
            "n_predict": args.n_predict,
            "stream": True,
            "temperature": 0,
            "top_p": 1,
            "seed": 42,
        }
    ).encode("utf-8")
    started = time.monotonic()
    deadline = started + args.deadline_seconds
    result = make_ttft_result(
        run_id=args.run_id,
        model_id=args.model_id,
        model_revision=args.model_revision,
        runtime_name=args.runtime_name,
        runtime_version=args.runtime_version,
        runtime_build=args.runtime_build,
        runtime_commit=args.runtime_commit,
        context_size=args.context_size,
        prompt_sha256=args.prompt_sha256.lower(),
    )
    conn = http.client.HTTPConnection(args.host, args.port, timeout=args.deadline_seconds)
    watcher = DeadlineWatcher(
        max(0.0, deadline - time.monotonic()),
        conn.close,
    )
    watcher.start()
    request_started = False
    try:
        conn.request(
            "POST",
            "/completion",
            body=payload,
            headers={"Content-Type": "application/json"},
        )
        request_started = True
        response = conn.getresponse()
        if response.status != 200:
            result["error"] = f"HTTP {response.status}"
            result["stop_reason"] = "ttft_http_error"
            result["status"] = "aborted"
            result["experiment_status"] = "failed_aborted"
            result["total_time_s"] = round(time.monotonic() - started, 6)
        else:
            reader = DeadlineLineReader(
                response,
                deadline=deadline,
                max_line_bytes=MAX_SSE_LINE_BYTES,
            )
            try:
                parse_sse_stream(
                    reader,
                    result=result,
                    started=started,
                    deadline=deadline,
                    max_line_bytes=MAX_SSE_LINE_BYTES,
                    max_total_bytes=MAX_SSE_TOTAL_BYTES,
                    deadline_hit=lambda: watcher.hit,
                )
            finally:
                reader.close()
    except TimeoutError as exc:
        if watcher.hit:
            _mark_failure(
                result,
                reason="ttft_deadline_exceeded",
                error="overall deadline exceeded",
                aborted=request_started,
            )
        elif request_started:
            _mark_failure(
                result,
                reason="ttft_timeout",
                error=f"timeout: {exc}",
                aborted=True,
            )
        else:
            _mark_failure(
                result,
                reason="ttft_connection_timeout",
                error=f"timeout before request: {exc}",
                aborted=False,
            )
        result["total_time_s"] = round(time.monotonic() - started, 6)
    except OSError as exc:
        if watcher.hit:
            _mark_failure(
                result,
                reason="ttft_deadline_exceeded",
                error=f"overall deadline exceeded: {exc}",
                aborted=request_started,
            )
        else:
            reason = "ttft_error" if request_started else "ttft_connection_failed"
            _mark_failure(
                result,
                reason=reason,
                error=f"{type(exc).__name__}: {exc}",
                aborted=request_started,
            )
        result["total_time_s"] = round(time.monotonic() - started, 6)
    except http.client.HTTPException as exc:
        if watcher.hit:
            _mark_failure(
                result,
                reason="ttft_deadline_exceeded",
                error=f"overall deadline exceeded: {exc}",
                aborted=request_started,
            )
        else:
            _mark_failure(
                result,
                reason="ttft_error" if request_started else "ttft_connection_failed",
                error=f"{type(exc).__name__}: {exc}",
                aborted=request_started,
            )
        result["total_time_s"] = round(time.monotonic() - started, 6)
    finally:
        watcher.cancel()
        conn.close()
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
    print(text)
    if result["first_token_seen"] and result["stop_reason"] is None:
        return 0
    return 1


def math_isfinite_positive(value: float) -> bool:
    return isinstance(value, (int, float)) and value > 0 and value != float("inf")


if __name__ == "__main__":
    raise SystemExit(main())
