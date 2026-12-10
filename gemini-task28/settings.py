"""Настройки Day28 M1: offline RAG-каркас поверх Day21/Day22/Day24.

M1 не запускает E5, torch, llama-cli, llama-tokenize и не вызывает API.
Все пути к предыдущим дням используются только для чтения.
"""

from __future__ import annotations

from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
REPO_ROOT = PROJECT_ROOT.parent

TASK21_ROOT = REPO_ROOT / "gemini-task21"
TASK22_ROOT = REPO_ROOT / "gemini-task22"
TASK24_ROOT = REPO_ROOT / "gemini-task24"
TASK27_ROOT = REPO_ROOT / "gemini-task27"

TASK21_DB = TASK21_ROOT / "data" / "indexes.db"
TASK22_CONTROL_DATASET = TASK22_ROOT / "dataset.json"
TASK24_TRAP_DATASET = TASK24_ROOT / "datasets" / "trap_questions.json"

E5_MODEL_NAME = "intfloat/multilingual-e5-small"
E5_MODEL_REVISION = "614241f622f53c4eeff9890bdc4f31cfecc418b3"
E5_CACHE_DIR = TASK21_ROOT / ".cache" / "huggingface"

TASK27_MODEL = (
    TASK27_ROOT
    / "models"
    / "qwen2.5-0.5b"
    / "qwen2.5-0.5b-instruct-q4_k_m.gguf"
)
TASK27_MODEL_SHA256 = (
    "74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db"
)
LLAMA_TOKENIZE = (
    REPO_ROOT
    / "gemini-task26"
    / "runtime"
    / "llama-b13044-bin-macos-x64"
    / "llama-tokenize"
)
LLAMA_TOKENIZE_SHA256 = (
    "1df3bd475272f1bb7395ff103616f989fb66346f4a33c1bf39ff32d94799c9ea"
)
M2_CONTEXTS = (1024, 2048)
M2_TOP_VARIANTS = (1, 3, 5)
M2_RAW_TOP_K = 20
M2_MAX_OUTPUT_TOKENS = 192
M2_SAFETY_MARGIN = 128
M2_TOKENIZER_TIMEOUT = 30.0
M2_MAX_SWAP_GROWTH_MB = 512.0
M2_MIN_SWAP_FREE_MB = 128.0
M2_MIN_FREE_PAGES = 8192
M2_CRITICAL_PRESSURE_LEVEL = 2
M2_STAGE_TIMEOUT = 1800.0

# Зафиксировано по фактическому read-only состоянию Day21.
ACTIVE_FAMILY = "structural"
EXPECTED_INDEX_ID = "structural-20261201T145249+0000-4bfb4d25c4-dcc230"
EXPECTED_BUILD_FINGERPRINT = (
    "4bfb4d25c4004564b9eaff5d939d124a0616de55e024a06fc01e1e0e0ea171e2"
)
EXPECTED_DB_SHA256 = (
    "2e91857f8e24f8404f35f350b5fc10ec99e1d5b57155d7864129d37e9a60d656"
)

EXPECTED_CONTROL_COUNT = 10
EXPECTED_TRAP_COUNT = 5

SCHEMA_VERSION = "day28-m1"
PROMPT_VERSION = "day28-m1"

DEFAULT_CONTEXT_SIZE = 2048
ALLOWED_CONTEXT_SIZES = (1024, 2048)
DEFAULT_TOP_K = 5
TOP_K_VARIANTS = (1, 3, 5)
DEFAULT_MAX_OUTPUT_TOKENS = 192
MAX_OUTPUT_TOKENS = 256
DEFAULT_SAFETY_MARGIN = 128

MIN_QUOTE_CHARS = 20
MAX_QUOTE_CHARS = 1000

RESULTS_DIR = PROJECT_ROOT / "results"

# Системное сообщение Qwen2.5 ChatML. Policy RAG передаётся в user-сообщении,
# потому что интерфейс Day27 не отделяет system prompt от prompt-файла.
QWEN_SYSTEM_PROMPT = (
    "You are Qwen, created by Alibaba Cloud. You are a helpful assistant."
)

REFUSAL_TEMPLATE = (
    "По имеющимся источникам я не знаю ответа на этот вопрос. "
    "Уточните, пожалуйста, вопрос или укажите, о каком проекте и разделе идёт речь."
)

# Служебные лимиты M1.
MAX_PROMPT_CHARS = 1_000_000
