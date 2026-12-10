"""Offline fixtures for Day29 tests.

Builds tiny valid GGUF files so tests never need the real models.
"""

from __future__ import annotations

import hashlib
import struct
from pathlib import Path

import models

CHATML_TEMPLATE = (
    "{% if messages[0]['role'] == 'system' %}"
    "{% for message in messages %}"
    "<|im_start|>{{ message['role'] }}\n{{ message['content'] }}<|im_end|>\n"
    "{% endfor %}{% endif %}"
)


def _s(value: str) -> bytes:
    raw = value.encode("utf-8")
    return struct.pack("<Q", len(raw)) + raw


def _kv_str(key: str, value: str) -> bytes:
    return _s(key) + struct.pack("<I", 8) + _s(value)


def _kv_u32(key: str, value: int) -> bytes:
    return _s(key) + struct.pack("<I", 4) + struct.pack("<I", value)


def _kv_bool(key: str, value: bool) -> bytes:
    return _s(key) + struct.pack("<I", 7) + (b"\x01" if value else b"\x00")


def _kv_array_str(key: str, values: list[str]) -> bytes:
    return (
        _s(key)
        + struct.pack("<I", 9)
        + struct.pack("<I", 8)
        + struct.pack("<Q", len(values))
        + b"".join(_s(item) for item in values)
    )


def build_gguf(
    path: Path,
    *,
    architecture: str = "qwen2",
    name: str = "fixture-model",
    file_type: int = 15,
    chat_template: str | None = CHATML_TEMPLATE,
    vocab: tuple[str, ...] = ("hello", "world"),
    context_length: int = 2048,
    embedding_length: int = 64,
    block_count: int = 2,
    tensor_types: tuple[int, ...] = (0,),
) -> Path:
    tensors = []
    for index, tensor_type in enumerate(tensor_types):
        tensors.append(
            _s(f"blk.{index}.weight")
            + struct.pack("<I", 2)
            + struct.pack("<Q", 2)
            + struct.pack("<Q", 3)
            + struct.pack("<I", tensor_type)
            + struct.pack("<Q", 0)
        )

    metadata = [
        _kv_str("general.architecture", architecture),
        _kv_str("general.name", name),
        _kv_u32("general.file_type", file_type),
        _kv_u32(f"{architecture}.context_length", context_length),
        _kv_u32(f"{architecture}.embedding_length", embedding_length),
        _kv_u32(f"{architecture}.block_count", block_count),
        _kv_str("tokenizer.ggml.model", "gpt2"),
        _kv_array_str("tokenizer.ggml.tokens", list(vocab)),
        _kv_u32("tokenizer.ggml.bos_token_id", 1),
        _kv_u32("tokenizer.ggml.eos_token_id", 2),
        _kv_u32("tokenizer.ggml.padding_token_id", 0),
        _kv_bool("tokenizer.ggml.add_bos_token", False),
        _kv_bool("tokenizer.ggml.add_eos_token", False),
    ]
    if chat_template is not None:
        metadata.append(_kv_str("tokenizer.chat_template", chat_template))

    header = (
        b"GGUF"
        + struct.pack("<I", 3)
        + struct.pack("<Q", len(tensors))
        + struct.pack("<Q", len(metadata))
    )
    body = header + b"".join(metadata) + b"".join(tensors)
    padding = (-len(body)) % 32
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body + b"\x00" * padding + b"\x00" * 64)
    return path


def make_spec(
    path: Path,
    *,
    expected_size: int | None = None,
    expected_sha256: str | None = None,
    file_type: int = 15,
    architecture: str = "qwen2",
    revision: str = "a" * 40,
    filename: str = "fixture.gguf",
    repo: str = "test/fixture",
    provenance: str = "downloaded",
) -> models.ModelSpec:
    actual_size = path.stat().st_size if path.exists() else 0
    actual_sha = (
        hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else "0" * 64
    )
    if expected_size is None:
        expected_size = actual_size if path.exists() else 1
    if expected_sha256 is None:
        expected_sha256 = actual_sha if path.exists() else "0" * 64
    return models.ModelSpec(
        key="fixture",
        label="fixture",
        repo=repo,
        revision=revision,
        filename=filename,
        expected_size=expected_size,
        expected_sha256=expected_sha256,
        expected_file_type=file_type,
        expected_architecture=architecture,
        local_path=path,
        provenance=provenance,
    )
