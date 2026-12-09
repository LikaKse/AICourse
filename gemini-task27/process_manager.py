"""Bounded, concurrent stdout/stderr process management.

The manager runs an argv list without a shell, reads stdout and stderr in two
independent threads, enforces per-stream byte limits, and terminates the whole
process group on timeout, cancellation, or a streaming failure.
"""

from __future__ import annotations

import codecs
import os
import signal
import subprocess
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Sequence

from config import LLAMA_ENV, MAX_STDERR_BYTES, MAX_STDOUT_BYTES
from errors import (
    BusyError,
    NonZeroExitError,
    OutputDecodeError,
    OutputLimitError,
    ProcessCancelledError,
    ProcessError,
    ProcessTimeoutError,
)


@dataclass(frozen=True)
class ProcessResult:
    returncode: int
    stdout: str
    stderr: str
    wall_s: float
    timed_out: bool = False
    cancelled: bool = False
    stdout_limit_exceeded: bool = False
    stderr_limit_exceeded: bool = False


@dataclass
class _SharedState:
    stop_event: threading.Event = field(default_factory=threading.Event)
    lock: threading.Lock = field(default_factory=threading.Lock)
    limit_exceeded: bool = False
    limit_stream: str | None = None
    decode_error: str | None = None
    read_error: str | None = None
    callback_error: str | None = None


class _StreamReader(threading.Thread):
    def __init__(
        self,
        *,
        name: str,
        pipe: Any,
        limit: int,
        errors: str,
        callback: Callable[[str], None] | None,
        shared: _SharedState,
    ) -> None:
        super().__init__(name=f"task27-{name}-reader", daemon=True)
        self.stream_name = name
        self.pipe = pipe
        self.limit = limit
        self.errors = errors
        self.callback = callback
        self.shared = shared
        self.text = ""

    def _fail(self, kind: str, message: str) -> None:
        with self.shared.lock:
            if kind == "limit":
                self.shared.limit_exceeded = True
                self.shared.limit_stream = self.stream_name
            elif kind == "decode":
                self.shared.decode_error = f"{self.stream_name}:{message}"
            elif kind == "read":
                self.shared.read_error = f"{self.stream_name}:{message}"
            else:
                self.shared.callback_error = f"{self.stream_name}:{message}"
        self.shared.stop_event.set()

    def run(self) -> None:  # noqa: D401 - thread body
        decoder = codecs.getincrementaldecoder("utf-8")(errors=self.errors)
        parts: list[str] = []
        total = 0
        try:
            while not self.shared.stop_event.is_set():
                try:
                    chunk = self.pipe.read(65536)
                except Exception as exc:  # noqa: BLE001 - controlled error
                    self._fail("read", f"{type(exc).__name__}:{exc}")
                    return
                if not chunk:
                    break
                total += len(chunk)
                if total > self.limit:
                    self._fail(
                        "limit",
                        f"{self.stream_name} exceeded {self.limit} bytes",
                    )
                    return
                try:
                    text = decoder.decode(chunk)
                except UnicodeDecodeError as exc:
                    self._fail("decode", str(exc))
                    return
                if text:
                    parts.append(text)
                    if self.callback is not None:
                        try:
                            self.callback(text)
                        except Exception as exc:  # noqa: BLE001
                            self._fail(
                                "callback",
                                f"{type(exc).__name__}:{exc}",
                            )
                            return
            if not self.shared.stop_event.is_set():
                try:
                    tail = decoder.decode(b"", final=True)
                except UnicodeDecodeError as exc:
                    self._fail("decode", str(exc))
                    return
                if tail:
                    parts.append(tail)
                    if self.callback is not None:
                        try:
                            self.callback(tail)
                        except Exception as exc:  # noqa: BLE001
                            self._fail(
                                "callback",
                                f"{type(exc).__name__}:{exc}",
                            )
                            return
        finally:
            self.text = "".join(parts)
            try:
                self.pipe.close()
            except Exception:
                pass


