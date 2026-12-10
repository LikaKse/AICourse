"""Pinned configuration for Day29 M3.

Day21-Day28 are read-only.  No model is downloaded or executed at import time.
The Day28 page threshold is kept only for the historical parity test; the M3
guard uses explicit MiB thresholds so the value does not depend on the macOS
page size.
"""

from __future__ import annotations

from pathlib import Path
from types import MappingProxyType

from models import ModelSpec

PROJECT_ROOT = Path(__file__).resolve().parent
REPO_ROOT = PROJECT_ROOT.parent

# Read-only upstream projects.
DAY21_ROOT = REPO_ROOT / "gemini-task21"
DAY21_DB = DAY21_ROOT / "data" / "indexes.db"
DAY22_DATASET = REPO_ROOT / "gemini-task22" / "dataset.json"
DAY24_TRAPS = REPO_ROOT / "gemini-task24" / "datasets" / "trap_questions.json"
DAY27_ROOT = REPO_ROOT / "gemini-task27"
DAY27_MODEL = (
    DAY27_ROOT
    / "models"
    / "qwen2.5-0.5b"
    / "qwen2.5-0.5b-instruct-q4_k_m.gguf"
)
DAY28_ROOT = REPO_ROOT / "gemini-task28"
DAY28_RETRIEVAL_RUN_ID = "m2_20261210T093957Z"
DAY28_RETRIEVAL = (
    DAY28_ROOT / "results" / DAY28_RETRIEVAL_RUN_ID / "retrieval.json"
)
DAY28_TOKEN_ACCOUNTING = (
    DAY28_ROOT / "results" / DAY28_RETRIEVAL_RUN_ID / "token_accounting.json"
)

READ_ONLY_ROOTS = tuple(
    REPO_ROOT / f"gemini-task{day}" for day in range(21, 29)
)

# llama.cpp b13044, verified in Day27.
RUNTIME_BUILD = "b13044"
RUNTIME_COMMIT = "d9fdc03b8f4b7848a272fe296297f2e7c38ff630"
RUNTIME_DIR = REPO_ROOT / "gemini-task26" / "runtime" / "llama-b13044-bin-macos-x64"
LLAMA_CLI = RUNTIME_DIR / "llama-cli"
LLAMA_TOKENIZE = RUNTIME_DIR / "llama-tokenize"
LLAMA_CLI_SHA256 = (
    "66c7f7e380e4c197664512812544ef645255550fe0d053cb568acaadf990f9cc"
)
LLAMA_TOKENIZE_SHA256 = (
    "1df3bd475272f1bb7395ff103616f989fb66346f4a33c1bf39ff32d94799c9ea"
)

# Pinned model provenance.  Published LFS OIDs are SHA-256 digests of the files.
QWEN_REVISION = "9217f5db79a29953eb74d5343926648285ec7e67"
SMOLLM_REVISION = "391ed11137586e383b1be0fab9acf01d282c2e11"

MODELS_DIR = PROJECT_ROOT / "models"
RESULTS_DIR = PROJECT_ROOT / "results"
MANIFEST_PATH = PROJECT_ROOT / "model_manifest.json"

MODEL_SPECS = (
    ModelSpec(
        key="qwen2.5-0.5b-instruct-q4_k_m",
        label="Qwen2.5-0.5B-Instruct Q4_K_M (baseline)",
        repo="Qwen/Qwen2.5-0.5B-Instruct-GGUF",
        revision=QWEN_REVISION,
        filename="qwen2.5-0.5b-instruct-q4_k_m.gguf",
        expected_size=491_400_032,
        expected_sha256=(
            "74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db"
        ),
        expected_file_type=15,
        expected_architecture="qwen2",
        local_path=DAY27_MODEL,
        provenance="day27-existing",
    ),
    ModelSpec(
        key="qwen2.5-0.5b-instruct-q8_0",
        label="Qwen2.5-0.5B-Instruct Q8_0",
        repo="Qwen/Qwen2.5-0.5B-Instruct-GGUF",
        revision=QWEN_REVISION,
        filename="qwen2.5-0.5b-instruct-q8_0.gguf",
        expected_size=675_710_816,
        expected_sha256=(
            "ca59ca7f13d0e15a8cfa77bd17e65d24f6844b554a7b6c12e07a5f89ff76844e"
        ),
        expected_file_type=7,
        expected_architecture="qwen2",
        local_path=MODELS_DIR / "qwen2.5-0.5b" / "qwen2.5-0.5b-instruct-q8_0.gguf",
        provenance="downloaded",
    ),
    ModelSpec(
        key="smollm2-360m-instruct-q4_k_m",
        label="SmolLM2-360M-Instruct Q4_K_M (Unsloth)",
        repo="unsloth/SmolLM2-360M-Instruct-GGUF",
        revision=SMOLLM_REVISION,
        filename="SmolLM2-360M-Instruct-Q4_K_M.gguf",
        expected_size=270_590_560,
        expected_sha256=(
            "16c7f1667fea34bacad196a57b548effcb37614db4ab5677a20c8c7b823b9e63"
        ),
        expected_file_type=15,
        expected_architecture="llama",
        local_path=(
            MODELS_DIR / "smollm2-360m" / "SmolLM2-360M-Instruct-Q4_K_M.gguf"
        ),
        provenance="downloaded",
    ),
)
MODEL_SPECS_BY_KEY = MappingProxyType({spec.key: spec for spec in MODEL_SPECS})

