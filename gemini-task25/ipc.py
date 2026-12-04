"""JSONL IPC-клиент для subprocess workers."""

from __future__ import annotations

import atexit
import json
import os
import selectors
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import chat_config


class IPCError(RuntimeError):
    pass


class WorkerTimeout(IPCError):
    pass


class WorkerCrashed(IPCError):
    pass


class ProtocolError(IPCError):
    pass


class IPCClient:
    """Один worker на один JSONL-канал."""

    def __init__(
        self,
        worker_path: Path,
        *,
        name: str,
        stderr_log: Path | None = None,
        env_extra: dict[str, str] | None = None,
        args: list[str] | None = None,
    ) -> None:
        self.worker_path = Path(worker_path)
        self.name = name
        self.stderr_log = stderr_log
        self.env_extra = env_extra or {}
        self.args = list(args or [])
        self.proc: subprocess.Popen[str] | None = None
        self._selector: selectors.BaseSelector | None = None
        self._counter = 0
        self._closed = False
        self._stderr_lines: list[str] = []
        self._stderr_thread: threading.Thread | None = None
        atexit.register(self.close)

    def _env(self) -> dict[str, str]:
        env = {key: os.environ[key] for key in chat_config.WORKER_ENV_KEYS if key in os.environ}
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env.setdefault("HF_HUB_OFFLINE", "1")
        env.setdefault("TRANSFORMERS_OFFLINE", "1")
        env.update(self.env_extra)
        return env

    def start(self) -> None:
        if self.proc is not None:
            return
        if not self.worker_path.is_file():
            raise IPCError(f"worker не найден: {self.worker_path}")
        self.proc = subprocess.Popen(
            [sys.executable, "-B", str(self.worker_path), *self.args],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
            cwd=str(chat_config.PROJECT_ROOT),
            env=self._env(),
        )
        if self.proc.stdout is None or self.proc.stdin is None:
            raise IPCError("не удалось открыть pipes worker")
        self._selector = selectors.DefaultSelector()
        self._selector.register(self.proc.stdout, selectors.EVENT_READ)
        self._stderr_thread = threading.Thread(
            target=self._drain_stderr, name=f"{self.name}-stderr", daemon=True
        )
        self._stderr_thread.start()

    def _drain_stderr(self) -> None:
        if self.proc is None or self.proc.stderr is None:
            return
        for line in self.proc.stderr:
            self._stderr_lines.append(line.rstrip("\n"))
            if len(self._stderr_lines) > 500:
                self._stderr_lines = self._stderr_lines[-500:]
        if self.stderr_log is not None:
            try:
                self.stderr_log.parent.mkdir(parents=True, exist_ok=True)
                self.stderr_log.write_text(
                    "\n".join(self._stderr_lines) + "\n", encoding="utf-8"
                )
            except OSError:
                pass

    def request(
        self,
        op: str,
        payload: dict[str, Any] | None = None,
        *,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        self.start()
        assert self.proc is not None and self.proc.stdin is not None
        if self._closed:
            raise WorkerCrashed(f"{self.name}: клиент уже закрыт")
        if self.proc.poll() is not None:
            raise WorkerCrashed(f"{self.name}: worker завершился с кодом {self.proc.returncode}")
        self._counter += 1
        request_id = f"{self.name}-{self._counter}"
        request = {"id": request_id, "op": op, "payload": payload or {}}
        try:
            self.proc.stdin.write(json.dumps(request, ensure_ascii=False) + "\n")
            self.proc.stdin.flush()
        except (BrokenPipeError, OSError) as exc:
            raise WorkerCrashed(f"{self.name}: pipe закрыт: {exc}") from exc
        limit = timeout if timeout is not None else chat_config.IPC_TIMEOUTS.get(op, 10.0)
        try:
            line = self._read_line(limit)
        except WorkerTimeout:
            self._terminate()
            raise
        try:
            response = json.loads(line)
        except json.JSONDecodeError as exc:
            self._terminate()
            raise ProtocolError(
                f"{self.name}: stdout не JSON: {line[:200]!r}"
            ) from exc
        if not isinstance(response, dict) or response.get("id") != request_id:
            self._terminate()
            raise ProtocolError(f"{self.name}: неверный ответ {response!r}")
        if not response.get("ok"):
            error = response.get("error") or {}
            raise IPCError(
                f"{self.name}: {error.get('code', 'WORKER_ERROR')}: "
                f"{error.get('message', 'unknown error')}"
            )
        result = response.get("result")
        if not isinstance(result, dict):
            raise ProtocolError(f"{self.name}: result должен быть объектом")
        return result

    def _read_line(self, timeout: float) -> str:
        assert self.proc is not None and self.proc.stdout is not None
        assert self._selector is not None
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise WorkerTimeout(f"{self.name}: timeout {timeout}s")
            events = self._selector.select(remaining)
            if not events:
                continue
            line = self.proc.stdout.readline()
            if line == "":
                code = self.proc.poll()
                raise WorkerCrashed(f"{self.name}: EOF worker, code={code}")
            return line.rstrip("\n")

    def _terminate(self) -> None:
        if self.proc is None or self.proc.poll() is not None:
            return
        try:
            self.proc.terminate()
            self.proc.wait(timeout=2)
        except Exception:
            try:
                self.proc.kill()
            except Exception:
                pass

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            if self.proc is not None and self.proc.poll() is None:
                try:
                    self._counter += 1
                    request = {
                        "id": f"{self.name}-shutdown",
                        "op": "shutdown",
                        "payload": {},
                    }
                    self.proc.stdin.write(json.dumps(request) + "\n")
                    self.proc.stdin.flush()
                except Exception:
                    pass
                try:
                    self.proc.wait(timeout=5)
                except Exception:
                    self._terminate()
        finally:
            if self._selector is not None:
                try:
                    self._selector.close()
                except Exception:
                    pass
            if self.proc is not None:
                for stream in (self.proc.stdin, self.proc.stdout):
                    try:
                        if stream is not None:
                            stream.close()
                    except Exception:
                        pass
                if self._stderr_thread is not None:
                    self._stderr_thread.join(timeout=1)

    def __enter__(self) -> "IPCClient":
        self.start()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()