class ProcessManager:
    """Start at most one child process and stream its output safely."""

    def __init__(
        self,
        *,
        popen_factory: Callable[..., Any] = subprocess.Popen,
        kill_group: Callable[[int, int], None] = os.killpg,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        poll_interval: float = 0.05,
        wait_timeout: float = 5.0,
        reader_join_timeout: float = 5.0,
        stdout_limit: int = MAX_STDOUT_BYTES,
        stderr_limit: int = MAX_STDERR_BYTES,
        env: dict[str, str] | None = None,
    ) -> None:
        self._popen_factory = popen_factory
        self._kill_group = kill_group
        self._sleep = sleep
        self._clock = clock
        self._poll_interval = poll_interval
        self._wait_timeout = wait_timeout
        self._reader_join_timeout = reader_join_timeout
        self._stdout_limit = stdout_limit
        self._stderr_limit = stderr_limit
        self._env = dict(LLAMA_ENV if env is None else env)
        self._state_lock = threading.Lock()
        self._active = False
        self._proc: Any | None = None
        self._cancel_event = threading.Event()
        self._last_pid: int | None = None

    @property
    def is_busy(self) -> bool:
        with self._state_lock:
            return self._active

    @property
    def last_pid(self) -> int | None:
        with self._state_lock:
            return self._last_pid

    def _acquire(self) -> None:
        with self._state_lock:
            if self._active:
                raise BusyError("Model is busy")
            self._active = True

    def _release(self) -> None:
        with self._state_lock:
            self._active = False
            self._proc = None

    def cancel(self) -> None:
        """Request cancellation and kill the active process group."""
        self._cancel_event.set()
        with self._state_lock:
            proc = self._proc
        if proc is not None:
            self._kill(proc)

    def _kill(self, proc: Any) -> None:
        try:
            self._kill_group(proc.pid, signal.SIGKILL)
        except (AttributeError, OSError, ProcessLookupError):
            try:
                proc.kill()
            except Exception:
                pass

    def _terminate(self, proc: Any) -> None:
        self._kill(proc)
        try:
            proc.wait(timeout=self._wait_timeout)
        except Exception:
            pass

    def _join_readers(self, readers: Sequence[_StreamReader]) -> None:
        for reader in readers:
            reader.join(timeout=self._reader_join_timeout)
        for reader in readers:
            if reader.is_alive():
                try:
                    reader.pipe.close()
                except Exception:
                    pass
                reader.join(timeout=self._reader_join_timeout)

    def run(
        self,
        argv: Sequence[str],
        *,
        timeout: float,
        on_stdout: Callable[[str], None] | None = None,
        on_stderr: Callable[[str], None] | None = None,
    ) -> ProcessResult:
        if isinstance(argv, (str, bytes)) or not argv:
            raise ProcessError("argv must be a non-empty sequence of strings")
        if timeout <= 0:
            raise ProcessError("timeout must be positive")
        self._acquire()
        try:
            self._cancel_event.clear()
            try:
                proc = self._popen_factory(
                    list(argv),
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    start_new_session=True,
                    env=dict(self._env),
                    shell=False,
                    bufsize=0,
                )
            except OSError as exc:
                raise ProcessError(f"cannot start process: {exc}") from exc
            with self._state_lock:
                self._proc = proc
                self._last_pid = proc.pid
            shared = _SharedState()
            stdout_reader = _StreamReader(
                name="stdout",
                pipe=proc.stdout,
                limit=self._stdout_limit,
                errors="strict",
                callback=on_stdout,
                shared=shared,
            )
            stderr_reader = _StreamReader(
                name="stderr",
                pipe=proc.stderr,
                limit=self._stderr_limit,
                errors="replace",
                callback=on_stderr,
                shared=shared,
            )
            readers = (stdout_reader, stderr_reader)
            stdout_reader.start()
            stderr_reader.start()
            started = self._clock()
            deadline = started + timeout
            reason: str | None = None
            returncode: int | None = None
            try:
                while True:
                    if self._cancel_event.is_set():
                        reason = "cancelled"
                        break
                    if shared.stop_event.is_set():
                        reason = "stream_error"
                        break
                    if proc.poll() is not None:
                        break
                    if self._clock() >= deadline:
                        reason = "timeout"
                        break
                    self._sleep(self._poll_interval)
                if proc.poll() is None and reason is not None:
                    self._terminate(proc)
                try:
                    returncode = proc.wait(timeout=self._wait_timeout)
                except subprocess.TimeoutExpired:
                    self._terminate(proc)
                    returncode = proc.wait(timeout=self._wait_timeout)
            except BaseException:
                self._terminate(proc)
                raise
            finally:
                self._join_readers(readers)
                with self._state_lock:
                    self._proc = None
            wall_s = self._clock() - started
            stdout_text = stdout_reader.text
            stderr_text = stderr_reader.text

            if shared.limit_exceeded:
                raise OutputLimitError(
                    f"{shared.limit_stream} exceeded the configured byte limit"
                )
            if shared.decode_error is not None:
                raise OutputDecodeError(shared.decode_error)
            if shared.callback_error is not None:
                raise ProcessError(
                    f"stream callback failed: {shared.callback_error}"
                )
            if shared.read_error is not None:
                raise ProcessError(f"stream read failed: {shared.read_error}")
            if reason == "timeout":
                raise ProcessTimeoutError(
                    f"process exceeded timeout of {timeout:.1f}s"
                )
            if reason == "cancelled":
                raise ProcessCancelledError("process was cancelled")
            if reason == "stream_error":
                raise ProcessError("stream stopped unexpectedly")
            if returncode is None:
                raise ProcessError("process did not return an exit code")
            if returncode != 0:
                tail = stderr_text.strip().splitlines()[-1:] or [""]
                raise NonZeroExitError(returncode=returncode, stderr_tail=tail[0])
            return ProcessResult(
                returncode=returncode,
                stdout=stdout_text,
                stderr=stderr_text,
                wall_s=wall_s,
                timed_out=False,
                cancelled=False,
                stdout_limit_exceeded=False,
                stderr_limit_exceeded=False,
            )
        finally:
            self._release()
