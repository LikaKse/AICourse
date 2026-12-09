"""Fixed configuration for the Day 27 local-LLM CLI.

The runtime paths point read-only at the verified Day 26 llama.cpp build.  The
model is a locally verified GGUF stored under this project's ``models/`` tree;
nothing is copied or downloaded at runtime.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType

PROJECT_ROOT = Path(__file__).resolve().parent
DAY26_ROOT = PROJECT_ROOT.parent / "gemini-task26"

MODEL_PATH = (
    PROJECT_ROOT
    / "models"
    / "qwen2.5-0.5b"
    / "qwen2.5-0.5b-instruct-q4_k_m.gguf"
)
RUNTIME_DIR = DAY26_ROOT / "runtime" / "llama-b13044-bin-macos-x64"
LLAMA_CLI_PATH = RUNTIME_DIR / "llama-cli"
TOKENIZER_PATH = RUNTIME_DIR / "llama-tokenize"

MODEL_SHA256 = "74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db"
LLAMA_CLI_SHA256 = (
    "66c7f7e380e4c197664512812544ef645255550fe0d053cb568acaadf990f9cc"
)
TOKENIZER_SHA256 = (
    "1df3bd475272f1bb7395ff103616f989fb66346f4a33c1bf39ff32d94799c9ea"
)

MODEL_SIZE_BYTES = 491_400_032
EXPECTED_ARCH = "x86_64"

DEFAULT_CONTEXT_SIZE = 2048
ALLOWED_CONTEXT_SIZES = (1024, 2048)
DEFAULT_MAX_TOKENS = 128
MAX_OUTPUT_TOKENS = 320
DEFAULT_THREADS = 4
MAX_THREADS = 4
DEFAULT_BATCH_SIZE = 64
MAX_BATCH_SIZE = 128
DEFAULT_SEED = 42
DEFAULT_TEMPERATURE = 0.0
DEFAULT_TOP_P = 1.0
DEFAULT_TIMEOUT = 120.0
MAX_TIMEOUT = 180.0

MAX_PROMPT_BYTES = 1 * 1024 * 1024
MAX_STDOUT_BYTES = 8 * 1024 * 1024
MAX_STDERR_BYTES = 8 * 1024 * 1024

# Minimal environment for the child process.  No caller PATH or Python vars.
LLAMA_ENV = MappingProxyType(
    {
        "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
        "LANG": "C",
        "LC_ALL": "C",
        "TZ": "UTC",
        "HOME": str(Path.home()),
    }
)


@dataclass(frozen=True)
class AppPaths:
    """Paths and expected hashes used by preflight."""

    model: Path = MODEL_PATH
    llama_cli: Path = LLAMA_CLI_PATH
    tokenizer: Path = TOKENIZER_PATH
    model_sha256: str = MODEL_SHA256
    llama_cli_sha256: str = LLAMA_CLI_SHA256
    tokenizer_sha256: str = TOKENIZER_SHA256
    model_size_bytes: int = MODEL_SIZE_BYTES
    expected_arch: str = EXPECTED_ARCH


DEFAULT_PATHS = AppPaths()
