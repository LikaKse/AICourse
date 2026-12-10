"""Static GGUF metadata reader for Day29 M2.

The reader parses only the GGUF header, metadata key/value pairs and tensor
infos.  Tensor data is never read, no mmap is created and no model runtime is
started.  Large metadata arrays (``tokenizer.ggml.tokens`` and merges) are
skipped in place, so memory usage stays small.
"""

from __future__ import annotations

import hashlib
import struct
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import BinaryIO

MAGIC = b"GGUF"
SUPPORTED_VERSIONS = (2, 3)

T_UINT8 = 0
T_INT8 = 1
T_UINT16 = 2
T_INT16 = 3
T_UINT32 = 4
T_INT32 = 5
T_FLOAT32 = 6
T_BOOL = 7
T_STRING = 8
T_ARRAY = 9
T_UINT64 = 10
T_INT64 = 11
T_FLOAT64 = 12

_SCALAR = {
    T_UINT8: ("<B", 1),
    T_INT8: ("<b", 1),
    T_UINT16: ("<H", 2),
    T_INT16: ("<h", 2),
    T_UINT32: ("<I", 4),
    T_INT32: ("<i", 4),
    T_FLOAT32: ("<f", 4),
    T_BOOL: ("<B", 1),
    T_UINT64: ("<Q", 8),
    T_INT64: ("<q", 8),
    T_FLOAT64: ("<d", 8),
}

FILE_TYPES = {
    0: "ALL_F32",
    1: "MOSTLY_F16",
    2: "MOSTLY_Q4_0",
    3: "MOSTLY_Q4_1",
    4: "MOSTLY_Q4_1_SOME_F16",
    7: "MOSTLY_Q8_0",
    8: "MOSTLY_Q5_0",
    9: "MOSTLY_Q5_1",
    10: "MOSTLY_Q2_K",
    11: "MOSTLY_Q3_K_S",
    12: "MOSTLY_Q3_K_M",
    13: "MOSTLY_Q3_K_L",
    14: "MOSTLY_Q4_K_S",
    15: "MOSTLY_Q4_K_M",
    16: "MOSTLY_Q5_K_S",
    17: "MOSTLY_Q5_K_M",
    18: "MOSTLY_Q6_K",
    19: "MOSTLY_IQ2_XXS",
    20: "MOSTLY_IQ2_XS",
    21: "MOSTLY_IQ3_XXS",
    22: "MOSTLY_IQ1_S",
    23: "MOSTLY_IQ4_NL",
    24: "MOSTLY_IQ3_S",
    25: "MOSTLY_IQ2_S",
    26: "MOSTLY_IQ4_XS",
    27: "MOSTLY_IQ1_M",
}

TENSOR_TYPES = {
    0: "F32",
    1: "F16",
    2: "Q4_0",
    3: "Q4_1",
    6: "Q5_0",
    7: "Q5_1",
    8: "Q8_0",
    9: "Q8_1",
    10: "Q2_K",
    11: "Q3_K",
    12: "Q4_K",
    13: "Q5_K",
    14: "Q6_K",
    15: "Q8_K",
    16: "IQ2_XXS",
    17: "IQ2_XS",
    18: "IQ3_XXS",
    19: "IQ1_S",
    20: "IQ4_NL",
    21: "IQ3_S",
    22: "IQ2_S",
    23: "IQ4_XS",
    24: "I8",
    25: "I16",
    26: "I32",
    27: "I64",
    28: "F64",
    29: "IQ1_M",
    30: "BF16",
}

MAX_STRING_BYTES = 64 * 1024 * 1024


class GgufError(RuntimeError):
    """Raised when the file is not a supported, well-formed GGUF."""


