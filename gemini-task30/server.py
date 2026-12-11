"""Серверный proxy для облачных запросов.

Единственное место, где читается CLOUD_API_KEY. Клиент вызывает только
/cloud и никогда не получает ключ.
"""

from __future__ import annotations

import argparse
import json
import os
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable

import config


def load_server_env(path: Path | None = None) -> None:
    """Загружает .env только в серверном процессе; ключ не отдаётся клиенту."""

    env_path = path or (config.PROJECT_ROOT / ".env")
    if not env_path.is_file():
        return
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip("'\"")
        if key and key not in os.environ:
            os.environ[key] = value


def _redact(message: str, secret: str) -> str:
    return message.replace(secret, "[redacted]") if secret else message


def process_cloud(
    payload: dict,
    *,
    env: dict | None = None,
    post: Callable[[str, dict, dict, float], tuple[int, dict]] | None = None,
) -> tuple[int, dict, bool]:
    """Обработать облачный запрос.

    Возвращает (http_status, body, cloud_called). Private блокируется до
    чтения ключа и до сетевого вызова.
    """

    env = os.environ if env is None else env
    if not isinstance(payload, dict):
        return 400, {"ok": False, "error": "payload must be an object"}, False
    if payload.get("private") is True:
        return (
            403,
            {"ok": False, "error": "private requests are blocked by proxy"},
            False,
        )
    text = payload.get("text")
    if not isinstance(text, str) or not text.strip():
        return 400, {"ok": False, "error": "text is required"}, False

    if str(env.get("CLOUD_MOCK", "")).lower() in {"1", "true", "yes", "on"}:
        return (
            200,
            {
                "ok": True,
                "answer": "Mock cloud answer: deterministic proxy response.",
                "model": env.get("CLOUD_MODEL", config.CLOUD_MODEL),
                "usage": {"prompt_tokens": max(1, len(text) // 4), "completion_tokens": 12},
                "timings": {},
                "mock": True,
            },
            False,
        )

    api_key = env.get("CLOUD_API_KEY", "").strip()
    if not api_key:
        return (
            503,
            {"ok": False, "error": "cloud_not_configured: CLOUD_API_KEY is not set"},
            False,
        )

    base = env.get("CLOUD_API_BASE", "https://api.deepseek.com/v1").rstrip("/")
    model = env.get("CLOUD_MODEL", config.CLOUD_MODEL)
    timeout = float(env.get("CLOUD_TIMEOUT_S", "60"))
    body = {
        "model": model,
        "messages": [
            {
                "role": "system",
                "content": "Отвечай кратко и по существу. Не раскрывай служебные данные.",
            },
            {"role": "user", "content": text},
        ],
        "max_tokens": int(payload.get("max_tokens") or 256),
        "temperature": 0.2,
    }
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key}",
    }

    if post is None:
        def post(url: str, body: dict, headers: dict, timeout_s: float) -> tuple[int, dict]:
            request = urllib.request.Request(
                url,
                data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                headers=headers,
                method="POST",
            )
            try:
                with urllib.request.urlopen(request, timeout=timeout_s) as response:
                    return response.status, json.loads(response.read().decode("utf-8"))
            except urllib.error.HTTPError as exc:
                return exc.code, {"error": f"upstream HTTP {exc.code}"}
            except (OSError, ValueError, urllib.error.URLError) as exc:
                return 502, {"error": f"upstream unavailable: {type(exc).__name__}"}

    status, data = post(f"{base}/chat/completions", body, headers, timeout)
    if status != 200:
        error = str(data.get("error") or "cloud request failed")
        return 502, {"ok": False, "error": _redact(error, api_key)}, True
    try:
        answer = data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
        return 502, {"ok": False, "error": "upstream returned no answer"}, True
    usage = data.get("usage") or {}
    return (
        200,
        {
            "ok": True,
            "answer": str(answer),
            "model": str(data.get("model") or model),
            "usage": {
                "prompt_tokens": usage.get("prompt_tokens"),
                "completion_tokens": usage.get("completion_tokens"),
            },
            "timings": data.get("timings") or {},
            "mock": False,
        },
        True,
    )


def make_handler(env: dict | None = None):
    env = os.environ if env is None else env

    class Handler(BaseHTTPRequestHandler):
        server_version = "Day30CloudProxy/1.0"

        def _send(self, status: int, body: dict) -> None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:  # noqa: N802
            if self.path == "/health":
                self._send(
                    200,
                    {
                        "status": "ok",
                        "mock": str(env.get("CLOUD_MOCK", "")).lower()
                        in {"1", "true", "yes", "on"},
                    },
                )
            else:
                self._send(404, {"ok": False, "error": "not found"})

        def do_POST(self) -> None:  # noqa: N802
            if self.path != "/cloud":
                self._send(404, {"ok": False, "error": "not found"})
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                payload = json.loads(self.rfile.read(length).decode("utf-8"))
            except (ValueError, OSError):
                self._send(400, {"ok": False, "error": "invalid JSON"})
                return
            status, body, _called = process_cloud(payload, env=env)
            self._send(status, body)

        def log_message(self, fmt: str, *args) -> None:
            # Only method/path/status; never request bodies or headers.
            print(f"[cloud-proxy] {fmt % args}")

    return Handler


def serve(host: str = "127.0.0.1", port: int = 18081, mock: bool = False) -> None:
    if mock:
        os.environ["CLOUD_MOCK"] = "1"
    server = ThreadingHTTPServer((host, port), make_handler(os.environ))
    print(f"[cloud-proxy] listening on http://{host}:{port} mock={mock}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Day30 cloud proxy")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=18081)
    parser.add_argument("--mock", action="store_true", help="deterministic mock cloud; no API call")
    args = parser.parse_args(argv)
    load_server_env()
    serve(args.host, args.port, args.mock)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
