"""Настройки Дня 21: локальная индексация документов."""

from __future__ import annotations

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
REPO_ROOT = PROJECT_ROOT.parent

CORPUS_DIR = PROJECT_ROOT / "corpus"
CORPUS_MANIFEST = CORPUS_DIR / "manifest.json"
AUDIT_OVERRIDES = CORPUS_DIR / "audit_overrides.json"
DATA_DIR = PROJECT_ROOT / "data"
DEFAULT_DB = Path(os.environ.get("TASK21_DB_PATH", DATA_DIR / "indexes.db"))
RESULTS_DIR = PROJECT_ROOT / "results"
CACHE_DIR = Path(os.environ.get("TASK21_HF_HOME", PROJECT_ROOT / ".cache" / "huggingface"))

MODEL_NAME = os.environ.get("TASK21_MODEL", "intfloat/multilingual-e5-small")
MODEL_REVISION = os.environ.get(
    "TASK21_MODEL_REVISION", "614241f622f53c4eeff9890bdc4f31cfecc418b3"
)
EMBEDDING_DIM = 384
MODEL_MAX_TOKENS = 512
TOKEN_BUDGET = 508
BATCH_SIZE = int(os.environ.get("TASK21_BATCH_SIZE", "32"))

FIXED_CHUNK_SIZE = 1000
FIXED_OVERLAP = 200
STRUCTURAL_MIN_CHARS = 250
STRUCTURAL_MAX_CHARS = 1000
STRUCTURAL_OVERLAP = 0

TOKENIZER_NAME = MODEL_NAME
TOKENIZER_REVISION = MODEL_REVISION
ALGORITHM_VERSION = "day21-v1"
SCHEMA_VERSION = "1"

PASSAGE_PREFIX = "passage: "
QUERY_PREFIX = "query: "
