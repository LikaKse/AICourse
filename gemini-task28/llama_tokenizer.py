"""Реальный подсчёт токенов через llama-tokenize.

M2 разрешает только tokenizer: модель не загружается в память и generation
не запускается. Каждый вызов — отдельный процесс `llama-tokenize -m -f --ids`.
"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
from pathlib import Path

import settings
from task21_reader import sha256_file


class TokenizerError(RuntimeError):
    """Tokenizer отсутствует, не совпал по SHA или вернул плохой вывод."""


TOKENIZER_ENV = {
    "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
    "LANG": "C",
    "LC_ALL": "C",
    "TZ": "UTC",
    "HOME": str(Path.home()),
}


def parse_ids_output(stdout: str) -> list[int]:
    raw = (stdout or "").strip()
    if not raw:
        raise TokenizerError("llama-tokenize returned empty stdout")
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise TokenizerError(f"llama-tokenize output is not JSON: {exc}") from exc
    if not isinstance(payload, list) or not payload:
        raise TokenizerError("llama-tokenize output must be a non-empty list")
    if any(not isinstance(item, int) for item in payload):
        raise TokenizerError("llama-tokenize IDs must be integers")
    return payload


class LlamaTokenizer:
    """Строгий tokenizer-контракт M2 с кэшем по тексту."""

    def __init__(
        self,
        *,
        model_path: str | Path = settings.TASK27_MODEL,
        tokenizer_path: str | Path = settings.LLAMA_TOKENIZE,
        expected_model_sha256: str = settings.TASK27_MODEL_SHA256,
        expected_tokenizer_sha256: str = settings.LLAMA_TOKENIZE_SHA256,
        work_dir: str | Path,
        timeout: float = settings.M2_TOKENIZER_TIMEOUT,
    ) -> None:
        self.model_path = Path(model_path)
        self.tokenizer_path = Path(tokenizer_path)
        self.expected_model_sha256 = expected_model_sha256
        self.expected_tokenizer_sha256 = expected_tokenizer_sha256
        self.work_dir = Path(work_dir)
        self.timeout = timeout
        self._cache: dict[str, int] = {}
        self.calls = 0
        if not self.model_path.is_file():
            raise TokenizerError(f"model not found: {self.model_path}")
        if not self.tokenizer_path.is_file():
            raise TokenizerError(f"tokenizer not found: {self.tokenizer_path}")
        actual_model = sha256_file(self.model_path)
        if actual_model != self.expected_model_sha256:
            raise TokenizerError(
                f"model SHA mismatch: {actual_model} != {self.expected_model_sha256}"
            )
        actual_tokenizer = sha256_file(self.tokenizer_path)
        if actual_tokenizer != self.expected_tokenizer_sha256:
            raise TokenizerError(
                "tokenizer SHA mismatch: "
                f"{actual_tokenizer} != {self.expected_tokenizer_sha256}"
            )
        self.work_dir.mkdir(parents=True, exist_ok=True)

    def count(self, text: str) -> int:
        if text in self._cache:
            return self._cache[text]
        self.calls += 1
        handle = tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=self.work_dir,
            prefix="prompt-",
            suffix=".txt",
            delete=False,
        )
        path = Path(handle.name)
        try:
            handle.write(text)
            handle.flush()
            handle.close()
            proc = subprocess.run(
                [
                    str(self.tokenizer_path),
                    "-m",
                    str(self.model_path),
                    "-f",
                    str(path),
                    "--ids",
                ],
                capture_output=True,
                text=True,
                timeout=self.timeout,
                env=dict(TOKENIZER_ENV),
                check=False,
            )
            if proc.returncode != 0:
                raise TokenizerError(
                    f"llama-tokenize exit={proc.returncode}: "
                    f"{proc.stderr.strip()[-500:]}"
                )
            ids = parse_ids_output(proc.stdout)
            self._cache[text] = len(ids)
            return len(ids)
        except subprocess.TimeoutExpired as exc:
            raise TokenizerError(
                f"llama-tokenize timeout after {self.timeout:.1f}s"
            ) from exc
        finally:
            try:
                handle.close()
            except Exception:
                pass
            path.unlink(missing_ok=True)
