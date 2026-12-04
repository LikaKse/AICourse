"""Day24 settings: citations, sources and anti-hallucination."""

from __future__ import annotations

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
REPO_ROOT = PROJECT_ROOT.parent
TASK21_ROOT = REPO_ROOT / "gemini-task21"
TASK22_ROOT = REPO_ROOT / "gemini-task22"

TASK21_DB = Path(os.environ.get("TASK24_DB_PATH", TASK21_ROOT / "data" / "indexes.db"))
TASK21_CACHE = Path(os.environ.get("TASK21_HF_HOME", TASK21_ROOT / ".cache" / "huggingface"))

DATASETS_DIR = PROJECT_ROOT / "datasets"
CONTROL_DATASET = DATASETS_DIR / "control_questions.json"
TRAP_DATASET = DATASETS_DIR / "trap_questions.json"
CALIBRATION_DATASET = DATASETS_DIR / "calibration_questions.json"
TRAP_AUDIT = DATASETS_DIR / "trap_audit.json"
TRAP_AUDIT_MD = DATASETS_DIR / "trap_audit.md"
CALIBRATION_AUDIT = DATASETS_DIR / "calibration_audit.json"

CONFIG_DIR = PROJECT_ROOT / "config"
THRESHOLD_PATH = CONFIG_DIR / "threshold.json"
CALIBRATION_RESULTS_PATH = CONFIG_DIR / "calibration_results.json"
RESULTS_DIR = PROJECT_ROOT / "results"

MODEL_NAME = os.environ.get("TASK24_MODEL", "intfloat/multilingual-e5-small")
MODEL_REVISION = os.environ.get(
    "TASK24_MODEL_REVISION", "614241f622f53c4eeff9890bdc4f31cfecc418b3"
)
EMBEDDING_DIM = 384

RAW_K = 20
TOP_K = 5
DEFAULT_FAMILY = "structural"
DEFAULT_TOP_K = TOP_K
DEFAULT_RAW_K = RAW_K

SCHEMA_VERSION = "day24-v1"
THRESHOLD_SCHEMA_VERSION = "day24-threshold-v1"
CALIBRATION_SCHEMA_VERSION = "day24-calibration-v1"
TRAP_AUDIT_SCHEMA_VERSION = "day24-trap-audit-v1"
CALIBRATION_AUDIT_SCHEMA_VERSION = "day24-calibration-audit-v1"
PROMPT_VERSION = "day24-prompt-v1"
NORMALIZER_VERSION = "ws-v1"
ANCHOR_POLICY_VERSION = "anchors-v2"
CLAIM_SPLITTER_VERSION = "claims-v1"

MIN_QUOTE_CHARS = 20
MAX_QUOTE_CHARS = 1000

REFUSAL_TEMPLATE = (
    "По имеющимся источникам я не знаю ответа на этот вопрос. "
    "Уточните, пожалуйста, вопрос или укажите, о каком проекте и разделе идёт речь."
)

FAKE_PROVIDER = "fake-extractive"
ADVERSARIAL_PROVIDER = "fake-adversarial"

# Day24 is offline-only. There is deliberately no live API switch.
LIVE_REQUESTS_ALLOWED = 0
