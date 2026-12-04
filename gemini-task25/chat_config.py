"""Настройки Дня 25: mini-chat поверх read-only RAG и task memory."""

from __future__ import annotations

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
REPO_ROOT = PROJECT_ROOT.parent

DAY15_ROOT = REPO_ROOT / "gemini-task15"
DAY21_ROOT = REPO_ROOT / "gemini-task21"
DAY24_ROOT = REPO_ROOT / "gemini-task24"

TASK21_DB = Path(os.environ.get("TASK25_DB_PATH", DAY21_ROOT / "data" / "indexes.db"))
TASK21_CACHE = Path(os.environ.get("TASK21_HF_HOME", DAY21_ROOT / ".cache" / "huggingface"))
THRESHOLD_PATH = DAY24_ROOT / "config" / "threshold.json"

SCENARIO_DIR = PROJECT_ROOT / "scenarios"
RESULTS_DIR = PROJECT_ROOT / "results"
STATE_DIR = PROJECT_ROOT / "state"
DAY15_MEMORY_STATE = STATE_DIR / "day15_memory"

FAMILY = "structural"
RAW_K = 20
TOP_K = 5
HISTORY_WINDOW = 12
TASK_ID = "chat-session-1"

RETRIEVAL_TTL_SECONDS = 900
MAX_RETRIEVALS = 128
MIN_QUOTE_CHARS = 20
MAX_QUOTE_CHARS = 1000
IPC_TIMEOUTS = {
    "health": 60.0,
    "retrieve": 30.0,
    "validate_answer": 10.0,
    "check_chunks": 10.0,
    "discard_retrieval": 5.0,
    "memory": 5.0,
    "shutdown": 5.0,
}

REFUSAL_TEMPLATE = (
    "По имеющимся источникам я не знаю ответа на этот вопрос. "
    "Уточните, пожалуйста, вопрос или укажите, о каком проекте и разделе идёт речь."
)

# Worker получает только эти переменные окружения, без API-ключей.
WORKER_ENV_KEYS = (
    "PATH",
    "HOME",
    "LANG",
    "LC_ALL",
    "PYTHONPATH",
    "HF_HOME",
    "HF_HUB_OFFLINE",
    "TRANSFORMERS_OFFLINE",
    "PYTHONDONTWRITEBYTECODE",
)
