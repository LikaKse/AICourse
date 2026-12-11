"""Конфигурация Day30.

Клиентская часть читает только не-секретные настройки. API-ключ облака
читается исключительно server.py из его собственного окружения/.env.
"""

from __future__ import annotations

import os
import socket
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parent
REPO_ROOT = PROJECT_ROOT.parent


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _path_env(name: str, default: Path) -> Path:
    value = _env(name)
    if not value:
        return default
    path = Path(value).expanduser()
    return path if path.is_absolute() else (PROJECT_ROOT / path).resolve()


def _bool_env(name: str, default: bool = False) -> bool:
    value = _env(name).lower()
    if not value:
        return default
    return value in {"1", "true", "yes", "on"}


# Локальный runtime и модель: уже есть в репозитории, ничего не скачиваем.
LOCAL_MODEL_PATH = _path_env(
    "LOCAL_MODEL_PATH",
    REPO_ROOT
    / "gemini-task27"
    / "models"
    / "qwen2.5-0.5b"
    / "qwen2.5-0.5b-instruct-q4_k_m.gguf",
)
LOCAL_SERVER_BIN = _path_env(
    "LOCAL_SERVER_BIN",
    REPO_ROOT
    / "gemini-task26"
    / "runtime"
    / "llama-b13044-bin-macos-x64"
    / "llama-server",
)
LOCAL_HOST = _env("LOCAL_HOST", "127.0.0.1")
LOCAL_PORT = int(_env("LOCAL_PORT", "18080"))
LOCAL_CTX = int(_env("LOCAL_CTX", "1024"))
LOCAL_THREADS = int(_env("LOCAL_THREADS", "2"))
LOCAL_MAX_TOKENS = int(_env("LOCAL_MAX_TOKENS", "160"))
LOCAL_TEMPERATURE = float(_env("LOCAL_TEMPERATURE", "0.2"))
LOCAL_TIMEOUT_S = float(_env("LOCAL_TIMEOUT_S", "120"))

# Клиент знает только URL proxy. Ключа здесь нет.
CLOUD_PROXY_URL = _env("CLOUD_PROXY_URL", "http://127.0.0.1:18081").rstrip("/")
CLOUD_MODEL = _env("CLOUD_MODEL", "deepseek-chat")
CLOUD_TIMEOUT_S = float(_env("CLOUD_TIMEOUT_S", "60"))
CLOUD_MAX_TOKENS = int(_env("CLOUD_MAX_TOKENS", "256"))

# Только для расчёта ориентировочной стоимости; не реальные счета.
CLOUD_PRICE_INPUT_PER_1M = float(_env("CLOUD_PRICE_INPUT_PER_1M", "0.27"))
CLOUD_PRICE_OUTPUT_PER_1M = float(_env("CLOUD_PRICE_OUTPUT_PER_1M", "1.10"))

FORCE_OFFLINE = _bool_env("FORCE_OFFLINE", False)


def network_available(timeout: float = 1.0) -> bool:
    """Проверка доступности сети без отправки пользовательских данных.

    Это только TCP-проверка до публичного адреса. В тестах и demo она
    подменяется/отключается, чтобы offline-сценарий был воспроизводим.
    """

    if FORCE_OFFLINE:
        return False
    try:
        with socket.create_connection(("1.1.1.1", 443), timeout=timeout):
            return True
    except OSError:
        return False


def proxy_health_url() -> str:
    return f"{CLOUD_PROXY_URL}/health"
