"""Настройки Дня 23: retrieval strategies over read-only Day21 indexes."""

from __future__ import annotations

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
REPO_ROOT = PROJECT_ROOT.parent
TASK21_ROOT = REPO_ROOT / "gemini-task21"
TASK22_ROOT = REPO_ROOT / "gemini-task22"
TASK21_DB = Path(os.environ.get("TASK23_DB_PATH", TASK21_ROOT / "data" / "indexes.db"))
TASK21_CACHE = Path(os.environ.get("TASK21_HF_HOME", TASK21_ROOT / ".cache" / "huggingface"))

DATASET_PATH = PROJECT_ROOT / "dataset.json"
DATASET_EXTRA_PATH = PROJECT_ROOT / "dataset_lexical_extra.json"
RESULTS_DIR = PROJECT_ROOT / "results"

MODEL_NAME = "intfloat/multilingual-e5-small"
MODEL_REVISION = "614241f622f53c4eeff9890bdc4f31cfecc418b3"
EMBEDDING_DIM = 384

RAW_K = 20
TOP_K = 5
RRF_K = 60
RRF_VECTOR_WEIGHT = 1.0
RRF_LEXICAL_WEIGHT = 1.0
MMR_LAMBDA = 0.7
BM25_K1 = 1.2
BM25_B = 0.75

THRESHOLD_RULES = ("absolute_0.55", "absolute_0.65", "top1_minus_0.01", "top1_minus_0.02", "top1_minus_0.03", "top1_minus_0.05")
MMR_LAMBDAS = (0.5, 0.6, 0.7, 0.8, 0.9)
RRF_LEXICAL_WEIGHTS = (0.5, 1.0, 1.5)

LLM_MODEL = os.environ.get("TASK23_LLM_MODEL", "gemini-3.5-flash-lite")
LLM_TEMPERATURE = 0.0
LLM_MAX_OUTPUT_TOKENS = 256
REWRITE_PROMPT_VERSION = "day23-rewrite-v1"
FAKE_REWRITE_VERSION = "day23-fake-rewrite-v1"
HARD_LIVE_REWRITE_LIMIT = 20

SCHEMA_VERSION = "1"