@dataclass(frozen=True)
class GgufInfo:
    path: Path
    file_size: int
    version: int
    tensor_count: int
    metadata_count: int
    architecture: str | None
    name: str | None
    file_type: int | None
    quantization: str | None
    parameter_count: int
    context_length: int | None
    embedding_length: int | None
    block_count: int | None
    tokenizer_model: str | None
    vocab_size: int | None
    bos_token_id: int | None
    eos_token_id: int | None
    padding_token_id: int | None
    add_bos_token: bool | None
    add_eos_token: bool | None
    chat_template: str | None
    chat_template_sha256: str | None
    size_label: str | None
    reported_parameter_count: int | None
    special_tokens: dict[str, int]
    bos_token: str | None
    eos_token: str | None
    padding_token: str | None
    tensor_types: dict[str, int] = field(default_factory=dict)
    data_offset: int = 0

    def to_dict(self) -> dict:
        return {
            "version": self.version,
            "tensor_count": self.tensor_count,
            "metadata_count": self.metadata_count,
            "architecture": self.architecture,
            "name": self.name,
            "file_type": self.file_type,
            "quantization": self.quantization,
            "parameter_count": self.parameter_count,
            "general_parameter_count": self.reported_parameter_count,
            "size_label": self.size_label,
            "context_length": self.context_length,
            "embedding_length": self.embedding_length,
            "block_count": self.block_count,
            "tokenizer_model": self.tokenizer_model,
            "vocab_size": self.vocab_size,
            "bos_token_id": self.bos_token_id,
            "eos_token_id": self.eos_token_id,
            "padding_token_id": self.padding_token_id,
            "bos_token": self.bos_token,
            "eos_token": self.eos_token,
            "padding_token": self.padding_token,
            "special_tokens": dict(sorted(self.special_tokens.items())),
            "add_bos_token": self.add_bos_token,
            "add_eos_token": self.add_eos_token,
            "chat_template_present": self.chat_template is not None,
            "chat_template_sha256": self.chat_template_sha256,
            "chat_template_excerpt": (
                self.chat_template[:500] if self.chat_template else None
            ),
            "chat_template_chatml_markers": chatml_markers(self.chat_template),
            "tensor_types": dict(sorted(self.tensor_types.items())),
            "data_offset": self.data_offset,
        }


def chatml_markers(template: str | None) -> dict:
    if not template:
        return {"im_start": False, "im_end": False, "system_role": False}
    return {
        "im_start": "<|im_start|>" in template,
        "im_end": "<|im_end|>" in template,
        "system_role": "system" in template,
    }


def _read_exact(fp: BinaryIO, size: int) -> bytes:
    data = fp.read(size)
    if len(data) != size:
        raise GgufError(f"unexpected end of file: wanted {size} bytes, got {len(data)}")
    return data


def _u32(fp: BinaryIO) -> int:
    return struct.unpack("<I", _read_exact(fp, 4))[0]


def _u64(fp: BinaryIO) -> int:
    return struct.unpack("<Q", _read_exact(fp, 8))[0]


def _read_string(fp: BinaryIO) -> str:
    size = _u64(fp)
    if size > MAX_STRING_BYTES:
        raise GgufError(f"string metadata value is too large: {size} bytes")
    return _read_exact(fp, size).decode("utf-8", errors="replace")


def _skip_string(fp: BinaryIO) -> None:
    size = _u64(fp)
    fp.seek(size, 1)


def _skip_array(fp: BinaryIO, element_type: int, count: int) -> None:
    if count < 0:
        raise GgufError("negative array length")
    if element_type == T_STRING:
        for _ in range(count):
            _skip_string(fp)
        return
    if element_type not in _SCALAR:
        raise GgufError(f"unsupported array element type: {element_type}")
    fp.seek(_SCALAR[element_type][1] * count, 1)


def _read_value(fp: BinaryIO, value_type: int):
    if value_type == T_STRING:
        return _read_string(fp)
    if value_type == T_ARRAY:
        element_type = _u32(fp)
        count = _u64(fp)
        _skip_array(fp, element_type, count)
        return {"__array__": True, "element_type": element_type, "count": count}
    if value_type not in _SCALAR:
        raise GgufError(f"unsupported metadata value type: {value_type}")
    fmt, size = _SCALAR[value_type]
    return struct.unpack(fmt, _read_exact(fp, size))[0]


def _as_int(value) -> int | None:
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    return None


def _as_bool(value) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return bool(value)
    return None


