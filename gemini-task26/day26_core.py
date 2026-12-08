"""Pure Day26 safety, metrics, gates, schema and append-only result helpers.

No LLM, runtime, network or external dependency is used here.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import math
import os
import stat
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

VALID_STATUS = ("completed", "aborted", "NOT RUN")
VALID_EXPERIMENT_STATUS = (
    "success",
    "failed_limit_exceeded",
    "failed_aborted",
    "failed_rss_unconfirmed",
    "not_run",
)
VALID_EXPERIMENT_TYPES = ("cli", "bench", "server", "server_lifecycle")
VALID_RSS_SCOPES = (
    "cli_process",
    "server_operational",
    "server_single_request_lifecycle",
    "not_applicable",
)
VALID_B3_STATUS = ("restored", "not_restored", "unavailable")

A_RSS_LIMIT_BYTES = 4 * 1024**3
B_RSS_LIMIT_BYTES = 9 * 1024**3
B_8192_PREVIOUS_RSS_LIMIT_BYTES = 8 * 1024**3
B2_TO_B1_MAX_SWAP_MB = 512.0
RUN_SWAP_GROWTH_LIMIT_MB = 512.0
MIN_FREE_SWAP_MB = 512.0
B3_MAX_ABS_SWAP_MB = 256.0
B3_POST_STOP_GROWTH_LIMIT_MB = 64.0
MAX_TTFT_MS = 30000.0
MAX_PRE_FILL_MS = 30000.0
MAX_UNRESPONSIVE_SECONDS = 120.0
MAX_SPEED_DROP_RATIO = 0.50
OUTPUT_TOKEN_TOLERANCE = 0.05
COMPARISON_SWAP_DRIFT_MB = 256.0
FLOAT_TOLERANCE = 1e-6

CONTEXT_SEQUENCE = (512, 1024, 2048, 4096, 8192)

A_CONTEXT_RUNS = {
    "a_ctx_512": 512,
    "a_ctx_1024": 1024,
    "a_ctx_2048": 2048,
    "a_ctx_4096": 4096,
    "a_ctx_8192": 8192,
}
B_CONTEXT_RUNS = {
    "b_ctx_2048": 2048,
    "b_ctx_4096": 4096,
    "b_ctx_8192": 8192,
}

MANDATORY_A_RUNS = (
    "a_cold_short",
    "a_warm_short",
    "a_medium",
    "a_long",
    "a_ctx_512",
    "a_ctx_1024",
    "a_ctx_2048",
    "a_ctx_4096",
)
B_REQUIRED_RUNS = ("b_ctx_2048", "b_ctx_4096")

EXPECTED_MODEL_A_ID = "qwen2.5-1.5b-q4_k_m"
EXPECTED_MODEL_B_ID = "qwen2.5-7b-q4_k_m"
EXPECTED_MODEL_A_REVISION = "dd26da440ef0330c47919d1ecae0966d24022222"
EXPECTED_MODEL_B_REVISION = "293ca9a10157b0e5fc5cb32af8b636a88bede891"
EXPECTED_MODEL_A_SHA256 = (
    "6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e"
)
EXPECTED_MODEL_B_SHA256 = (
    "dfce12e3862a5283ccfb88221b48480e58745165de856439950d0f22590580db;"
    "539cf93f78e887edea1c04e2d7d8cdaca9d01dae9c9025bcb8accbe29df3d72a"
)

EXPECTED_MODEL_SPECS = {
    "A": {
        "model_id": EXPECTED_MODEL_A_ID,
        "revision": EXPECTED_MODEL_A_REVISION,
        "sha256": EXPECTED_MODEL_A_SHA256,
        "rss_limit": A_RSS_LIMIT_BYTES,
    },
    "B": {
        "model_id": EXPECTED_MODEL_B_ID,
        "revision": EXPECTED_MODEL_B_REVISION,
        "sha256": EXPECTED_MODEL_B_SHA256,
        "rss_limit": B_RSS_LIMIT_BYTES,
    },
}

EXPECTED_MODEL_FILE_SPECS = {
    "A": (
        {
            "name": "qwen2.5-1.5b-instruct-q4_k_m.gguf",
            "size_bytes": 1117320736,
            "sha256": "6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e",
        },
    ),
    "B": (
        {
            "name": "qwen2.5-7b-instruct-q4_k_m-00001-of-00002.gguf",
            "size_bytes": 3993201344,
            "sha256": "dfce12e3862a5283ccfb88221b48480e58745165de856439950d0f22590580db",
        },
        {
            "name": "qwen2.5-7b-instruct-q4_k_m-00002-of-00002.gguf",
            "size_bytes": 689872288,
            "sha256": "539cf93f78e887edea1c04e2d7d8cdaca9d01dae9c9025bcb8accbe29df3d72a",
        },
    ),
}

A_ALLOWED_RUNS = tuple(MANDATORY_A_RUNS) + ("a_ctx_8192",)
B_ALLOWED_RUNS = tuple(B_REQUIRED_RUNS) + ("b_ctx_8192",)
ALLOWED_RUN_IDS = tuple(A_ALLOWED_RUNS) + tuple(B_ALLOWED_RUNS)

# These are trusted constants, not values read from mutable result files.
# The hashes are SHA-256 of the bundled prompt files.  A caller cannot change
# the expected prompt merely by editing a manifest or a result row.
PROMPT_SHA256 = {
    "short": "cd7957a4c6478160a3a35e9962d1aa692d8eaae2d55741be7d9754a0d83d3364",
    "medium": "624e5cbf2f4472c79c66de898a56260200780c72561625c57635bcc771335dcc",
    "long": "8d6f9b82ec86d6b9530e129ce9f6c2c488ec0e50dc064dfc2048d5bdd580fba8",
}
CONTEXT_SWEEP_PROMPT_SHA256 = PROMPT_SHA256["medium"]
EXPECTED_MODEL_QUANTIZATION = "Q4_K_M"
EXPECTED_RUNTIME_PROVENANCE = {
    "runtime_name": "llama.cpp",
    "runtime_version": "b13044",
    "runtime_build": "llama-b13044-bin-macos-x64",
    "runtime_commit": "d9fdc03b8f4b7848a272fe196297f2e7c38ff630",
}

# Each allowed run ID has exactly one trusted semantic identity.  A row is not
# valid merely because all of its fields have the right Python type.
RUN_SPECS: dict[str, dict[str, Any]] = {}
for _run_id in ("a_cold_short", "a_warm_short"):
    RUN_SPECS[_run_id] = {
        "role": "A",
        "run_kind": "short",
        "prompt_id": "short",
        "prompt_sha256": PROMPT_SHA256["short"],
        "context_size": 4096,
    }
RUN_SPECS["a_medium"] = {
    "role": "A",
    "run_kind": "medium",
    "prompt_id": "medium",
    "prompt_sha256": PROMPT_SHA256["medium"],
    "context_size": 4096,
}
RUN_SPECS["a_long"] = {
    "role": "A",
    "run_kind": "long",
    "prompt_id": "long",
    "prompt_sha256": PROMPT_SHA256["long"],
    "context_size": 4096,
}
for _run_id, _context in A_CONTEXT_RUNS.items():
    RUN_SPECS[_run_id] = {
        "role": "A",
        "run_kind": "context",
        "prompt_id": "context_sweep",
        "prompt_sha256": CONTEXT_SWEEP_PROMPT_SHA256,
        "context_size": _context,
    }
for _run_id, _context in B_CONTEXT_RUNS.items():
    RUN_SPECS[_run_id] = {
        "role": "B",
        "run_kind": "context",
        "prompt_id": "context_sweep",
        "prompt_sha256": CONTEXT_SWEEP_PROMPT_SHA256,
        "context_size": _context,
    }
for _run_id, _spec in RUN_SPECS.items():
    _spec["model_id"] = EXPECTED_MODEL_SPECS[_spec["role"]]["model_id"]
    _spec["model_revision"] = EXPECTED_MODEL_SPECS[_spec["role"]]["revision"]
    _spec["model_file_sha256"] = EXPECTED_MODEL_SPECS[_spec["role"]]["sha256"]
    _spec["model_quantization"] = EXPECTED_MODEL_QUANTIZATION
    _spec["experiment_type"] = "cli"
    _spec["model_files"] = [dict(item) for item in EXPECTED_MODEL_FILE_SPECS[_spec["role"]]]
    _spec.update(EXPECTED_RUNTIME_PROVENANCE)
if set(RUN_SPECS) != set(ALLOWED_RUN_IDS):
    raise RuntimeError("RUN_SPECS does not match allowed run IDs")

RESULT_FIELDS = (
    "run_id",
    "experiment_type",
    "run_kind",
    "status",
    "experiment_status",
    "stop_reason",
    "requires_reboot",
    "next_runs_blocked_reason",
    "model_id",
    "model_revision",
    "model_file_sha256",
    "model_files",
    "model_quantization",
    "runtime_name",
    "runtime_version",
    "runtime_build",
    "runtime_commit",
    "prompt_id",
    "prompt_sha256",
    "context_size",
    "prompt_tokens_actual",
    "output_tokens_target",
    "output_tokens_actual",
    "reserve_tokens",
    "context_overflow_risk",
    "threads",
    "batch_size",
    "seed",
    "temperature",
    "top_p",
    "load_time_s",
    "cli_prompt_eval_ms",
    "server_ttft_ms",
    "prompt_eval_time_s",
    "prompt_tokens_per_sec",
    "generation_time_s",
    "generation_tokens_per_sec",
    "total_time_s",
    "rss_peak_bytes",
    "rss_peak_source",
    "rss_scope",
    "server_rss_operational_bytes",
    "server_process_rss_peak_bytes",
    "operational_rss_limit_exceeded",
    "limit_exceeded",
    "b1_boot_id",
    "b2_boot_id",
    "b3_boot_id",
    "b1_id",
    "b2_id",
    "b3_id",
    "b2_run_id",
    "b3_run_id",
    "b1_timestamp",
    "b2_timestamp",
    "run_started_at",
    "run_finished_at",
    "b3_timestamp",
    "b1_swap_used_mb",
    "b2_swap_used_mb",
    "b3_swap_used_mb",
    "b2_swap_delta_mb",
    "b3_swap_delta_mb",
    "b3_swap_abs_delta_mb",
    "swap_free_mb",
    "memory_pressure",
    "thermal_state",
    "thermal_throttled",
    "b3_status",
    "b3_restored",
    "llm_processes_remaining",
    "comparison_valid",
    "comparison_reason",
    "notes",
)


def _spec(
    types: tuple[str, ...],
    *,
    nullable: bool = True,
    enum: tuple[Any, ...] | None = None,
    minimum: float | None = None,
    maximum: float | None = None,
    items: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "types": types,
        "nullable": nullable,
        "enum": enum,
        "minimum": minimum,
        "maximum": maximum,
        "items": items,
    }


FIELD_SPECS: dict[str, dict[str, Any]] = {}


def _add(name: str, **kwargs: Any) -> None:
    if name not in RESULT_FIELDS:
        raise RuntimeError(f"field spec for unknown field: {name}")
    FIELD_SPECS[name] = _spec(**kwargs)


for _name in ("run_id", "experiment_type", "status", "experiment_status"):
    _add(_name, types=("string",), nullable=False)
for _name in (
    "run_kind",
    "stop_reason",
    "next_runs_blocked_reason",
    "model_id",
    "model_revision",
    "model_file_sha256",
    "model_quantization",
    "runtime_name",
    "runtime_version",
    "runtime_build",
    "runtime_commit",
    "prompt_id",
    "prompt_sha256",
    "rss_peak_source",
    "rss_scope",
    "b1_boot_id",
    "b2_boot_id",
    "b3_boot_id",
    "b1_id",
    "b2_id",
    "b3_id",
    "b2_run_id",
    "b3_run_id",
    "b1_timestamp",
    "b2_timestamp",
    "run_started_at",
    "run_finished_at",
    "b3_timestamp",
    "memory_pressure",
    "thermal_state",
    "b3_status",
    "comparison_reason",
    "notes",
):
    _add(_name, types=("string",), nullable=True)
_add("status", types=("string",), nullable=False, enum=VALID_STATUS)
_add("experiment_status", types=("string",), nullable=False, enum=VALID_EXPERIMENT_STATUS)
_add("experiment_type", types=("string",), nullable=False, enum=VALID_EXPERIMENT_TYPES)
_add("rss_scope", types=("string",), nullable=True, enum=VALID_RSS_SCOPES)
_add("rss_peak_source", types=("string",), nullable=True, enum=("time -l",))
_add("b3_status", types=("string",), nullable=True, enum=VALID_B3_STATUS)
_add(
    "memory_pressure",
    types=("string",),
    nullable=True,
    enum=("normal", "warning", "critical", "ok", "green", "fair", "unavailable"),
)
_add(
    "thermal_state",
    types=("string",),
    nullable=True,
    enum=("normal", "throttled", "unavailable"),
)
_add("model_files", types=("array",), nullable=True, items={
    "type": "object",
    "additionalProperties": False,
    "required": ["name", "size_bytes", "sha256"],
    "properties": {
        "name": {"type": "string", "minLength": 1},
        "size_bytes": {"type": "integer", "minimum": 1},
        "sha256": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
    },
})
for _name in ("requires_reboot", "context_overflow_risk", "comparison_valid"):
    _add(_name, types=("boolean",), nullable=False)
for _name in (
    "operational_rss_limit_exceeded",
    "limit_exceeded",
    "thermal_throttled",
    "b3_restored",
):
    _add(_name, types=("boolean",), nullable=True)
for _name, _minimum in (
    ("context_size", 1),
    ("prompt_tokens_actual", 1),
    ("output_tokens_target", 1),
    ("output_tokens_actual", 0),
    ("reserve_tokens", 0),
    ("threads", 1),
    ("batch_size", 1),
    ("rss_peak_bytes", 1),
    ("server_rss_operational_bytes", 0),
    ("server_process_rss_peak_bytes", 0),
    ("llm_processes_remaining", 0),
):
    _add(_name, types=("integer",), nullable=True, minimum=_minimum)
_add("seed", types=("integer",), nullable=True)
for _name, _minimum, _maximum in (
    ("temperature", 0, None),
    ("top_p", 0, 1),
    ("load_time_s", 0, None),
    ("cli_prompt_eval_ms", 0, None),
    ("server_ttft_ms", 0, None),
    ("prompt_eval_time_s", 0, None),
    ("prompt_tokens_per_sec", 0, None),
    ("generation_time_s", 0, None),
    ("generation_tokens_per_sec", 0, None),
    ("total_time_s", 0, None),
    ("b1_swap_used_mb", 0, None),
    ("b2_swap_used_mb", 0, None),
    ("b3_swap_used_mb", 0, None),
    ("b2_swap_delta_mb", None, None),
    ("b3_swap_delta_mb", None, None),
    ("b3_swap_abs_delta_mb", 0, None),
    ("swap_free_mb", 0, None),
):
    _add(_name, types=("number",), nullable=True, minimum=_minimum, maximum=_maximum)

if set(FIELD_SPECS) != set(RESULT_FIELDS):
    _missing = set(RESULT_FIELDS) - set(FIELD_SPECS)
    _extra = set(FIELD_SPECS) - set(RESULT_FIELDS)
    raise RuntimeError(f"FIELD_SPECS mismatch: missing={_missing} extra={_extra}")


def build_json_schema() -> dict[str, Any]:
    """Build the strict JSON Schema stored in config/measurement_schema.json."""
    properties: dict[str, Any] = {}
    for name in RESULT_FIELDS:
        spec = FIELD_SPECS[name]
        types = list(spec["types"])
        if spec["nullable"]:
            types.append("null")
        entry: dict[str, Any] = {}
        if len(types) == 1:
            entry["type"] = types[0]
        else:
            entry["type"] = types
        if spec["enum"] is not None:
            enum = list(spec["enum"])
            if spec["nullable"] and None not in enum:
                enum.append(None)
            entry["enum"] = enum
        if spec["minimum"] is not None:
            entry["minimum"] = spec["minimum"]
        if spec["maximum"] is not None:
            entry["maximum"] = spec["maximum"]
        if name == "model_files":
            entry["items"] = spec["items"]
        if name == "run_id":
            entry["minLength"] = 1
        if name == "b1_id":
            entry["pattern"] = "^b1_[A-Za-z0-9_.:-]+$"
        if name == "prompt_sha256":
            entry["pattern"] = "^[0-9a-f]{64}$"
        properties[name] = entry
    rules: list[dict[str, Any]] = [
        {
            "if": {
                "properties": {"status": {"enum": ["completed", "aborted"]}},
                "required": ["status"],
            },
            "then": {
                "properties": {
                    "run_id": {
                        "enum": list(A_ALLOWED_RUNS) + list(B_ALLOWED_RUNS)
                    }
                }
            },
        }
    ]
    for run_id in ALLOWED_RUN_IDS:
        spec = RUN_SPECS[run_id]
        expected_files = [dict(item) for item in spec["model_files"]]
        rules.append(
            {
                "if": {
                    "allOf": [
                        {
                            "properties": {"run_id": {"const": run_id}},
                            "required": ["run_id"],
                        },
                        {
                            "properties": {
                                "status": {"enum": ["completed", "aborted"]}
                            },
                            "required": ["status"],
                        },
                    ]
                },
                "then": {
                    "properties": {
                        "model_id": {"const": spec["model_id"]},
                        "model_revision": {"const": spec["model_revision"]},
                        "model_file_sha256": {"const": spec["model_file_sha256"]},
                        "model_files": {"const": expected_files},
                        "model_quantization": {"const": spec["model_quantization"]},
                        "experiment_type": {"const": "cli"},
                        "run_kind": {"const": spec["run_kind"]},
                        "context_size": {"const": spec["context_size"]},
                        "prompt_id": {"const": spec["prompt_id"]},
                        "prompt_sha256": {"const": spec["prompt_sha256"]},
                        "runtime_name": {"const": spec["runtime_name"]},
                        "runtime_version": {"const": spec["runtime_version"]},
                        "runtime_build": {"const": spec["runtime_build"]},
                        "runtime_commit": {"const": spec["runtime_commit"]},
                    }
                },
            }
        )
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": "day26-measurement-v4",
        "title": "Day26 result row",
        "type": "object",
        "additionalProperties": False,
        "required": list(RESULT_FIELDS),
        "properties": properties,
        "allOf": rules,
        "x-day26-null-policy": "missing and not-applicable values are null, never zero",
        "x-day26-cross-field-note": (
            "JSON Schema covers run_id, model identity, quantization, runtime "
            "provenance, context, prompt, run_kind and model_files. Python "
            "validate_result_row additionally checks status consistency, B3, "
            "comparison fields, timestamps, snapshot relationships, snapshot "
            "uniqueness, derived metrics and registry-independent run identity. "
            "Gate and summary apply the same Python validator plus cross-row "
            "Gate checks. JSON Schema alone does not enforce those additional "
            "invariants."
        ),
    }


@dataclass(frozen=True)
class GateResult:
    """Advisory gate report.

    Gate functions never accept a GateResult as proof.  Gate B and B8192
    recompute every prerequisite from the supplied raw rows.  Therefore
    forging this object cannot grant access to an experiment; it can only
    produce a misleading report.
    """

    gate: str
    passed: bool
    errors: Mapping[str, tuple[str, ...]]
    required_run_ids: tuple[str, ...]
    run_ids: tuple[str, ...]
    dataset_fingerprint: str
    boot_id: str | None
    prerequisite_run_id: str | None = None
    prerequisite_fingerprint: str | None = None

    def __getitem__(self, key: str) -> Any:
        if key == "errors":
            return {name: list(items) for name, items in self.errors.items()}
        return getattr(self, key)

    def to_dict(self) -> dict[str, Any]:
        return {
            "gate": self.gate,
            "passed": self.passed,
            "errors": {name: list(items) for name, items in self.errors.items()},
            "required_run_ids": list(self.required_run_ids),
            "run_ids": list(self.run_ids),
            "dataset_fingerprint": self.dataset_fingerprint,
            "boot_id": self.boot_id,
            "prerequisite_run_id": self.prerequisite_run_id,
            "prerequisite_fingerprint": self.prerequisite_fingerprint,
        }


def _gate(
    gate: str,
    errors: dict[str, list[str]],
    *,
    required_run_ids: tuple[str, ...],
    run_ids: tuple[str, ...],
    dataset_fingerprint: str,
    boot_id: str | None,
    prerequisite_run_id: str | None = None,
    prerequisite_fingerprint: str | None = None,
) -> GateResult:
    return GateResult(
        gate=gate,
        passed=not errors,
        errors={name: tuple(items) for name, items in errors.items()},
        required_run_ids=required_run_ids,
        run_ids=run_ids,
        dataset_fingerprint=dataset_fingerprint,
        boot_id=boot_id,
        prerequisite_run_id=prerequisite_run_id,
        prerequisite_fingerprint=prerequisite_fingerprint,
    )


def _canonical(value: Any) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def dataset_fingerprint(rows: list[dict[str, Any]]) -> str:
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise ValueError("dataset rows must be objects")
    run_ids = [row.get("run_id") for row in rows]
    if any(not isinstance(item, str) or not item for item in run_ids):
        raise ValueError("dataset row has no run_id")
    if len(set(run_ids)) != len(run_ids):
        raise ValueError("dataset has duplicate run_id")
    ordered = sorted(rows, key=lambda row: row["run_id"])
    return hashlib.sha256(_canonical(ordered).encode("utf-8")).hexdigest()


def row_fingerprint(row: dict[str, Any]) -> str:
    if not isinstance(row, dict):
        raise ValueError("row must be object")
    return hashlib.sha256(_canonical(row).encode("utf-8")).hexdigest()


def parse_utc_timestamp(value: Any) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("timestamp_missing")
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValueError("timestamp_invalid") from exc
    if parsed.tzinfo is None:
        raise ValueError("timestamp_naive")
    return parsed.astimezone(timezone.utc)


def empty_result() -> dict[str, Any]:
    result = {field: None for field in RESULT_FIELDS}
    result["model_files"] = []
    return result


def rate(tokens: int | None, duration_ms: float | None) -> float | None:
    if tokens is None or duration_ms is None:
        return None
    if tokens < 0 or duration_ms < 0:
        raise ValueError("tokens/duration cannot be negative")
    if duration_ms == 0:
        return None
    return round(tokens / (duration_ms / 1000.0), 6)


def compute_metrics(
    *,
    load_time_s: float | None,
    cli_prompt_eval_ms: float | None,
    server_ttft_ms: float | None,
    prompt_eval_time_s: float | None,
    prompt_tokens_actual: int | None,
    generation_time_s: float | None,
    generation_tokens_actual: int | None,
    total_time_s: float | None,
) -> dict[str, Any]:
    prompt_tps = None
    if prompt_tokens_actual is not None and prompt_eval_time_s is not None:
        prompt_tps = rate(prompt_tokens_actual, prompt_eval_time_s * 1000.0)
    generation_tps = None
    if generation_tokens_actual is not None and generation_time_s is not None:
        generation_tps = rate(generation_tokens_actual, generation_time_s * 1000.0)
    return {
        "load_time_s": load_time_s,
        "cli_prompt_eval_ms": cli_prompt_eval_ms,
        "server_ttft_ms": server_ttft_ms,
        "prompt_eval_time_s": prompt_eval_time_s,
        "prompt_tokens_per_sec": prompt_tps,
        "generation_time_s": generation_time_s,
        "generation_tokens_per_sec": generation_tps,
        "total_time_s": total_time_s,
    }


def check_context(
    *,
    prompt_tokens_actual: int,
    output_tokens_target: int,
    reserve_tokens: int,
    context_size: int,
) -> dict[str, Any]:
    values = {
        "prompt_tokens_actual": prompt_tokens_actual,
        "output_tokens_target": output_tokens_target,
        "reserve_tokens": reserve_tokens,
        "context_size": context_size,
    }
    if any(type(value) is not int for value in values.values()):
        raise ValueError("context parameters must be int, not bool/float/str")
    if prompt_tokens_actual <= 0:
        raise ValueError("prompt_tokens_actual must be positive")
    if output_tokens_target <= 0:
        raise ValueError("output_tokens_target must be positive")
    if reserve_tokens < 0:
        raise ValueError("reserve_tokens cannot be negative")
    if context_size <= 0:
        raise ValueError("context_size must be positive")
    fits = prompt_tokens_actual + output_tokens_target + reserve_tokens <= context_size
    return {
        "fits": fits,
        "context_overflow_risk": not fits,
        "status": None if fits else "NOT RUN",
        "experiment_status": None if fits else "not_run",
        "stop_reason": None if fits else "context_overflow_prevented",
        "requires_reboot": False if not fits else None,
    }


def make_context_overflow_result(**kwargs: Any) -> dict[str, Any]:
    experiment_type = kwargs.pop("experiment_type", "cli")
    check = check_context(**kwargs)
    if check["fits"]:
        raise ValueError("context fits; overflow result not applicable")
    result = empty_result()
    result.update(
        {
            "experiment_type": experiment_type,
            "status": "NOT RUN",
            "experiment_status": "not_run",
            "stop_reason": "context_overflow_prevented",
            "requires_reboot": False,
            "context_overflow_risk": True,
            "context_size": kwargs["context_size"],
            "prompt_tokens_actual": kwargs["prompt_tokens_actual"],
            "output_tokens_target": kwargs["output_tokens_target"],
            "reserve_tokens": kwargs["reserve_tokens"],
            "b2_id": None,
            "b3_id": None,
            "b3_status": None,
            "b3_restored": None,
            "comparison_valid": False,
            "comparison_reason": "not_run",
            "notes": "context_overflow_prevented",
        }
    )
    return result


def swap_metrics(
    *,
    b1_swap_used_mb: float,
    b2_swap_used_mb: float,
    b3_swap_used_mb: float,
) -> dict[str, float]:
    return {
        "b2_swap_delta_mb": round(b2_swap_used_mb - b1_swap_used_mb, 6),
        "b3_swap_delta_mb": round(b3_swap_used_mb - b2_swap_used_mb, 6),
        "b3_swap_abs_delta_mb": round(abs(b3_swap_used_mb - b2_swap_used_mb), 6),
    }


def _number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


def _nonnegative_number(value: Any) -> bool:
    return _number(value) and value >= 0


def _positive_int(value: Any) -> bool:
    return type(value) is int and value > 0


def _nonneg_int(value: Any) -> bool:
    return type(value) is int and value >= 0


def _nonempty_string(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def validate_run_id(run_id: Any) -> str:
    """Return a trusted run ID or raise ValueError (fail closed)."""
    if not isinstance(run_id, str) or run_id not in ALLOWED_RUN_IDS:
        raise ValueError(f"untrusted_run_id:{run_id!r}")
    return run_id


def _b1_id_valid(value: Any) -> bool:
    if not isinstance(value, str) or not value:
        return False
    if not value.startswith("b1_"):
        return False
    return all(
        ("a" <= char <= "z")
        or ("A" <= char <= "Z")
        or ("0" <= char <= "9")
        or char in "_.:-"
        for char in value
    )


def evaluate_b3(
    *,
    b2_swap_used_mb: float | None,
    b3_swap_used_mb: float | None,
    swap_free_mb: float | None,
    memory_pressure_ok: bool | None,
    memory_pressure_critical: bool | None,
    llm_processes_remaining: int | None,
    swap_growth_after_stop_mb: float | None,
    unavailable: bool = False,
) -> dict[str, Any]:
    if (
        unavailable
        or not _nonnegative_number(b2_swap_used_mb)
        or not _nonnegative_number(b3_swap_used_mb)
    ):
        return {
            "b3_status": "unavailable",
            "b3_restored": False,
            "b3_swap_delta_mb": None,
            "b3_swap_abs_delta_mb": None,
            "requires_reboot": True,
        }
    abs_delta = abs(b3_swap_used_mb - b2_swap_used_mb)
    restored = (
        abs_delta <= B3_MAX_ABS_SWAP_MB
        and _nonnegative_number(swap_free_mb)
        and swap_free_mb >= MIN_FREE_SWAP_MB
        and memory_pressure_ok is True
        and memory_pressure_critical is False
        and llm_processes_remaining == 0
        and _nonnegative_number(swap_growth_after_stop_mb)
        and swap_growth_after_stop_mb <= B3_POST_STOP_GROWTH_LIMIT_MB
    )
    return {
        "b3_status": "restored" if restored else "not_restored",
        "b3_restored": restored,
        "b3_swap_delta_mb": round(b3_swap_used_mb - b2_swap_used_mb, 6),
        "b3_swap_abs_delta_mb": round(abs_delta, 6),
        "requires_reboot": not restored,
    }


def _pressure_ok(value: Any) -> bool:
    return value in {"normal", "ok", "green", "fair"}


SUCCESS_REQUIRED_STRINGS = (
    "model_id",
    "model_revision",
    "model_file_sha256",
    "model_quantization",
    "runtime_name",
    "runtime_version",
    "runtime_build",
    "runtime_commit",
    "prompt_id",
    "prompt_sha256",
)

SUCCESS_REQUIRED_POSITIVE_INTS = (
    "context_size",
    "prompt_tokens_actual",
    "output_tokens_target",
    "output_tokens_actual",
    "threads",
    "batch_size",
)


def _success_field_errors(row: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    for name in SUCCESS_REQUIRED_STRINGS:
        if not _nonempty_string(row.get(name)):
            errors.append(f"missing_{name}")
    for name in SUCCESS_REQUIRED_POSITIVE_INTS:
        if not _positive_int(row.get(name)):
            errors.append(f"invalid_{name}")
    if not _nonneg_int(row.get("reserve_tokens")):
        errors.append("invalid_reserve_tokens")
    if type(row.get("seed")) is not int:
        errors.append("invalid_seed")
    temperature = row.get("temperature")
    if not _number(temperature) or temperature < 0:
        errors.append("invalid_temperature")
    top_p = row.get("top_p")
    if not _number(top_p) or top_p <= 0 or top_p > 1:
        errors.append("invalid_top_p")
    for name in (
        "load_time_s",
        "prompt_tokens_per_sec",
        "generation_tokens_per_sec",
        "total_time_s",
    ):
        value = row.get(name)
        if not _number(value) or value < 0:
            errors.append(f"invalid_{name}")
    for name in ("prompt_tokens_per_sec", "generation_tokens_per_sec", "total_time_s"):
        if _number(row.get(name)) and row[name] <= 0:
            errors.append(f"nonpositive_{name}")
    return errors


def temporal_metric_errors(row: dict[str, Any]) -> list[str]:
    kind = row.get("experiment_type")
    if kind == "cli":
        errors = []
        cli = row.get("cli_prompt_eval_ms")
        if not _number(cli) or cli < 0 or cli > MAX_PRE_FILL_MS:
            errors.append("cli_prompt_eval_ms")
        if row.get("server_ttft_ms") is not None:
            errors.append("server_ttft_must_be_null_for_cli")
        return errors
    if kind in {"server", "server_lifecycle"}:
        errors = []
        ttft = row.get("server_ttft_ms")
        if not _number(ttft) or ttft < 0 or ttft > MAX_TTFT_MS:
            errors.append("server_ttft_ms")
        if row.get("cli_prompt_eval_ms") is not None:
            errors.append("cli_prompt_eval_ms_must_be_null_for_server")
        return errors
    if kind == "bench":
        errors = []
        if row.get("server_ttft_ms") is not None or row.get("cli_prompt_eval_ms") is not None:
            errors.append("bench_timing_metrics_must_be_null")
        return errors
    return ["unknown_experiment_type"]


def _snapshot_errors(row: dict[str, Any], *, require_b3: bool = True) -> list[str]:
    errors: list[str] = []
    run_id = row.get("run_id")
    if not _nonempty_string(row.get("b1_id")):
        errors.append("missing_b1_id")
    if not _nonempty_string(row.get("b2_id")):
        errors.append("missing_b2_id")
    if row.get("b2_run_id") != run_id:
        errors.append("b2_run_id_mismatch")
    b2_present = _nonempty_string(row.get("b2_id"))
    b3_present = _nonempty_string(row.get("b3_id"))
    if b2_present and b3_present and row.get("b2_id") == row.get("b3_id"):
        errors.append("b2_equals_b3")
    if require_b3:
        if not b3_present:
            errors.append("missing_b3_id")
        if row.get("b3_run_id") != run_id:
            errors.append("b3_run_id_mismatch")
    elif b3_present and row.get("b3_run_id") != run_id:
        errors.append("b3_run_id_mismatch")

    b1_boot = row.get("b1_boot_id")
    b2_boot = row.get("b2_boot_id")
    b3_boot = row.get("b3_boot_id")
    if not b1_boot or not (b1_boot == b2_boot):
        errors.append("boot_id_mismatch")
    if require_b3 and b3_boot != b1_boot:
        errors.append("boot_id_mismatch")
    if b3_present and b3_boot != b1_boot:
        errors.append("boot_id_mismatch")

    timestamp_fields = ["b1_timestamp", "b2_timestamp", "run_started_at", "run_finished_at"]
    if require_b3 or b3_present:
        timestamp_fields.append("b3_timestamp")
    parsed: dict[str, datetime] = {}
    for field in timestamp_fields:
        try:
            parsed[field] = parse_utc_timestamp(row.get(field))
        except ValueError as exc:
            errors.append(f"invalid_{field}:{exc}")
    if not errors or all(field in parsed for field in timestamp_fields):
        if "b1_timestamp" in parsed and "b2_timestamp" in parsed:
            if parsed["b1_timestamp"] > parsed["b2_timestamp"]:
                errors.append("snapshot_order_b1_b2")
        if "b2_timestamp" in parsed and "run_started_at" in parsed:
            if parsed["b2_timestamp"] > parsed["run_started_at"]:
                errors.append("snapshot_order_b2_start")
        if "run_started_at" in parsed and "run_finished_at" in parsed:
            if parsed["run_started_at"] > parsed["run_finished_at"]:
                errors.append("snapshot_order_start_finish")
        if "run_finished_at" in parsed and "b3_timestamp" in parsed:
            if parsed["run_finished_at"] > parsed["b3_timestamp"]:
                errors.append("snapshot_order_finish_b3")
    return errors


def _snapshot_uniqueness_errors(rows: list[dict[str, Any]]) -> list[str]:
    errors: list[str] = []
    snapshot_ids: set[str] = set()
    for row in rows:
        if not isinstance(row, dict):
            errors.append("row_not_object")
            continue
        run_id = row.get("run_id")
        b2_id = row.get("b2_id")
        b3_id = row.get("b3_id")
        for kind, value in (("b2", b2_id), ("b3", b3_id)):
            if isinstance(value, str) and value:
                if value in snapshot_ids:
                    errors.append(f"duplicate_{kind}_id:{value}")
                snapshot_ids.add(value)
        if isinstance(b2_id, str) and b2_id and b2_id == b3_id:
            errors.append(f"b2_equals_b3:{run_id}")
    return errors


def _common_safety_errors(
    row: dict[str, Any],
    *,
    expected_model: dict[str, Any],
) -> list[str]:
    errors: list[str] = []
    if row.get("model_id") != expected_model["model_id"]:
        errors.append("wrong_model")
    if row.get("model_revision") != expected_model["revision"]:
        errors.append("wrong_model_revision")
    if row.get("model_file_sha256") != expected_model["sha256"]:
        errors.append("wrong_model_sha256")
    spec = RUN_SPECS.get(row.get("run_id"))
    if spec is None:
        errors.append("unexpected_run_id")
    else:
        for field in (
            "model_quantization",
            "run_kind",
            "context_size",
            "prompt_id",
            "prompt_sha256",
            "runtime_name",
            "runtime_version",
            "runtime_build",
            "runtime_commit",
        ):
            if row.get(field) != spec[field]:
                errors.append(f"provenance_mismatch:{field}")
    if row.get("experiment_type") != "cli":
        errors.append("experiment_type_not_cli")
    if row.get("status") != "completed":
        errors.append("status_not_completed")
    if row.get("experiment_status") != "success":
        errors.append("experiment_status_not_success")
    if row.get("stop_reason") is not None:
        errors.append("success_with_stop_reason")
    if row.get("requires_reboot") is not False:
        errors.append("success_with_requires_reboot")
    if row.get("next_runs_blocked_reason") is not None:
        errors.append("success_with_blocked_reason")
    errors.extend(_success_field_errors(row))
    if row.get("operational_rss_limit_exceeded") is not False:
        errors.append("operational_rss_limit_exceeded")
    if row.get("limit_exceeded") is not False:
        errors.append("limit_exceeded_not_false")
    if row.get("rss_scope") != "cli_process":
        errors.append("rss_scope_not_cli")
    if row.get("rss_peak_source") != "time -l":
        errors.append("rss_peak_source")
    peak = row.get("rss_peak_bytes")
    if type(peak) is not int or peak <= 0 or peak >= expected_model["rss_limit"]:
        errors.append("rss_limit")

    b1 = row.get("b1_swap_used_mb")
    b2 = row.get("b2_swap_used_mb")
    b3 = row.get("b3_swap_used_mb")
    if not all(_nonnegative_number(value) for value in (b1, b2, b3)):
        errors.append("missing_or_negative_raw_swap")
    else:
        expected_b2_delta = b2 - b1
        expected_b3_delta = b3 - b2
        expected_b3_abs = abs(expected_b3_delta)
        if not _number(row.get("b2_swap_delta_mb")) or abs(
            row["b2_swap_delta_mb"] - expected_b2_delta
        ) > FLOAT_TOLERANCE:
            errors.append("b2_swap_delta_mismatch")
        if not _number(row.get("b3_swap_delta_mb")) or abs(
            row["b3_swap_delta_mb"] - expected_b3_delta
        ) > FLOAT_TOLERANCE:
            errors.append("b3_swap_delta_mismatch")
        if not _number(row.get("b3_swap_abs_delta_mb")) or abs(
            row["b3_swap_abs_delta_mb"] - expected_b3_abs
        ) > FLOAT_TOLERANCE:
            errors.append("b3_swap_abs_mismatch")
        if expected_b2_delta > B2_TO_B1_MAX_SWAP_MB:
            errors.append("b2_swap_delta")
        if expected_b3_abs > B3_MAX_ABS_SWAP_MB:
            errors.append("b3_swap_delta")
    free = row.get("swap_free_mb")
    if not _nonnegative_number(free) or free < MIN_FREE_SWAP_MB:
        errors.append("swap_free")
    if row.get("b3_status") != "restored" or row.get("b3_restored") is not True:
        errors.append("b3_not_restored")
    if row.get("context_overflow_risk") is not False:
        errors.append("context_overflow_risk")
    if not _pressure_ok(row.get("memory_pressure")):
        errors.append("memory_pressure")
    if row.get("thermal_throttled") is not False:
        errors.append("thermal_throttled")
    if row.get("llm_processes_remaining") != 0:
        errors.append("llm_processes_remaining")
    errors.extend(temporal_metric_errors(row))
    return errors


def _common_boot(rows: list[dict[str, Any]], errors: dict[str, list[str]]) -> str | None:
    boots = {row.get("b1_boot_id") for row in rows}
    if len(boots) != 1 or None in boots or "" in boots:
        errors.setdefault("dataset", []).append("cross_row_boot_mismatch")
        return None
    b1_ids = {row.get("b1_id") for row in rows}
    if len(b1_ids) != 1 or None in b1_ids or not all(_b1_id_valid(item) for item in b1_ids):
        errors.setdefault("dataset", []).append("cross_row_b1_id_mismatch")
        return None
    return next(iter(boots))


def _add_errors(
    errors: dict[str, list[str]],
    label: str,
    items: list[str],
) -> None:
    if items:
        errors.setdefault(label, []).extend(items)


def _index_required(
    rows: Any,
    required: tuple[str, ...],
    errors: dict[str, list[str]],
    *,
    label: str,
) -> dict[str, dict[str, Any]]:
    if not isinstance(rows, list):
        errors[label] = ["rows_not_list"]
        return {}
    index: dict[str, dict[str, Any]] = {}
    for row in rows:
        if not isinstance(row, dict):
            errors.setdefault(label, []).append("row_not_object")
            continue
        run_id = row.get("run_id")
        if not _nonempty_string(run_id):
            errors.setdefault(label, []).append("missing_run_id")
            continue
        if run_id in index:
            errors.setdefault(label, []).append(f"duplicate_run_id:{run_id}")
            continue
        index[run_id] = row
    for run_id in required:
        if run_id not in index:
            errors.setdefault(label, []).append(f"missing_run:{run_id}")
    for run_id in index:
        if run_id not in required:
            errors.setdefault(label, []).append(f"unexpected_run:{run_id}")
    if len(index) != len(required):
        errors.setdefault(label, []).append("required_run_set_mismatch")
    return index


def _fingerprint_or_error(
    rows: list[dict[str, Any]],
    errors: dict[str, list[str]],
) -> str:
    try:
        return dataset_fingerprint(rows)
    except ValueError as exc:
        errors.setdefault("dataset", []).append(f"fingerprint_error:{exc}")
        return hashlib.sha256(b"invalid-dataset").hexdigest()


def _full_row_problems(
    row: dict[str, Any],
    *,
    expected_model: dict[str, Any],
    registry_rows: list[dict[str, Any]] | None,
    verify_publication: bool,
) -> list[str]:
    """Full validator plus Gate-specific safety and registry checks."""
    problems = validate_result_row(row)
    problems += _common_safety_errors(row, expected_model=expected_model)
    problems += _snapshot_errors(row)
    problems += registry_binding_errors(
        registry_rows, row, verify_publication=verify_publication
    )
    return problems


def _gate_a(
    rows: list[dict[str, Any]],
    *,
    registry_rows: list[dict[str, Any]] | None = None,
    verify_publication: bool = False,
) -> GateResult:
    errors: dict[str, list[str]] = {}
    index = _index_required(rows, MANDATORY_A_RUNS, errors, label="dataset")
    _add_errors(
        errors,
        "dataset",
        _snapshot_uniqueness_errors(list(index.values())),
    )
    for run_id in MANDATORY_A_RUNS:
        row = index.get(run_id)
        if row is None:
            continue
        problems = _full_row_problems(
            row,
            expected_model=EXPECTED_MODEL_SPECS["A"],
            registry_rows=registry_rows,
            verify_publication=verify_publication,
        )
        if problems:
            errors[run_id] = problems
    boot_id = _common_boot(list(index.values()), errors)
    fingerprint = _fingerprint_or_error(list(index.values()), errors)
    return _gate(
        "A",
        errors,
        required_run_ids=MANDATORY_A_RUNS,
        run_ids=MANDATORY_A_RUNS,
        dataset_fingerprint=fingerprint,
        boot_id=boot_id,
    )


def _gate_a8192(
    a_rows: list[dict[str, Any]],
    a8192_row: dict[str, Any] | None,
    *,
    registry_rows: list[dict[str, Any]] | None = None,
    verify_publication: bool = False,
) -> GateResult:
    errors: dict[str, list[str]] = {}
    a_gate = _gate_a(a_rows, registry_rows=registry_rows, verify_publication=verify_publication)
    if not a_gate.passed:
        errors["gate_a"] = ["gate_a_failed"]
    index = _index_required(a_rows, MANDATORY_A_RUNS, errors, label="dataset")
    _add_errors(
        errors,
        "dataset",
        _snapshot_uniqueness_errors(list(index.values())),
    )
    a4096 = index.get("a_ctx_4096")
    if a4096 is None:
        errors.setdefault("dataset", []).append("missing_a_ctx_4096")
    if not isinstance(a8192_row, dict) or a8192_row.get("run_id") != "a_ctx_8192":
        errors["a_ctx_8192"] = ["invalid_run"]
        fingerprint = _fingerprint_or_error(list(index.values()), errors)
        return _gate(
            "A8192",
            errors,
            required_run_ids=("a_ctx_4096", "a_ctx_8192"),
            run_ids=("a_ctx_4096", "a_ctx_8192"),
            dataset_fingerprint=fingerprint,
            boot_id=a_gate.boot_id,
            prerequisite_run_id="a_ctx_4096",
            prerequisite_fingerprint=row_fingerprint(a4096) if a4096 else None,
        )
    problems = _full_row_problems(
        a8192_row,
        expected_model=EXPECTED_MODEL_SPECS["A"],
        registry_rows=registry_rows,
        verify_publication=verify_publication,
    )
    if a8192_row.get("b1_boot_id") != a_gate.boot_id:
        problems.append("prerequisite_boot_mismatch")
    if a4096 is not None and a8192_row.get("b1_id") != a4096.get("b1_id"):
        problems.append("prerequisite_b1_id_mismatch")
    if a4096 is not None:
        if a8192_row.get("model_id") != a4096.get("model_id"):
            problems.append("prerequisite_model_mismatch")
        if a8192_row.get("model_revision") != a4096.get("model_revision"):
            problems.append("prerequisite_revision_mismatch")
        if a8192_row.get("model_file_sha256") != a4096.get("model_file_sha256"):
            problems.append("prerequisite_sha256_mismatch")
    if problems:
        errors["a_ctx_8192"] = problems
    _add_errors(
        errors,
        "a_ctx_8192",
        _snapshot_uniqueness_errors(list(index.values()) + [a8192_row]),
    )
    full_rows = list(index.values()) + [a8192_row]
    fingerprint = _fingerprint_or_error(full_rows, errors)
    return _gate(
        "A8192",
        errors,
        required_run_ids=("a_ctx_4096", "a_ctx_8192"),
        run_ids=("a_ctx_4096", "a_ctx_8192"),
        dataset_fingerprint=fingerprint,
        boot_id=a_gate.boot_id,
        prerequisite_run_id="a_ctx_4096",
        prerequisite_fingerprint=row_fingerprint(a4096) if a4096 else None,
    )


def _gate_b(
    a_rows: list[dict[str, Any]],
    a8192_row: dict[str, Any] | None,
    b_rows: list[dict[str, Any]],
    *,
    registry_rows: list[dict[str, Any]] | None = None,
    verify_publication: bool = False,
) -> GateResult:
    errors: dict[str, list[str]] = {}
    a_gate = _gate_a(a_rows, registry_rows=registry_rows, verify_publication=verify_publication)
    a8192_gate = _gate_a8192(
        a_rows, a8192_row, registry_rows=registry_rows, verify_publication=verify_publication
    )
    if not a_gate.passed:
        errors["gate_a"] = ["gate_a_failed"]
    if not a8192_gate.passed:
        errors["gate_a8192"] = ["gate_a8192_failed"]
    index = _index_required(b_rows, B_REQUIRED_RUNS, errors, label="dataset_b")
    for run_id in B_REQUIRED_RUNS:
        row = index.get(run_id)
        if row is None:
            continue
        problems = _full_row_problems(
            row,
            expected_model=EXPECTED_MODEL_SPECS["B"],
            registry_rows=registry_rows,
            verify_publication=verify_publication,
        )
        if problems:
            errors[run_id] = problems
    if a_gate.boot_id is None:
        errors.setdefault("dataset", []).append("missing_a_boot")
    for row in index.values():
        if row.get("b1_boot_id") != a_gate.boot_id:
            errors.setdefault("dataset_b", []).append("cross_boot_with_a")
            break
    full_rows = list(_index_required(a_rows, MANDATORY_A_RUNS, {}, label="dataset").values())
    if isinstance(a8192_row, dict):
        full_rows.append(a8192_row)
    full_rows.extend(index.values())
    _common_boot(full_rows, errors)
    _add_errors(
        errors,
        "dataset",
        _snapshot_uniqueness_errors(full_rows),
    )
    fingerprint = _fingerprint_or_error(full_rows, errors)
    return _gate(
        "B",
        errors,
        required_run_ids=B_REQUIRED_RUNS,
        run_ids=B_REQUIRED_RUNS,
        dataset_fingerprint=fingerprint,
        boot_id=a_gate.boot_id,
        prerequisite_run_id="a_ctx_8192",
        prerequisite_fingerprint=a8192_gate.dataset_fingerprint,
    )


def _gate_b8192(
    a_rows: list[dict[str, Any]],
    a8192_row: dict[str, Any] | None,
    b_rows: list[dict[str, Any]],
    b8192_row: dict[str, Any] | None,
    *,
    registry_rows: list[dict[str, Any]] | None = None,
    verify_publication: bool = False,
) -> GateResult:
    errors: dict[str, list[str]] = {}
    b_gate = _gate_b(
        a_rows, a8192_row, b_rows, registry_rows=registry_rows, verify_publication=verify_publication
    )
    if not b_gate.passed:
        errors["gate_b"] = ["gate_b_failed"]
    index = _index_required(b_rows, B_REQUIRED_RUNS, errors, label="dataset_b")
    _add_errors(
        errors,
        "dataset_b",
        _snapshot_uniqueness_errors(list(index.values())),
    )
    b4096 = index.get("b_ctx_4096")
    if b4096 is None:
        errors.setdefault("dataset_b", []).append("missing_b_ctx_4096")
    if not isinstance(b8192_row, dict) or b8192_row.get("run_id") != "b_ctx_8192":
        errors["b_ctx_8192"] = ["invalid_run"]
        full_rows = list(index.values())
        return _gate(
            "B8192",
            errors,
            required_run_ids=("b_ctx_4096", "b_ctx_8192"),
            run_ids=("b_ctx_4096", "b_ctx_8192"),
            dataset_fingerprint=_fingerprint_or_error(full_rows, errors),
            boot_id=b_gate.boot_id,
            prerequisite_run_id="b_ctx_4096",
            prerequisite_fingerprint=row_fingerprint(b4096) if b4096 else None,
        )
    problems = _full_row_problems(
        b8192_row,
        expected_model=EXPECTED_MODEL_SPECS["B"],
        registry_rows=registry_rows,
        verify_publication=verify_publication,
    )
    if b8192_row.get("b1_boot_id") != b_gate.boot_id:
        problems.append("prerequisite_boot_mismatch")
    if b4096 is not None:
        if not _positive_int(b4096.get("rss_peak_bytes")) or b4096[
            "rss_peak_bytes"
        ] >= B_8192_PREVIOUS_RSS_LIMIT_BYTES:
            problems.append("b_4096_rss_for_8192")
        b4096_delta = b4096.get("b2_swap_delta_mb")
        if not _number(b4096_delta) or b4096_delta > B2_TO_B1_MAX_SWAP_MB:
            problems.append("b_4096_swap_for_8192")
        if b4096.get("b3_restored") is not True:
            problems.append("b_4096_b3_for_8192")
        if b8192_row.get("model_id") != b4096.get("model_id"):
            problems.append("prerequisite_model_mismatch")
        if b8192_row.get("model_revision") != b4096.get("model_revision"):
            problems.append("prerequisite_revision_mismatch")
        if b8192_row.get("model_file_sha256") != b4096.get("model_file_sha256"):
            problems.append("prerequisite_sha256_mismatch")
    if problems:
        errors["b_ctx_8192"] = problems
    upstream_rows = list(
        _index_required(a_rows, MANDATORY_A_RUNS, {}, label="dataset").values()
    )
    if isinstance(a8192_row, dict):
        upstream_rows.append(a8192_row)
    _common_boot(
        upstream_rows + list(index.values()) + [b8192_row],
        errors,
    )
    _add_errors(
        errors,
        "b_ctx_8192",
        _snapshot_uniqueness_errors(
            upstream_rows + list(index.values()) + [b8192_row]
        ),
    )
    full_rows = list(index.values()) + [b8192_row]
    fingerprint = _fingerprint_or_error(full_rows, errors)
    return _gate(
        "B8192",
        errors,
        required_run_ids=("b_ctx_4096", "b_ctx_8192"),
        run_ids=("b_ctx_4096", "b_ctx_8192"),
        dataset_fingerprint=fingerprint,
        boot_id=b_gate.boot_id,
        prerequisite_run_id="b_ctx_4096",
        prerequisite_fingerprint=row_fingerprint(b4096) if b4096 else None,
    )


def load_trusted_registry_rows() -> list[dict[str, Any]] | None:
    """Load registry only from the fixed production state directory.

    Public Gate/summary functions use this loader.  A caller cannot inject a
    synthetic registry through the public API; tests use private Gate/registry
    helpers instead.  This is still a local, owner-writable registry, not a
    cryptographic proof against the machine owner.
    """
    state_dir = Path(__file__).resolve().parent / "results" / "state"
    try:
        from day26_state import read_registry

        return read_registry(state_dir)
    except Exception:
        return None


def gate_a(rows: list[dict[str, Any]]) -> GateResult:
    return _gate_a(
        rows,
        registry_rows=load_trusted_registry_rows(),
        verify_publication=True,
    )


def gate_a8192(
    a_rows: list[dict[str, Any]],
    a8192_row: dict[str, Any] | None,
) -> GateResult:
    return _gate_a8192(
        a_rows,
        a8192_row,
        registry_rows=load_trusted_registry_rows(),
        verify_publication=True,
    )


def gate_b(
    a_rows: list[dict[str, Any]],
    a8192_row: dict[str, Any] | None,
    b_rows: list[dict[str, Any]],
) -> GateResult:
    return _gate_b(
        a_rows,
        a8192_row,
        b_rows,
        registry_rows=load_trusted_registry_rows(),
        verify_publication=True,
    )


def gate_b8192(
    a_rows: list[dict[str, Any]],
    a8192_row: dict[str, Any] | None,
    b_rows: list[dict[str, Any]],
    b8192_row: dict[str, Any] | None,
) -> GateResult:
    return _gate_b8192(
        a_rows,
        a8192_row,
        b_rows,
        b8192_row,
        registry_rows=load_trusted_registry_rows(),
        verify_publication=True,
    )


def context_run_error(
    role: str,
    run_id: str,
    context_size: int,
    *,
    prompt_id: str | None = None,
    experiment_type: str | None = None,
    run_kind: str | None = None,
) -> str | None:
    """Return an error if run_id/role/context/prompt are not a planned stage."""
    if role not in {"A", "B"}:
        return "invalid_role"
    spec = RUN_SPECS.get(run_id)
    if spec is None or spec["role"] != role:
        return "unknown_run_id_for_role"
    if run_id not in MANDATORY_A_RUNS and run_id not in (
        tuple(B_REQUIRED_RUNS) + ("a_ctx_8192", "b_ctx_8192")
    ):
        return "unknown_run_id_for_stage"
    if experiment_type is not None and experiment_type != "cli":
        return "experiment_type_mismatch"
    if run_kind is not None and run_kind != spec["run_kind"]:
        return "run_kind_mismatch"
    if type(context_size) is not int or context_size <= 0:
        return "invalid_context_size"
    if spec["context_size"] != context_size:
        return "context_size_mismatch"
    if prompt_id is not None and prompt_id != spec["prompt_id"]:
        return "prompt_id_mismatch"
    return None


def context_predecessor(role: str, run_id: str) -> str | None:
    if role == "A" and run_id in A_CONTEXT_RUNS:
        ordered = list(A_CONTEXT_RUNS)
        index = ordered.index(run_id)
        return ordered[index - 1] if index > 0 else None
    if role == "B" and run_id in B_CONTEXT_RUNS:
        ordered = list(B_CONTEXT_RUNS)
        index = ordered.index(run_id)
        return ordered[index - 1] if index > 0 else None
    return None


def _publication_file_errors(
    row: dict[str, Any],
    publish: dict[str, Any],
) -> list[str]:
    errors: list[str] = []
    out_dir = publish.get("out_dir")
    if not isinstance(out_dir, str) or not out_dir:
        return ["publication_out_dir_missing"]
    base = Path(out_dir)
    result_path = base / row.get("run_id") / "result.json"
    try:
        result_bytes = result_path.read_bytes()
    except OSError:
        return ["publication_result_missing"]
    if hashlib.sha256(result_bytes).hexdigest() != publish.get(
        "result_file_sha256"
    ):
        errors.append("publication_result_hash_mismatch")
    jsonl_path = base / "runs.jsonl"
    try:
        lines = jsonl_path.read_text(encoding="utf-8").splitlines(keepends=True)
    except (OSError, UnicodeDecodeError):
        return errors + ["publication_jsonl_missing"]
    matching = []
    for line in lines:
        if not line.strip():
            continue
        try:
            parsed = json.loads(line)
        except json.JSONDecodeError:
            errors.append("publication_jsonl_corrupt")
            continue
        if isinstance(parsed, dict) and parsed.get("run_id") == row.get("run_id"):
            matching.append((line, parsed))
    if len(matching) != 1:
        return errors + ["publication_jsonl_row_count"]
    line, parsed = matching[0]
    if hashlib.sha256(line.encode("utf-8")).hexdigest() != publish.get(
        "jsonl_line_sha256"
    ):
        errors.append("publication_jsonl_hash_mismatch")
    if row_fingerprint(parsed) != row_fingerprint(row):
        errors.append("publication_jsonl_fingerprint_mismatch")
    if parsed.get("status") != row.get("status") or parsed.get(
        "experiment_status"
    ) != row.get("experiment_status"):
        errors.append("publication_jsonl_status_mismatch")
    return errors


def registry_binding_errors(
    registry_rows: list[dict[str, Any]] | None,
    row: dict[str, Any],
    *,
    require_seal: bool = True,
    require_publish: bool = True,
    verify_publication: bool = False,
) -> list[str]:
    """Bind a result row to an append-only state registry record.

    This detects a manually fabricated JSONL row in the normal workflow.  It is
    not cryptographic proof against the local machine owner, who can rewrite
    the registry and all state files together.
    """
    if not isinstance(registry_rows, list):
        return ["registry_missing"]
    run_id = row.get("run_id")
    spec = RUN_SPECS.get(run_id)
    if spec is None:
        return ["registry_unknown_run_id"]
    reserves = [
        item
        for item in registry_rows
        if isinstance(item, dict)
        and item.get("run_id") == run_id
        and item.get("record_type") == "reserve"
    ]
    errors: list[str] = []
    if len(reserves) != 1:
        errors.append(f"registry_reserve_count:{len(reserves)}")
        return errors
    reserve = reserves[0]
    expected = {
        "boot_id": row.get("b1_boot_id"),
        "role": spec["role"],
        "model_id": spec["model_id"],
        "model_revision": spec["model_revision"],
        "model_quantization": spec["model_quantization"],
        "context_size": spec["context_size"],
        "prompt_id": spec["prompt_id"],
        "prompt_sha256": spec["prompt_sha256"],
        "experiment_type": "cli",
        "run_kind": spec["run_kind"],
    }
    for field, value in expected.items():
        if reserve.get(field) != value:
            errors.append(f"registry_mismatch:{field}")
    if require_seal:
        fingerprint = row_fingerprint(row)
        seals = [
            item
            for item in registry_rows
            if isinstance(item, dict)
            and item.get("run_id") == run_id
            and item.get("record_type") == "seal"
        ]
        matching = [
            item
            for item in seals
            if item.get("result_sha256") == fingerprint
            and item.get("status") == row.get("status")
            and item.get("experiment_status") == row.get("experiment_status")
        ]
        if len(matching) != 1:
            errors.append("registry_result_not_sealed")
    if require_publish:
        fingerprint = row_fingerprint(row)
        publishes = [
            item
            for item in registry_rows
            if isinstance(item, dict)
            and item.get("run_id") == run_id
            and item.get("record_type") == "publish"
        ]
        matching_publish = [
            item
            for item in publishes
            if item.get("result_sha256") == fingerprint
            and item.get("status") == row.get("status")
            and item.get("experiment_status") == row.get("experiment_status")
        ]
        if len(matching_publish) != 1:
            errors.append("registry_result_not_published")
        elif verify_publication:
            errors.extend(
                _publication_file_errors(row, matching_publish[0])
            )
    return errors


def _a_prerequisites_error(
    rows: list[dict[str, Any]],
    *,
    boot_id: str,
    registry_rows: list[dict[str, Any]] | None = None,
    verify_publication: bool = False,
) -> str | None:
    by_id = {
        row.get("run_id"): row
        for row in rows
        if isinstance(row, dict)
    }
    for run_id in MANDATORY_A_RUNS:
        if sum(
            1
            for row in rows
            if isinstance(row, dict) and row.get("run_id") == run_id
        ) != 1:
            return f"a_prerequisite_duplicate_or_missing:{run_id}"
    if any(run_id not in by_id for run_id in MANDATORY_A_RUNS):
        return "a_prerequisites_missing"
    a_rows = [by_id[run_id] for run_id in MANDATORY_A_RUNS]
    for row in a_rows:
        validation_errors = validate_result_row(row)
        if validation_errors:
            return f"a_prerequisites_invalid:{row.get('run_id')}:{validation_errors[0]}"
        binding_errors = registry_binding_errors(
            registry_rows, row, verify_publication=verify_publication
        )
        if binding_errors:
            return (
                f"a_prerequisite_registry:{row.get('run_id')}:"
                f"{binding_errors[0]}"
            )
    a_gate = _gate_a(a_rows, registry_rows=registry_rows, verify_publication=verify_publication)
    if not a_gate.passed:
        return "a_gate_failed"
    if a_gate.boot_id != boot_id:
        return "a_boot_mismatch"
    a8192 = by_id.get("a_ctx_8192")
    a8192_count = sum(
        1
        for row in rows
        if isinstance(row, dict) and row.get("run_id") == "a_ctx_8192"
    )
    if a8192_count > 1:
        return "a8192_prerequisite_duplicate"
    if a8192 is None:
        return "a8192_prerequisites_missing"
    a8192_validation = validate_result_row(a8192)
    if a8192_validation:
        return f"a8192_prerequisites_invalid:{a8192_validation[0]}"
    a8192_binding = registry_binding_errors(
        registry_rows, a8192, verify_publication=verify_publication
    )
    if a8192_binding:
        return f"a8192_prerequisite_registry:{a8192_binding[0]}"
    a8192_gate = _gate_a8192(a_rows, a8192, registry_rows=registry_rows, verify_publication=verify_publication)
    if not a8192_gate.passed:
        return "a8192_gate_failed"
    if a8192.get("b1_boot_id") != boot_id:
        return "a_boot_mismatch"
    return None


def _context_prerequisite_error(
    rows: list[dict[str, Any]],
    *,
    role: str,
    run_id: str,
    context_size: int,
    model_id: str | None,
    boot_id: str,
    prompt_id: str | None = None,
    experiment_type: str | None = None,
    run_kind: str | None = None,
    registry_rows: list[dict[str, Any]] | None = None,
    verify_publication: bool = False,
) -> str | None:
    error = context_run_error(
        role,
        run_id,
        context_size,
        prompt_id=prompt_id,
        experiment_type=experiment_type,
        run_kind=run_kind,
    )
    if error:
        return error
    matching_current = [
        row for row in rows if isinstance(row, dict) and row.get("run_id") == run_id
    ]
    if matching_current:
        return f"run_already_exists:{run_id}"
    if role == "B":
        prereq_error = _a_prerequisites_error(
            rows,
            boot_id=boot_id,
            registry_rows=registry_rows,
            verify_publication=verify_publication,
        )
        if prereq_error:
            return prereq_error
    predecessor = context_predecessor(role, run_id)
    if predecessor is None:
        return None
    expected_model = EXPECTED_MODEL_SPECS[role]
    matching = [
        row
        for row in rows
        if isinstance(row, dict) and row.get("run_id") == predecessor
    ]
    if len(matching) != 1:
        return f"context_predecessor_missing:{predecessor}"
    row = matching[0]
    if row.get("context_size") != (
        A_CONTEXT_RUNS[predecessor]
        if role == "A"
        else B_CONTEXT_RUNS[predecessor]
    ):
        return f"context_predecessor_context_mismatch:{predecessor}"
    if row.get("prompt_id") != "context_sweep":
        return f"context_predecessor_prompt_mismatch:{predecessor}"
    validation_errors = validate_result_row(row)
    if validation_errors:
        return f"context_predecessor_invalid:{predecessor}:{validation_errors[0]}"
    if (
        row.get("status") != "completed"
        or row.get("experiment_status") != "success"
    ):
        return f"context_predecessor_not_success:{predecessor}"
    binding_errors = registry_binding_errors(
        registry_rows, row, verify_publication=verify_publication
    )
    if binding_errors:
        return (
            f"context_predecessor_registry:{predecessor}:"
            f"{binding_errors[0]}"
        )
    if row.get("experiment_type") != "cli":
        return f"context_predecessor_experiment_type:{predecessor}"
    if row.get("b1_boot_id") != boot_id:
        return f"context_predecessor_boot_mismatch:{predecessor}"
    if row.get("model_id") != model_id or row.get("model_id") != expected_model["model_id"]:
        return f"context_predecessor_model_mismatch:{predecessor}"
    if row.get("model_revision") != expected_model["revision"]:
        return f"context_predecessor_revision_mismatch:{predecessor}"
    if row.get("model_file_sha256") != expected_model["sha256"]:
        return f"context_predecessor_sha256_mismatch:{predecessor}"
    peak = row.get("rss_peak_bytes")
    rss_limit = (
        B_8192_PREVIOUS_RSS_LIMIT_BYTES
        if role == "B" and context_size == 8192
        else expected_model["rss_limit"]
    )
    if type(peak) is not int or peak <= 0 or peak >= rss_limit:
        return f"context_predecessor_rss:{predecessor}"
    b2_delta = row.get("b2_swap_delta_mb")
    if not _number(b2_delta) or b2_delta > B2_TO_B1_MAX_SWAP_MB:
        return f"context_predecessor_swap:{predecessor}"
    if row.get("b3_restored") is not True:
        return f"context_predecessor_b3:{predecessor}"
    try:
        finished = parse_utc_timestamp(row.get("run_finished_at"))
        b3_time = parse_utc_timestamp(row.get("b3_timestamp"))
        now = datetime.now(timezone.utc)
        if finished > now or b3_time > now:
            return f"context_predecessor_time_future:{predecessor}"
        if b3_time < finished:
            return f"context_predecessor_time_order:{predecessor}"
    except ValueError:
        return f"context_predecessor_time_invalid:{predecessor}"
    return None


def context_prerequisite_error(
    rows: list[dict[str, Any]],
    *,
    role: str,
    run_id: str,
    context_size: int,
    model_id: str | None,
    boot_id: str,
    prompt_id: str | None = None,
    experiment_type: str | None = None,
    run_kind: str | None = None,
) -> str | None:
    return _context_prerequisite_error(
        rows,
        role=role,
        run_id=run_id,
        context_size=context_size,
        model_id=model_id,
        boot_id=boot_id,
        prompt_id=prompt_id,
        experiment_type=experiment_type,
        run_kind=run_kind,
        registry_rows=load_trusted_registry_rows(),
        verify_publication=True,
    )


def output_token_comparable(previous: int | None, current: int | None) -> bool:
    if previous is None or current is None:
        return False
    if type(previous) is not int or type(current) is not int:
        return False
    maximum = max(abs(previous), abs(current), 1)
    return abs(previous - current) / maximum <= OUTPUT_TOKEN_TOLERANCE


def comparison_valid(
    previous: dict[str, Any],
    current: dict[str, Any],
    *,
    b2_previous_swap_used_mb: float | None = None,
    b2_current_swap_used_mb: float | None = None,
) -> tuple[bool, str | None]:
    required = (
        "model_id",
        "model_revision",
        "model_file_sha256",
        "model_quantization",
        "runtime_name",
        "runtime_version",
        "runtime_build",
        "runtime_commit",
        "threads",
        "batch_size",
        "seed",
        "temperature",
        "top_p",
        "experiment_type",
        "prompt_id",
        "output_tokens_actual",
        "memory_pressure",
    )
    if not isinstance(previous, dict) or not isinstance(current, dict):
        return False, "missing_required_field"
    if any(previous.get(field) is None for field in required):
        return False, "missing_required_field"
    if any(current.get(field) is None for field in required):
        return False, "missing_required_field"
    if b2_previous_swap_used_mb is None:
        b2_previous_swap_used_mb = previous.get("b2_swap_used_mb")
    if b2_current_swap_used_mb is None:
        b2_current_swap_used_mb = current.get("b2_swap_used_mb")
    if not _nonnegative_number(b2_previous_swap_used_mb) or not _nonnegative_number(
        b2_current_swap_used_mb
    ):
        return False, "missing_required_field"
    for name in (
        "model_id",
        "model_revision",
        "model_file_sha256",
        "model_quantization",
        "runtime_name",
        "runtime_version",
        "runtime_build",
        "runtime_commit",
        "prompt_id",
    ):
        if not _nonempty_string(previous.get(name)) or not _nonempty_string(
            current.get(name)
        ):
            return False, "missing_required_field"
    for name in ("threads", "batch_size"):
        if not _positive_int(previous.get(name)) or not _positive_int(current.get(name)):
            return False, "missing_required_field"
    if type(previous.get("seed")) is not int or type(current.get("seed")) is not int:
        return False, "missing_required_field"
    if not _positive_int(previous.get("output_tokens_actual")) or not _positive_int(
        current.get("output_tokens_actual")
    ):
        return False, "missing_required_field"
    for name in ("temperature", "top_p"):
        if not _number(previous.get(name)) or not _number(current.get(name)):
            return False, "missing_required_field"
    if previous.get("experiment_type") not in VALID_EXPERIMENT_TYPES or current.get(
        "experiment_type"
    ) not in VALID_EXPERIMENT_TYPES:
        return False, "missing_required_field"
    equal_fields = required[:-2]
    reasons: list[str] = []
    for field in equal_fields:
        if previous.get(field) != current.get(field):
            reasons.append(f"different_{field}")
    if not output_token_comparable(
        previous.get("output_tokens_actual"), current.get("output_tokens_actual")
    ):
        reasons.append("output_tokens_delta")
    if previous.get("thermal_throttled") or current.get("thermal_throttled"):
        reasons.append("thermal_throttling")
    if abs(b2_current_swap_used_mb - b2_previous_swap_used_mb) > COMPARISON_SWAP_DRIFT_MB:
        reasons.append("swap_drift")
    if not _pressure_ok(previous.get("memory_pressure")) or not _pressure_ok(
        current.get("memory_pressure")
    ):
        reasons.append("memory_pressure_changed")
    if reasons:
        return False, ";".join(reasons)
    return True, None


def _type_ok(value: Any, types: tuple[str, ...]) -> bool:
    for type_name in types:
        if type_name == "boolean" and type(value) is bool:
            return True
        if type_name == "integer" and type(value) is int:
            return True
        if type_name == "number" and _number(value):
            return True
        if type_name == "string" and isinstance(value, str):
            return True
        if type_name == "array" and isinstance(value, list):
            return True
    return False


def _model_files_errors(value: Any) -> list[str]:
    errors: list[str] = []
    if not isinstance(value, list):
        return ["model_files_not_array"]
    for index, item in enumerate(value):
        if not isinstance(item, dict):
            errors.append(f"model_files_{index}_not_object")
            continue
        if set(item) != {"name", "size_bytes", "sha256"}:
            errors.append(f"model_files_{index}_fields")
            continue
        if not _nonempty_string(item.get("name")):
            errors.append(f"model_files_{index}_name")
        if type(item.get("size_bytes")) is not int or item["size_bytes"] <= 0:
            errors.append(f"model_files_{index}_size")
        digest = item.get("sha256")
        if not isinstance(digest, str) or len(digest) != 64 or any(
            char not in "0123456789abcdef" for char in digest.lower()
        ):
            errors.append(f"model_files_{index}_sha256")
    return errors


def _expected_model_files_errors(row: dict[str, Any], role: str) -> list[str]:
    errors: list[str] = []
    expected = [dict(item) for item in EXPECTED_MODEL_FILE_SPECS[role]]
    value = row.get("model_files")
    if not isinstance(value, list):
        return ["model_files_not_array"]
    comparable = [
        {
            "name": item.get("name"),
            "size_bytes": item.get("size_bytes"),
            "sha256": item.get("sha256"),
        }
        for item in value
        if isinstance(item, dict)
    ]
    if comparable != expected:
        errors.append("model_files_mismatch")
    joined = ";".join(item["sha256"] for item in expected)
    if row.get("model_file_sha256") != joined:
        errors.append("model_file_sha256_mismatch")
    return errors


def run_identity_errors(row: dict[str, Any]) -> list[str]:
    """Validate the complete trusted identity of every run row."""
    if row.get("status") == "NOT RUN":
        return []
    run_id = row.get("run_id")
    spec = RUN_SPECS.get(run_id) if isinstance(run_id, str) else None
    if spec is None:
        return [f"unexpected_run_id:{run_id}"]
    errors: list[str] = []
    for field, expected in (
        ("model_id", spec["model_id"]),
        ("model_revision", spec["model_revision"]),
        ("model_file_sha256", spec["model_file_sha256"]),
        ("model_quantization", spec["model_quantization"]),
        ("experiment_type", "cli"),
        ("run_kind", spec["run_kind"]),
        ("context_size", spec["context_size"]),
        ("prompt_id", spec["prompt_id"]),
        ("prompt_sha256", spec["prompt_sha256"]),
        ("runtime_name", spec["runtime_name"]),
        ("runtime_version", spec["runtime_version"]),
        ("runtime_build", spec["runtime_build"]),
        ("runtime_commit", spec["runtime_commit"]),
    ):
        if row.get(field) != expected:
            errors.append(f"run_identity_mismatch:{field}")
    errors.extend(_expected_model_files_errors(row, spec["role"]))
    if not _b1_id_valid(row.get("b1_id")):
        errors.append("b1_id_invalid")
    return errors


def _field_value_errors(row: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    for name in RESULT_FIELDS:
        if name not in row:
            errors.append(f"missing_field:{name}")
            continue
        value = row[name]
        spec = FIELD_SPECS[name]
        if value is None:
            if not spec["nullable"]:
                errors.append(f"null_field:{name}")
            continue
        if not _type_ok(value, spec["types"]):
            errors.append(f"type_field:{name}")
            continue
        if spec["enum"] is not None and value not in spec["enum"]:
            errors.append(f"enum_field:{name}")
        if spec["minimum"] is not None and value < spec["minimum"]:
            errors.append(f"minimum_field:{name}")
        if spec["maximum"] is not None and value > spec["maximum"]:
            errors.append(f"maximum_field:{name}")
        if name == "model_files":
            errors.extend(_model_files_errors(value))
    for name in set(row) - set(RESULT_FIELDS):
        errors.append(f"unexpected_field:{name}")
    if row.get("top_p") is not None and _number(row.get("top_p")) and row["top_p"] <= 0:
        errors.append("top_p_not_positive")
    prompt_sha = row.get("prompt_sha256")
    if prompt_sha is not None and (
        not isinstance(prompt_sha, str)
        or len(prompt_sha) != 64
        or any(char not in "0123456789abcdef" for char in prompt_sha)
    ):
        errors.append("prompt_sha256_invalid")
    return errors


def _comparison_errors(row: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    valid = row.get("comparison_valid")
    reason = row.get("comparison_reason")
    if valid is True and reason is not None:
        errors.append("comparison_true_with_reason")
    if valid is False and not _nonempty_string(reason):
        errors.append("comparison_false_without_reason")
    return errors


def _b3_consistency_errors(row: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    status = row.get("b3_status")
    restored = row.get("b3_restored")
    if status == "restored" and restored is not True:
        errors.append("b3_status_restored_mismatch")
    if status in {"not_restored", "unavailable"} and restored is not False:
        errors.append("b3_status_failed_mismatch")
    return errors


def validate_result_row(row: dict[str, Any]) -> list[str]:
    """Strict row validation used by append_jsonl and summarize_results."""
    if not isinstance(row, dict):
        return ["row_not_object"]
    errors = _field_value_errors(row)
    if row.get("run_id") not in ALLOWED_RUN_IDS:
        errors.append(f"unexpected_run_id:{row.get('run_id')}")
    if row.get("b1_id") is not None and not _b1_id_valid(row.get("b1_id")):
        errors.append("b1_id_invalid")
    errors.extend(run_identity_errors(row))
    status = row.get("status")
    experiment_status = row.get("experiment_status")
    errors.extend(_comparison_errors(row))
    errors.extend(_b3_consistency_errors(row))

    if status == "completed":
        if experiment_status != "success":
            errors.append("completed_requires_success")
        if row.get("stop_reason") is not None:
            errors.append("success_with_stop_reason")
        if row.get("requires_reboot") is not False:
            errors.append("success_with_requires_reboot")
        if row.get("next_runs_blocked_reason") is not None:
            errors.append("success_with_blocked_reason")
        if row.get("context_overflow_risk") is not False:
            errors.append("success_with_context_overflow")
        if not isinstance(row.get("model_files"), list) or not row.get("model_files"):
            errors.append("success_missing_model_files")
        if row.get("experiment_type") == "cli":
            model_ids = {
                EXPECTED_MODEL_A_ID: EXPECTED_MODEL_SPECS["A"],
                EXPECTED_MODEL_B_ID: EXPECTED_MODEL_SPECS["B"],
            }
            expected = model_ids.get(row.get("model_id"))
            if expected is None:
                errors.append("success_unknown_model")
            else:
                errors.extend(_common_safety_errors(row, expected_model=expected))
                errors.extend(_snapshot_errors(row))
        else:
            errors.extend(temporal_metric_errors(row))
            if row.get("rss_peak_source") not in {None, "time -l"}:
                errors.append("success_rss_source")
    elif status == "aborted":
        if experiment_status not in {
            "failed_limit_exceeded",
            "failed_aborted",
            "failed_rss_unconfirmed",
        }:
            errors.append("aborted_status_mismatch")
        if not _nonempty_string(row.get("stop_reason")):
            errors.append("aborted_without_stop_reason")
        if type(row.get("requires_reboot")) is not bool:
            errors.append("aborted_requires_reboot_type")
        if not _nonempty_string(row.get("b2_id")):
            errors.append("missing_b2_id")
        if row.get("b2_run_id") != row.get("run_id"):
            errors.append("b2_run_id_mismatch")
        if row.get("b3_status") != "unavailable":
            if not _nonempty_string(row.get("b3_id")):
                errors.append("missing_b3_id")
            if row.get("b3_run_id") != row.get("run_id"):
                errors.append("b3_run_id_mismatch")
            errors.extend(_snapshot_errors(row, require_b3=True))
        else:
            if row.get("b3_id") is not None or row.get("b3_run_id") is not None:
                errors.append("b3_unavailable_must_not_have_snapshot")
            errors.extend(_snapshot_errors(row, require_b3=False))
    elif status == "NOT RUN":
        if experiment_status != "not_run":
            errors.append("not_run_status_mismatch")
        if not _nonempty_string(row.get("stop_reason")):
            errors.append("not_run_without_stop_reason")
        if row.get("requires_reboot") is not False:
            errors.append("not_run_requires_reboot")
        if row.get("b2_id") is not None or row.get("b3_id") is not None:
            errors.append("not_run_must_not_have_snapshots")
        if row.get("b2_run_id") is not None or row.get("b3_run_id") is not None:
            errors.append("not_run_must_not_have_snapshot_run_ids")
    return errors


def append_jsonl(path: str | Path, row: dict[str, Any]) -> None:
    """Append-only with strict validation, symlink safety and flock."""
    errors = validate_result_row(row)
    if errors:
        raise ValueError(f"invalid result row: {errors}")
    requested = Path(path)
    if requested.name in {"", ".", ".."}:
        raise ValueError("unsafe_jsonl_name")
    parent = requested.parent
    parent.mkdir(parents=True, exist_ok=True)
    parent_real = parent.resolve(strict=True)
    safe_path = parent_real / requested.name
    if safe_path.parent != parent_real:
        raise ValueError("jsonl_parent_escape")
    try:
        before = os.lstat(safe_path)
    except FileNotFoundError:
        before = None
    if before is not None and not stat.S_ISREG(before.st_mode):
        raise ValueError("jsonl_not_regular_file")
    flags = os.O_RDWR | os.O_CREAT | os.O_APPEND
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        fd = os.open(safe_path, flags, 0o600)
    except OSError as exc:
        raise ValueError(f"jsonl_open_failed:{type(exc).__name__}") from exc
    try:
        opened = os.fstat(fd)
        if not stat.S_ISREG(opened.st_mode):
            raise ValueError("jsonl_not_regular_file")
        try:
            path_now = os.lstat(safe_path)
        except OSError as exc:
            raise ValueError("jsonl_path_changed") from exc
        if (opened.st_dev, opened.st_ino) != (path_now.st_dev, path_now.st_ino):
            raise ValueError("jsonl_path_changed")
        os.fchmod(fd, 0o600)
        line = json.dumps(
            row, ensure_ascii=False, sort_keys=True, allow_nan=False
        ) + "\n"
        with os.fdopen(fd, "a+", encoding="utf-8") as handle:
            fd = -1
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            try:
                handle.seek(0)
                try:
                    existing = handle.read()
                except UnicodeDecodeError as exc:
                    raise ValueError("existing JSONL is not UTF-8") from exc
                if existing and not existing.endswith("\n"):
                    raise ValueError("existing JSONL has a partial line")
                seen_run_ids: set[str] = set()
                seen_snapshot_ids: set[str] = set()
                for number, existing_line in enumerate(existing.splitlines(), 1):
                    if not existing_line.strip():
                        continue
                    try:
                        parsed = json.loads(existing_line)
                    except json.JSONDecodeError as exc:
                        raise ValueError(
                            f"existing JSONL line {number} is corrupted"
                        ) from exc
                    if not isinstance(parsed, dict):
                        raise ValueError(
                            f"existing JSONL line {number} is not object"
                        )
                    existing_errors = validate_result_row(parsed)
                    if existing_errors:
                        raise ValueError(
                            f"existing JSONL line {number} is invalid: "
                            f"{existing_errors}"
                        )
                    existing_run_id = parsed.get("run_id")
                    if existing_run_id in seen_run_ids:
                        raise ValueError(
                            f"existing duplicate run_id: {existing_run_id}"
                        )
                    seen_run_ids.add(existing_run_id)
                    for kind, value in (
                        ("b2", parsed.get("b2_id")),
                        ("b3", parsed.get("b3_id")),
                    ):
                        if _nonempty_string(value):
                            if value in seen_snapshot_ids:
                                raise ValueError(
                                    f"existing duplicate snapshot id ({kind}): {value}"
                                )
                            seen_snapshot_ids.add(value)
                    if (
                        _nonempty_string(parsed.get("b2_id"))
                        and parsed.get("b2_id") == parsed.get("b3_id")
                    ):
                        raise ValueError(
                            f"existing b2_equals_b3: {existing_run_id}"
                        )
                if row["run_id"] in seen_run_ids:
                    raise ValueError(f"duplicate run_id: {row['run_id']}")
                for kind, value in (
                    ("b2", row.get("b2_id")),
                    ("b3", row.get("b3_id")),
                ):
                    if _nonempty_string(value) and value in seen_snapshot_ids:
                        raise ValueError(
                            f"duplicate snapshot id ({kind}): {value}"
                        )
                if (
                    _nonempty_string(row.get("b2_id"))
                    and row.get("b2_id") == row.get("b3_id")
                ):
                    raise ValueError(f"b2_equals_b3: {row['run_id']}")
                handle.seek(0, os.SEEK_END)
                handle.write(line)
                handle.flush()
                os.fsync(handle.fileno())
            finally:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    finally:
        if fd >= 0:
            os.close(fd)
