"""Настройки Дня 22: RAG поверх read-only индексов Дня 21."""

from __future__ import annotations

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
REPO_ROOT = PROJECT_ROOT.parent
TASK21_ROOT = REPO_ROOT / "gemini-task21"
TASK21_DB = Path(os.environ.get("TASK22_DB_PATH", TASK21_ROOT / "data" / "indexes.db"))
TASK21_CACHE = Path(os.environ.get("TASK21_HF_HOME", TASK21_ROOT / ".cache" / "huggingface"))
DATASET_PATH = PROJECT_ROOT / "dataset.json"
RESULTS_DIR = PROJECT_ROOT / "results"

MODEL_NAME = "intfloat/multilingual-e5-small"
MODEL_REVISION = "614241f622f53c4eeff9890bdc4f31cfecc418b3"
EMBEDDING_DIM = 384
DEFAULT_TOP_K = 5
DEFAULT_FAMILY = "structural"
DEFAULT_MODE = "both"

LLM_MODEL = os.environ.get("TASK22_LLM_MODEL", "gemini-3.5-flash-lite")
LLM_TEMPERATURE = 0.0
LLM_TOP_P = 1.0
LLM_MAX_OUTPUT_TOKENS = 1024
LLM_THINKING_LEVEL = "LOW"
LLM_TIMEOUT_SECONDS = 60.0
LLM_RETRY_ATTEMPTS = 3
LLM_RETRY_STATUS_CODES = (429, 500, 502, 503, 504)
HARD_LIVE_REQUEST_LIMIT = 40

PROMPT_VERSION = "day22-v1"
SCHEMA_VERSION = "1"

# Ориентир для локальной pre-flight оценки; не заменяет фактический usage.
PRICING = {
    "input_per_1m": 0.30,
    "output_per_1m": 2.50,
    "source": "https://aistudio.google.com/docs/pricing",
    "checked": "2026-11-06",
}
