"""Общий JSONL-цикл worker-процесса."""

from __future__ import annotations

import json
import sys
import traceback
from typing import Any


class WorkerError(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(f"{code}: {message}")


def run_worker(handler) -> None:
    """Читает JSONL из stdin, пишет JSONL в stdout. Диагностика — только stderr."""

    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        request_id = None
        try:
            request = json.loads(line)
            if not isinstance(request, dict):
                raise WorkerError("PROTOCOL_INVALID", "request должен быть объектом")
            request_id = request.get("id")
            op = request.get("op")
            payload = request.get("payload", {})
            if not isinstance(request_id, str) or not request_id:
                raise WorkerError("PROTOCOL_INVALID", "id должен быть непустой строкой")
            if not isinstance(op, str) or not op:
                raise WorkerError("PROTOCOL_INVALID", "op должен быть непустой строкой")
            if not isinstance(payload, dict):
                raise WorkerError("PROTOCOL_INVALID", "payload должен быть объектом")
            if op == "shutdown":
                _write({"id": request_id, "ok": True, "result": {"shutdown": True}})
                return
            result = handler.dispatch(op, payload)
            if not isinstance(result, dict):
                raise WorkerError("WORKER_ERROR", "handler вернул не объект")
            _write({"id": request_id, "ok": True, "result": result})
        except WorkerError as exc:
            _write({
                "id": request_id,
                "ok": False,
                "error": {"code": exc.code, "message": exc.message},
            })
        except Exception as exc:  # fail-closed
            traceback.print_exc(file=sys.stderr)
            _write({
                "id": request_id,
                "ok": False,
                "error": {"code": "WORKER_ERROR", "message": f"{type(exc).__name__}: {exc}"},
            })


def _write(payload: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
    sys.stdout.flush()