def read_gguf(path: str | Path) -> GgufInfo:
    """Parse GGUF header/metadata/tensor infos without touching tensor data."""

    path = Path(path)
    file_size = path.stat().st_size
    with path.open("rb") as fp:
        if _read_exact(fp, 4) != MAGIC:
            raise GgufError("not a GGUF file: bad magic")
        version = _u32(fp)
        if version not in SUPPORTED_VERSIONS:
            raise GgufError(f"unsupported GGUF version: {version}")
        tensor_count = _u64(fp)
        metadata_count = _u64(fp)

        kv: dict[str, object] = {}
        special_tokens: dict[str, int] = {}
        for _ in range(metadata_count):
            key = _read_string(fp)
            value_type = _u32(fp)
            if key == "tokenizer.ggml.tokens" and value_type == T_ARRAY:
                element_type = _u32(fp)
                count = _u64(fp)
                if element_type != T_STRING:
                    raise GgufError("tokenizer.ggml.tokens must be an array of strings")
                for index in range(count):
                    token = _read_string(fp)
                    if token.startswith("<|") and token.endswith("|>"):
                        special_tokens[token] = index
                kv[key] = {
                    "__array__": True,
                    "element_type": element_type,
                    "count": count,
                }
            else:
                kv[key] = _read_value(fp, value_type)

        tensors: list[tuple[str, tuple[int, ...], int]] = []
        tensor_types: Counter[str] = Counter()
        parameter_count = 0
        for _ in range(tensor_count):
            name = _read_string(fp)
            n_dims = _u32(fp)
            if n_dims > 8:
                raise GgufError(f"tensor {name!r} has too many dimensions: {n_dims}")
            dims = tuple(_u64(fp) for _ in range(n_dims))
            tensor_type = _u32(fp)
            _offset = _u64(fp)
            elements = 1
            for dim in dims:
                elements *= dim
            parameter_count += elements
            tensor_types[TENSOR_TYPES.get(tensor_type, f"TYPE_{tensor_type}")] += 1

        alignment = _as_int(kv.get("general.alignment")) or 32
        if alignment <= 0:
            alignment = 32
        position = fp.tell()
        data_offset = position + (-position) % alignment

    architecture = kv.get("general.architecture")
    architecture = architecture if isinstance(architecture, str) else None
    name = kv.get("general.name")
    name = name if isinstance(name, str) else None
    file_type = _as_int(kv.get("general.file_type"))
    template = kv.get("tokenizer.chat_template")
    template = template if isinstance(template, str) else None
    tokens = kv.get("tokenizer.ggml.tokens")
    vocab_size = tokens["count"] if isinstance(tokens, dict) else None

    context_key = f"{architecture}.context_length" if architecture else None

    def _meta_int(key: str | None) -> int | None:
        if not key:
            return None
        return _as_int(kv.get(key))

    token_by_id = {index: token for token, index in special_tokens.items()}
    bos_id = _meta_int("tokenizer.ggml.bos_token_id")
    eos_id = _meta_int("tokenizer.ggml.eos_token_id")
    padding_id = _meta_int("tokenizer.ggml.padding_token_id")
    size_label = kv.get("general.size_label")
    size_label = size_label if isinstance(size_label, str) else None

    return GgufInfo(
        path=path,
        file_size=file_size,
        version=version,
        tensor_count=tensor_count,
        metadata_count=metadata_count,
        architecture=architecture,
        name=name,
        file_type=file_type,
        quantization=FILE_TYPES.get(file_type) if file_type is not None else None,
        parameter_count=parameter_count,
        context_length=_meta_int(context_key),
        embedding_length=_meta_int(f"{architecture}.embedding_length" if architecture else None),
        block_count=_meta_int(f"{architecture}.block_count" if architecture else None),
        tokenizer_model=kv.get("tokenizer.ggml.model") if isinstance(
            kv.get("tokenizer.ggml.model"), str
        ) else None,
        vocab_size=vocab_size,
        bos_token_id=bos_id,
        eos_token_id=eos_id,
        padding_token_id=padding_id,
        add_bos_token=_as_bool(kv.get("tokenizer.ggml.add_bos_token")),
        add_eos_token=_as_bool(kv.get("tokenizer.ggml.add_eos_token")),
        chat_template=template,
        chat_template_sha256=(
            hashlib.sha256(template.encode("utf-8")).hexdigest() if template else None
        ),
        size_label=size_label,
        reported_parameter_count=_meta_int("general.parameter_count"),
        special_tokens=special_tokens,
        bos_token=token_by_id.get(bos_id) if bos_id is not None else None,
        eos_token=token_by_id.get(eos_id) if eos_id is not None else None,
        padding_token=token_by_id.get(padding_id) if padding_id is not None else None,
        tensor_types=dict(tensor_types),
        data_offset=data_offset,
    )