# Day28 parity only.  The M3 guard must not use this page-based value.
GUARD_MIN_FREE_PAGES = 8192

# M3 guard policy.  The 1536/512 MiB reserves are provisional heuristics, not a
# proof of safety; they are measured on <=0.5B models and must be calibrated.
GUARD_START_RESERVE_MIB = 1536.0
GUARD_RUNTIME_FLOOR_MIB = 512.0
GUARD_MAX_SWAP_GROWTH_MB = 512.0
# Legacy Day28 runtime value, kept for the parity test.
GUARD_MIN_SWAP_FREE_MB = 128.0
GUARD_MIN_SWAP_FREE_START_MB = 512.0
GUARD_MIN_SWAP_FREE_RUNTIME_MB = 128.0
GUARD_START_PRESSURE_LEVEL = 1
GUARD_CRITICAL_PRESSURE_LEVEL = 2
GUARD_SAMPLE_INTERVAL_S = 0.5

# M2 preflight: required free disk is derived from the approved artifacts plus
# a fixed 2 GiB working margin.  This is not a memory-guard threshold.
DISK_SAFETY_BYTES = 2 * 1024**3
REQUIRED_DISK_BYTES = sum(spec.expected_size for spec in MODEL_SPECS) + DISK_SAFETY_BYTES

# Planned M3 matrix (not executed in M2).
CONTEXTS = (1024, 2048)
PROMPT_IDS = ("P1", "P2")
TOP_K = 5
MAX_OUTPUT_TOKENS = 192
TEMPERATURE = 0.0
TOP_P = 1.0
SEED = 42
THREADS = 2
BATCH_SIZE = 64
GENERATION_TIMEOUT_S = 120.0
EXPECTED_QUESTIONS = 10
EXPECTED_MATRIX_CONFIGS = 12
PLANNED_RUNS = EXPECTED_MATRIX_CONFIGS * EXPECTED_QUESTIONS

# M2 is preparation only.  Generation is enabled exclusively in M3 after a
# separate approval.
ALLOW_MODEL_RUNS = False

# Pinned read-only Day28 facts used for evidence.
EXPECTED_DB_SHA256 = (
    "2e91857f8e24f8404f35f350b5fc10ec99e1d5b57155d7864129d37e9a60d656"
)


def ensure_writable(path: str | Path) -> Path:
    """Only paths inside this project may be written; Day21-Day28 stay read-only."""

    resolved = Path(path).expanduser().resolve()
    project = PROJECT_ROOT.resolve()
    try:
        resolved.relative_to(project)
    except ValueError as exc:
        raise PermissionError(
            f"refusing to write outside {project}: {resolved}"
        ) from exc
    for root in READ_ONLY_ROOTS:
        try:
            resolved.relative_to(root.resolve())
        except ValueError:
            continue
        raise PermissionError(f"refusing to write into read-only Day project: {resolved}")
    return resolved


def relative_to_repo(path: str | Path) -> str:
    try:
        return str(Path(path).resolve().relative_to(REPO_ROOT.resolve()))
    except ValueError:
        return str(Path(path).resolve())


def project_rel(path: str | Path) -> str:
    return str(Path(path).resolve().relative_to(PROJECT_ROOT.resolve()))


def is_pinned(revision: str) -> bool:
    return (
        len(revision) == 40
        and all(char in "0123456789abcdef" for char in revision)
        and revision not in {"main", "latest", "master", "head"}
    )


__all__ = [
    "ALLOW_MODEL_RUNS",
    "DAY21_DB",
    "DAY22_DATASET",
    "DAY24_TRAPS",
    "DAY27_MODEL",
    "DAY28_RETRIEVAL",
    "MODEL_SPECS",
    "MODEL_SPECS_BY_KEY",
    "MANIFEST_PATH",
    "PROJECT_ROOT",
    "REPO_ROOT",
]
