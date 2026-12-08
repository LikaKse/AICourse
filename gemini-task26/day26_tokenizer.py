"""Строгая привязка tokenizer к модели и фактический подсчёт токенов.

Модуль не скачивает tokenizer и не запускает модель. Он вызывает
llama.cpp-совместимый tokenizer по нативному контракту:

    <llama-tokenize> -m <model.gguf> -f <prompt> --ids

Ожидается ровно один bracket-list ID в stdout (например ``[1, 2, 3]``);
количество токенов равно длине списка. Пустой список, лишние строки,
некорректный формат, ненулевой exit code и timeout являются ошибкой.
Ручной ``--prompt-tokens`` не принимается как доказательство длины prompt.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import signal
import stat
import subprocess
import threading
import time
from pathlib import Path
from types import MappingProxyType
from typing import Any, Callable, Sequence

TOKENIZER_SCHEMA_VERSION = "day26-tokenizer-v2"
MAX_TOKENIZER_STDOUT_BYTES = 8 * 1024 * 1024
MAX_TOKENIZER_TOKENS = 10_000_000
# Independent trust anchor, pinned after a separate explicit approval and a
# fresh on-disk SHA-256 check of the extracted llama-tokenize binary.  A manifest
# cannot establish trust merely by containing the SHA-256 of the same binary.
# NOTE: this anchor does not close the hash-check -> exec TOCTOU (TOK-02).
TRUSTED_TOKENIZER_BINARY_SHA256: str | None = (
    "1df3bd475272f1bb7395ff103616f989fb66346f4a33c1bf39ff32d94799c9ea"
)
TOKENIZER_ENV = MappingProxyType(
    {
        "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
        "LANG": "C",
        "LC_ALL": "C",
        "TZ": "UTC",
    }
)


class TokenizerError(RuntimeError):
    """Tokenizer отсутствует, несовместим или не подтвердил токены."""


def sha256_file(path: str | Path, *, chunk_size: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        while True:
            chunk = handle.read(chunk_size)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def load_manifest(path: str | Path) -> dict[str, Any]:
    manifest_path = Path(path)
    if not manifest_path.is_file():
        raise TokenizerError(f"tokenizer_manifest_missing:{manifest_path}")
    try:
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    except UnicodeDecodeError as exc:
        raise TokenizerError("tokenizer_manifest_invalid_utf8") from exc
    except (OSError, json.JSONDecodeError) as exc:
        raise TokenizerError("tokenizer_manifest_invalid_json") from exc
    if not isinstance(payload, dict):
        raise TokenizerError("tokenizer_manifest_not_object")
    return payload


def _binary_trust_errors(
    binary: Path,
    *,
    trusted_binary_sha256: str,
) -> list[str]:
    errors: list[str] = []
    if (
        not isinstance(trusted_binary_sha256, str)
        or len(trusted_binary_sha256) != 64
        or any(char not in "0123456789abcdef" for char in trusted_binary_sha256)
    ):
        return ["tokenizer_trust_anchor_missing"]
    try:
        info = os.lstat(binary)
    except OSError:
        return ["tokenizer_binary_missing"]
    if not stat.S_ISREG(info.st_mode):
        return ["tokenizer_binary_not_regular"]
    if binary.is_symlink():
        return ["tokenizer_binary_symlink"]
    if info.st_uid != os.geteuid():
        errors.append("tokenizer_binary_owner")
    if info.st_mode & 0o022:
        errors.append("tokenizer_binary_permissions")
    actual = sha256_file(binary)
    if actual != trusted_binary_sha256:
        errors.append("tokenizer_binary_not_trusted")
    return errors


def manifest_errors(
    manifest: dict[str, Any],
    *,
    model_cfg: dict[str, Any],
    model_file_hashes: Sequence[str],
    tokenizer_binary: str | Path,
    trusted_binary_sha256: str | None,
) -> list[str]:
    """Проверить, что manifest связывает tokenizer с моделью и revision."""
    errors: list[str] = []
    if manifest.get("schema_version") != TOKENIZER_SCHEMA_VERSION:
        errors.append("schema_version")
    if manifest.get("model_id") != model_cfg.get("model_id"):
        errors.append("model_id")
    if manifest.get("model_revision") != model_cfg.get("revision"):
        errors.append("model_revision")
    declared_hashes = manifest.get("model_file_sha256")
    if isinstance(declared_hashes, str):
        declared_hashes = [declared_hashes]
    if not isinstance(declared_hashes, list) or list(declared_hashes) != list(
        model_file_hashes
    ):
        errors.append("model_file_sha256")
    if not isinstance(manifest.get("tokenizer_name"), str) or not manifest[
        "tokenizer_name"
    ].strip():
        errors.append("tokenizer_name")
    if not isinstance(manifest.get("tokenizer_version"), str) or not manifest[
        "tokenizer_version"
    ].strip():
        errors.append("tokenizer_version")
    binary = Path(tokenizer_binary)
    declared_binary_hash = manifest.get("tokenizer_binary_sha256")
    if not isinstance(declared_binary_hash, str):
        errors.append("tokenizer_binary_sha256_missing")
    elif trusted_binary_sha256 is not None and declared_binary_hash != trusted_binary_sha256:
        errors.append("tokenizer_binary_manifest_not_trusted")
    errors.extend(
        _binary_trust_errors(
            binary,
            trusted_binary_sha256=trusted_binary_sha256 or "",
        )
    )
    return errors


def verify_manifest(
    manifest_path: str | Path,
    *,
    model_cfg: dict[str, Any],
    model_file_hashes: Sequence[str],
    tokenizer_binary: str | Path,
) -> dict[str, Any]:
    manifest = load_manifest(manifest_path)
    errors = manifest_errors(
        manifest,
        model_cfg=model_cfg,
        model_file_hashes=model_file_hashes,
        tokenizer_binary=tokenizer_binary,
        trusted_binary_sha256=TRUSTED_TOKENIZER_BINARY_SHA256,
    )
    if errors:
        raise TokenizerError("tokenizer_manifest_mismatch:" + ",".join(errors))
    return manifest


def _parse_token_ids(stdout: Any) -> list[int]:
    """Parse llama-tokenize --ids bracket-list output strictly."""
    if isinstance(stdout, bytes):
        try:
            text = stdout.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise TokenizerError("tokenizer_output_not_utf8") from exc
    elif isinstance(stdout, str):
        text = stdout
    else:
        raise TokenizerError("tokenizer_output_not_text")
    if len(text.encode("utf-8")) > MAX_TOKENIZER_STDOUT_BYTES:
        raise TokenizerError("tokenizer_output_too_large")
    text = text.strip()
    if not text:
        raise TokenizerError("tokenizer_output_empty")
    lines = text.splitlines()
    if len(lines) != 1:
        raise TokenizerError("tokenizer_output_extra_lines")
    line = lines[0].strip()
    if not (line.startswith("[") and line.endswith("]")):
        raise TokenizerError("tokenizer_output_not_bracket_list")
    body = line[1:-1].strip()
    if not body:
        raise TokenizerError("tokenizer_empty_token_ids")
    ids: list[int] = []
    for part in body.split(","):
        token = part.strip()
        if not token or not token.isdigit():
            raise TokenizerError("tokenizer_token_ids_invalid")
        value = int(token)
        if value < 0:
            raise TokenizerError("tokenizer_token_ids_invalid")
        ids.append(value)
    if not ids:
        raise TokenizerError("tokenizer_empty_token_ids")
    if len(ids) > MAX_TOKENIZER_TOKENS:
        raise TokenizerError("tokenizer_too_many_tokens")
    return ids


def _bounded_reader(
    pipe: Any,
    *,
    limit: int,
    sink: bytearray,
    name: str,
    exceeded: threading.Event,
    lock: threading.Lock,
    failures: dict[str, str],
) -> None:
    total = 0
    try:
        while True:
            chunk = pipe.read(65536)
            if not chunk:
                break
            total += len(chunk)
            if total > limit:
                with lock:
                    failures[name] = "limit"
                exceeded.set()
                break
            sink.extend(chunk)
    except Exception as exc:  # noqa: BLE001 - propagated as controlled error
        with lock:
            failures[name] = f"{type(exc).__name__}:{exc}"
    finally:
        try:
            pipe.close()
        except Exception:
            pass


def _terminate_process(proc: Any) -> None:
    if isinstance(proc, subprocess.Popen):
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (AttributeError, OSError, ProcessLookupError):
            try:
                proc.kill()
            except Exception:
                pass
    else:
        try:
            proc.kill()
        except Exception:
            pass
    try:
        proc.wait(timeout=2)
    except Exception:
        pass


def _run_bounded_tokenizer(
    command: Sequence[str],
    *,
    popen: Callable[..., Any],
    timeout: float,
) -> tuple[int, bytes, bytes]:
    proc = popen(
        list(command),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
        env=dict(TOKENIZER_ENV),
    )
    stdout = bytearray()
    stderr = bytearray()
    exceeded = threading.Event()
    lock = threading.Lock()
    failures: dict[str, str] = {}
    threads = [
        threading.Thread(
            target=_bounded_reader,
            args=(proc.stdout,),
            kwargs={
                "limit": MAX_TOKENIZER_STDOUT_BYTES,
                "sink": stdout,
                "name": "stdout",
                "exceeded": exceeded,
                "lock": lock,
                "failures": failures,
            },
            daemon=True,
        ),
        threading.Thread(
            target=_bounded_reader,
            args=(proc.stderr,),
            kwargs={
                "limit": MAX_TOKENIZER_STDOUT_BYTES,
                "sink": stderr,
                "name": "stderr",
                "exceeded": exceeded,
                "lock": lock,
                "failures": failures,
            },
            daemon=True,
        ),
    ]
    for thread in threads:
        thread.start()
    deadline = time.monotonic() + max(0.0, timeout)
    timed_out = False
    while proc.poll() is None:
        if exceeded.wait(timeout=0.05):
            break
        if time.monotonic() >= deadline:
            timed_out = True
            break
    if exceeded.is_set() or timed_out:
        _terminate_process(proc)
    else:
        try:
            proc.wait(timeout=max(0.0, deadline - time.monotonic()) or 0.001)
        except subprocess.TimeoutExpired:
            timed_out = True
            _terminate_process(proc)
        except Exception:
            _terminate_process(proc)
    for thread in threads:
        thread.join(timeout=2)
    for thread in threads:
        if thread.is_alive():
            try:
                thread.join(timeout=0.1)
            except Exception:
                pass
    if timed_out:
        raise TokenizerError("tokenizer_timeout")
    if exceeded.is_set():
        with lock:
            if failures.get("stdout") == "limit":
                raise TokenizerError("tokenizer_output_too_large")
            if failures.get("stderr") == "limit":
                raise TokenizerError("tokenizer_stderr_too_large")
        raise TokenizerError("tokenizer_output_too_large")
    with lock:
        for name, failure in failures.items():
            if failure != "limit":
                raise TokenizerError(
                    f"tokenizer_{name}_read_failed:{failure}"
                )
    return proc.returncode, bytes(stdout), bytes(stderr)


def count_prompt_tokens(
    *,
    tokenizer_binary: str | Path,
    model_file: str | Path,
    prompt_file: str | Path,
    trusted_binary_sha256: str | None,
    expected_model_sha256: str,
    popen: Callable[..., Any] = subprocess.Popen,
    timeout: float = 120.0,
) -> int:
    """Run llama-tokenize --ids with bounded stdout/stderr streaming."""
    binary = Path(tokenizer_binary)
    model = Path(model_file)
    prompt = Path(prompt_file)
    trust_errors = _binary_trust_errors(
        binary,
        trusted_binary_sha256=trusted_binary_sha256 or "",
    )
    if trust_errors:
        raise TokenizerError("tokenizer_untrusted:" + ",".join(trust_errors))
    if (
        not isinstance(expected_model_sha256, str)
        or len(expected_model_sha256) != 64
        or any(
            char not in "0123456789abcdef"
            for char in expected_model_sha256
        )
    ):
        raise TokenizerError("tokenizer_model_anchor_missing")
    try:
        binary_before = os.lstat(binary)
        model_before = os.lstat(model)
        prompt_info = os.lstat(prompt)
    except OSError as exc:
        raise TokenizerError("tokenizer_input_missing") from exc
    if not stat.S_ISREG(model_before.st_mode) or model.is_symlink():
        raise TokenizerError("tokenizer_model_not_regular")
    if not stat.S_ISREG(prompt_info.st_mode) or prompt.is_symlink():
        raise TokenizerError("tokenizer_prompt_not_regular")
    if sha256_file(model) != expected_model_sha256:
        raise TokenizerError("tokenizer_model_not_trusted")
    command = [
        str(binary),
        "-m",
        str(model),
        "-f",
        str(prompt),
        "--ids",
    ]
    try:
        returncode, stdout_bytes, stderr_bytes = _run_bounded_tokenizer(
            command,
            popen=popen,
            timeout=timeout,
        )
    except TokenizerError:
        raise
    except (OSError, ValueError) as exc:
        raise TokenizerError("tokenizer_execution_failed") from exc
    try:
        stdout = stdout_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise TokenizerError("tokenizer_output_not_utf8") from exc
    stderr = stderr_bytes.decode("utf-8", errors="replace")
    try:
        binary_after = os.lstat(binary)
        model_after = os.lstat(model)
    except OSError as exc:
        raise TokenizerError("tokenizer_changed_during_execution") from exc
    if (
        binary_after.st_dev,
        binary_after.st_ino,
        binary_after.st_size,
        binary_after.st_mtime_ns,
    ) != (
        binary_before.st_dev,
        binary_before.st_ino,
        binary_before.st_size,
        binary_before.st_mtime_ns,
    ):
        raise TokenizerError("tokenizer_changed_during_execution")
    if (
        model_after.st_dev,
        model_after.st_ino,
        model_after.st_size,
        model_after.st_mtime_ns,
    ) != (
        model_before.st_dev,
        model_before.st_ino,
        model_before.st_size,
        model_before.st_mtime_ns,
    ):
        raise TokenizerError("tokenizer_model_changed_during_execution")
    if sha256_file(binary) != trusted_binary_sha256:
        raise TokenizerError("tokenizer_changed_during_execution")
    if returncode != 0:
        detail = stderr.strip().splitlines()[:1]
        suffix = f":{detail[0]}" if detail else ""
        raise TokenizerError(f"tokenizer_exit_{returncode}{suffix}")
    return len(_parse_token_ids(stdout))
