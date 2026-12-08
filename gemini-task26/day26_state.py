"""Fail-closed state, generation log, block marker and run lock for Day26.

Absolute protection from the machine owner is impossible.  The design detects
corruption, single-file rollback and inconsistent generations.  A full restore
of every state file (including generation.log) to an older internally
consistent snapshot can still reset the state; this residual limitation is
documented in README.md.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import secrets
import stat
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

STATE_SCHEMA = "day26-state-v2"
BLOCK_SCHEMA = "day26-block-v2"
HISTORY_SCHEMA = "day26-block-history-v2"
REGISTRY_SCHEMA = "day26-run-registry-v3"
GENERATION_SCHEMA = "day26-generation-v1"
PROGRESS_SCHEMA = "day26-run-progress-v1"
EMERGENCY_SCHEMA = "day26-emergency-block-v1"

STATE_FILE = "state.json"
HISTORY_FILE = "block_history.jsonl"
BLOCK_FILE = "blocked_until_reboot.json"
REGISTRY_FILE = "run_registry.jsonl"
GENERATION_FILE = "generation.log"
PROGRESS_FILE = "run_in_progress.json"
EMERGENCY_FILE = "EMERGENCY_BLOCK"
LOCK_FILE = "run.lock"


class StateError(RuntimeError):
    """State cannot be trusted; caller must fail closed."""


class LockBusy(StateError):
    """Another experiment currently owns the exclusive run lock."""


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def paths(state_dir: str | Path) -> dict[str, Path]:
    base = Path(state_dir)
    return {
        "dir": base,
        "state": base / STATE_FILE,
        "history": base / HISTORY_FILE,
        "block": base / BLOCK_FILE,
        "registry": base / REGISTRY_FILE,
        "generation": base / GENERATION_FILE,
        "progress": base / PROGRESS_FILE,
        "emergency": base / EMERGENCY_FILE,
        "lock": base / LOCK_FILE,
    }


def _canonical(value: Any) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    return _sha256_bytes(path.read_bytes())


def _check_private(path: Path, *, directory: bool = False) -> None:
    if path.is_symlink():
        raise StateError(f"state_symlink_not_allowed:{path.name}")
    try:
        info = path.stat()
    except OSError as exc:
        raise StateError(f"state_path_missing:{path.name}") from exc
    if info.st_mode & 0o022:
        kind = "directory" if directory else "file"
        raise StateError(f"state_permissions_too_open:{kind}:{path.name}")
    if not directory and not stat.S_ISREG(info.st_mode):
        raise StateError(f"state_not_regular_file:{path.name}")


def _read_json_file(path: Path, error: str) -> Any:
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise StateError(f"{error}_invalid_utf8") from exc
    except OSError as exc:
        raise StateError(f"{error}_unreadable") from exc
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise StateError(f"{error}_invalid_json") from exc


def _atomic_write(path: Path, text: str, *, mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + f".tmp.{os.getpid()}.{secrets.token_hex(4)}")
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, path)
        os.chmod(path, mode)
    finally:
        try:
            temp.unlink()
        except FileNotFoundError:
            pass


def _checksum(
    state_id: str,
    prev_hash: str,
    generation: int,
    boot_id: str | None,
    run_id: str | None,
    reason: str | None,
) -> str:
    payload = _canonical(
        {
            "state_id": state_id,
            "prev_hash": prev_hash,
            "generation": generation,
            "boot_id": boot_id,
            "run_id": run_id,
            "reason": reason,
        }
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _file_hashes(base: Path) -> dict[str, str]:
    p = paths(base)
    result: dict[str, str] = {}
    for name in ("state", "history", "registry", "block", "progress", "emergency"):
        path = p[name]
        result[name] = _sha256_file(path) if path.is_file() else "absent"
    return result


def _public_state(payload: dict[str, Any], *, generation: int) -> dict[str, Any]:
    return {
        "schema_version": STATE_SCHEMA,
        "state_id": payload["state_id"],
        "generation": generation,
        "created_at_utc": payload.get("created_at_utc"),
        "state_dir_device": payload["state_dir_device"],
        "state_dir_inode": payload["state_dir_inode"],
    }


def _read_generation_log_raw(base: Path) -> list[dict[str, Any]]:
    p = paths(base)
    if not p["generation"].is_file():
        return []
    _check_private(p["generation"])
    rows: list[dict[str, Any]] = []
    prev = "genesis"
    expected_generation = 1
    try:
        generation_text = p["generation"].read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise StateError("generation_invalid_utf8") from exc
    except OSError as exc:
        raise StateError("generation_unreadable") from exc
    for number, line in enumerate(generation_text.splitlines(), 1):
        if not line.strip():
            raise StateError(f"generation_empty_line:{number}")
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            raise StateError(f"generation_invalid_json:{number}") from exc
        if not isinstance(row, dict) or row.get("schema_version") != GENERATION_SCHEMA:
            raise StateError(f"generation_schema:{number}")
        if row.get("generation") != expected_generation:
            raise StateError(f"generation_sequence:{number}")
        if row.get("prev_hash") != prev:
            raise StateError(f"generation_chain:{number}")
        for field in ("event", "checksum", "state_id"):
            if not isinstance(row.get(field), str) or not row[field]:
                raise StateError(f"generation_field:{number}:{field}")
        expected = _checksum(
            row["state_id"],
            prev,
            row["generation"],
            row.get("boot_id"),
            row.get("run_id"),
            row.get("reason"),
        )
        if row["checksum"] != expected:
            raise StateError(f"generation_checksum:{number}")
        if not isinstance(row.get("file_hashes"), dict):
            raise StateError(f"generation_file_hashes:{number}")
        prev = row["checksum"]
        expected_generation += 1
        rows.append(row)
    return rows


def _append_generation_entry(
    base: Path,
    state: dict[str, Any],
    *,
    event: str,
    boot_id: str | None = None,
    run_id: str | None = None,
    reason: str | None = None,
) -> None:
    p = paths(base)
    rows = _read_generation_log_raw(base)
    prev = rows[-1]["checksum"] if rows else "genesis"
    entry = {
        "schema_version": GENERATION_SCHEMA,
        "state_id": state["state_id"],
        "generation": state["generation"],
        "event": event,
        "boot_id": boot_id,
        "run_id": run_id,
        "reason": reason,
        "created_at_utc": utc_now(),
        "prev_hash": prev,
        "file_hashes": _file_hashes(base),
    }
    entry["checksum"] = _checksum(
        state["state_id"],
        prev,
        state["generation"],
        boot_id,
        run_id,
        reason,
    )
    with p["generation"].open("a+", encoding="utf-8") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            handle.seek(0, os.SEEK_END)
            handle.write(_canonical(entry) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def _verify_generation(base: Path, state: dict[str, Any]) -> None:
    rows = _read_generation_log_raw(base)
    if not rows:
        raise StateError("generation_log_missing")
    if rows[-1]["state_id"] != state["state_id"]:
        raise StateError("generation_state_id_mismatch")
    if rows[-1]["generation"] != state["generation"]:
        raise StateError("state_generation_mismatch")
    actual = _file_hashes(base)
    expected = rows[-1]["file_hashes"]
    for name, digest in expected.items():
        if actual.get(name) != digest:
            raise StateError(f"state_file_modified:{name}")
    try:
        info = base.stat()
    except OSError as exc:
        raise StateError("state_dir_missing") from exc
    if (
        info.st_dev != state.get("state_dir_device")
        or info.st_ino != state.get("state_dir_inode")
    ):
        raise StateError("state_dir_identity_mismatch")


def init_state(state_dir: str | Path, *, force: bool = False) -> dict[str, Any]:
    base = Path(state_dir)
    base.mkdir(parents=True, exist_ok=True)
    os.chmod(base, 0o700)
    p = paths(base)
    if p["state"].exists() and not force:
        raise StateError("state_already_initialized")
    if force and any(p[key].exists() for key in ("block", "progress", "emergency")):
        raise StateError("locked_state_requires_manual_review")
    if force:
        for key in ("block", "progress", "emergency"):
            try:
                p[key].unlink()
            except FileNotFoundError:
                pass
    info = base.stat()
    payload = {
        "schema_version": STATE_SCHEMA,
        "state_id": secrets.token_hex(16),
        "generation": 1,
        "created_at_utc": utc_now(),
        "state_dir_device": info.st_dev,
        "state_dir_inode": info.st_ino,
    }
    _atomic_write(p["state"], json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    _atomic_write(p["history"], "")
    _atomic_write(p["registry"], "")
    if p["generation"].exists() and not force:
        raise StateError("generation_log_already_exists")
    _atomic_write(p["generation"], "")
    _append_generation_entry(base, payload, event="init")
    return payload


def load_state(state_dir: str | Path) -> dict[str, Any]:
    base = Path(state_dir)
    if not base.is_dir():
        raise StateError("state_not_initialized")
    _check_private(base, directory=True)
    p = paths(base)
    for key in ("state", "history", "registry", "generation"):
        if not p[key].is_file():
            raise StateError(f"state_{key}_missing")
        _check_private(p[key])
    payload = _read_json_file(p["state"], "state_marker_corrupted")
    if not isinstance(payload, dict) or payload.get("schema_version") != STATE_SCHEMA:
        raise StateError("state_marker_schema_mismatch")
    if not isinstance(payload.get("state_id"), str) or not payload["state_id"]:
        raise StateError("state_marker_corrupted")
    if type(payload.get("generation")) is not int or payload["generation"] < 1:
        raise StateError("state_generation_invalid")
    if type(payload.get("state_dir_device")) is not int or type(
        payload.get("state_dir_inode")
    ) is not int:
        raise StateError("state_dir_identity_missing")
    _verify_generation(base, payload)
    return payload


def read_history(state_dir: str | Path) -> list[dict[str, Any]]:
    state = load_state(state_dir)
    p = paths(state_dir)
    rows: list[dict[str, Any]] = []
    prev = "genesis"
    try:
        history_text = p["history"].read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise StateError("state_history_invalid_utf8") from exc
    except OSError as exc:
        raise StateError("state_history_unreadable") from exc
    for number, line in enumerate(history_text.splitlines(), 1):
        if not line.strip():
            raise StateError(f"state_history_empty_line:{number}")
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            raise StateError(f"state_history_invalid_json:{number}") from exc
        if not isinstance(row, dict) or row.get("schema_version") != HISTORY_SCHEMA:
            raise StateError(f"state_history_schema:{number}")
        if row.get("prev_hash") != prev:
            raise StateError(f"state_history_chain:{number}")
        for field in ("boot_id", "run_id", "reason", "checksum"):
            if not isinstance(row.get(field), str) or not row[field]:
                raise StateError(f"state_history_field:{number}:{field}")
        if type(row.get("generation")) is not int or row["generation"] < 1:
            raise StateError(f"state_history_generation:{number}")
        expected = _checksum(
            state["state_id"],
            prev,
            row["generation"],
            row["boot_id"],
            row["run_id"],
            row["reason"],
        )
        if row["checksum"] != expected:
            raise StateError(f"state_history_checksum:{number}")
        prev = row["checksum"]
        rows.append(row)
    return rows


def _read_registry_lines(path: Path) -> list[str]:
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise StateError("state_registry_invalid_utf8") from exc
    except OSError as exc:
        raise StateError("state_registry_unreadable") from exc
    return text.splitlines()


def read_registry(state_dir: str | Path) -> list[dict[str, Any]]:
    state = load_state(state_dir)
    p = paths(state_dir)
    rows: list[dict[str, Any]] = []
    reserve_ids: set[str] = set()
    sealed_ids: set[str] = set()
    published_ids: set[str] = set()
    for number, line in enumerate(_read_registry_lines(p["registry"]), 1):
        if not line.strip():
            raise StateError(f"state_registry_empty_line:{number}")
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            raise StateError(f"state_registry_invalid_json:{number}") from exc
        if not isinstance(row, dict) or row.get("schema_version") != REGISTRY_SCHEMA:
            raise StateError(f"state_registry_schema:{number}")
        for field in ("run_id", "boot_id", "registered_at_utc", "record_type"):
            if not isinstance(row.get(field), str) or not row[field]:
                raise StateError(f"state_registry_field:{number}:{field}")
        if type(row.get("generation")) is not int or row["generation"] < 1:
            raise StateError(f"state_registry_generation:{number}")
        if row["record_type"] not in {"reserve", "seal", "publish"}:
            raise StateError(f"state_registry_record_type:{number}")
        for field in (
            "role",
            "model_id",
            "model_revision",
            "model_quantization",
            "prompt_id",
            "prompt_sha256",
            "experiment_type",
            "run_kind",
        ):
            if not isinstance(row.get(field), str) or not row[field]:
                raise StateError(f"state_registry_identity:{number}:{field}")
        if row.get("role") not in {"A", "B"}:
            raise StateError(f"state_registry_role:{number}")
        if type(row.get("context_size")) is not int or row["context_size"] <= 0:
            raise StateError(f"state_registry_context:{number}")
        if len(row["prompt_sha256"]) != 64 or any(
            char not in "0123456789abcdef" for char in row["prompt_sha256"]
        ):
            raise StateError(f"state_registry_prompt_sha:{number}")
        if row["record_type"] == "reserve":
            if row["run_id"] in reserve_ids:
                raise StateError(f"state_registry_duplicate_reserve:{row['run_id']}")
            reserve_ids.add(row["run_id"])
        elif row["record_type"] == "seal":
            digest = row.get("result_sha256")
            if not isinstance(digest, str) or len(digest) != 64 or any(
                char not in "0123456789abcdef" for char in digest
            ):
                raise StateError(f"state_registry_result_sha:{number}")
            if row.get("status") not in {"completed", "aborted", "NOT RUN"}:
                raise StateError(f"state_registry_status:{number}")
            if not isinstance(row.get("experiment_status"), str):
                raise StateError(f"state_registry_experiment_status:{number}")
            if row["run_id"] in sealed_ids:
                raise StateError(f"state_registry_duplicate_seal:{row['run_id']}")
            sealed_ids.add(row["run_id"])
        else:
            for field in (
                "result_sha256",
                "result_file_sha256",
                "jsonl_line_sha256",
                "out_dir",
            ):
                value = row.get(field)
                if not isinstance(value, str) or not value:
                    raise StateError(f"state_registry_publish_field:{number}:{field}")
            for field in ("result_sha256", "result_file_sha256", "jsonl_line_sha256"):
                value = row[field]
                if len(value) != 64 or any(
                    char not in "0123456789abcdef" for char in value
                ):
                    raise StateError(f"state_registry_publish_hash:{number}:{field}")
            if row.get("status") not in {"completed", "aborted", "NOT RUN"}:
                raise StateError(f"state_registry_status:{number}")
            if not isinstance(row.get("experiment_status"), str):
                raise StateError(f"state_registry_experiment_status:{number}")
            if row["run_id"] in published_ids:
                raise StateError(f"state_registry_duplicate_publish:{row['run_id']}")
            published_ids.add(row["run_id"])
        rows.append(row)
    for run_id in sealed_ids:
        if run_id not in reserve_ids:
            raise StateError(f"state_registry_seal_without_reserve:{run_id}")
    for run_id in published_ids:
        if run_id not in sealed_ids:
            raise StateError(f"state_registry_publish_without_seal:{run_id}")
    return rows


def read_block(state_dir: str | Path) -> dict[str, Any] | None:
    state = load_state(state_dir)
    p = paths(state_dir)
    if not p["block"].is_file():
        return None
    _check_private(p["block"])
    row = _read_json_file(p["block"], "block_state_corrupted")
    if not isinstance(row, dict) or row.get("schema_version") != BLOCK_SCHEMA:
        raise StateError("block_state_schema_mismatch")
    if row.get("state_id") != state["state_id"]:
        raise StateError("block_state_foreign")
    for field in ("boot_id", "run_id", "reason", "prev_hash", "checksum"):
        if not isinstance(row.get(field), str) or not row[field]:
            raise StateError(f"block_state_field:{field}")
    if type(row.get("generation")) is not int or row["generation"] < 1:
        raise StateError("block_state_generation")
    expected = _checksum(
        state["state_id"],
        row["prev_hash"],
        row["generation"],
        row["boot_id"],
        row["run_id"],
        row["reason"],
    )
    if row["checksum"] != expected:
        raise StateError("block_state_checksum_mismatch")
    return row


def read_run_in_progress(state_dir: str | Path) -> dict[str, Any] | None:
    state = load_state(state_dir)
    p = paths(state_dir)
    if not p["progress"].is_file():
        return None
    _check_private(p["progress"])
    row = _read_json_file(p["progress"], "run_progress_corrupted")
    if not isinstance(row, dict) or row.get("schema_version") != PROGRESS_SCHEMA:
        raise StateError("run_progress_schema_mismatch")
    if row.get("state_id") != state["state_id"]:
        raise StateError("run_progress_foreign")
    if type(row.get("generation")) is not int or row["generation"] < 1:
        raise StateError("run_progress_generation")
    for field in ("run_id", "boot_id", "started_at_utc"):
        if not isinstance(row.get(field), str) or not row[field]:
            raise StateError(f"run_progress_field:{field}")
    for field in ("supervisor_pid",):
        if type(row.get(field)) is not int or row[field] <= 0:
            raise StateError(f"run_progress_field:{field}")
    for field in ("child_pid", "child_pgid"):
        value = row.get(field)
        if value is not None and (type(value) is not int or value <= 0):
            raise StateError(f"run_progress_field:{field}")
    allowed = {
        "schema_version",
        "state_id",
        "generation",
        "run_id",
        "boot_id",
        "supervisor_pid",
        "child_pid",
        "child_pgid",
        "started_at_utc",
    }
    if set(row) - allowed:
        raise StateError("run_progress_unknown_field")
    return row


def run_in_progress_error(
    state_dir: str | Path,
    *,
    boot_id: str | None = None,
) -> str | None:
    row = read_run_in_progress(state_dir)
    if row is None:
        return None
    if boot_id is not None and row.get("boot_id") != boot_id:
        return (
            "stale_run_in_progress:"
            f"{row.get('run_id')}:old_boot={row.get('boot_id')}:"
            f"child={row.get('child_pid')}:requires_recovery"
        )
    return (
        "unfinished_run_detected:"
        f"{row.get('run_id')}:pid={row.get('supervisor_pid')}:"
        f"child={row.get('child_pid')}"
    )


def read_emergency_block(state_dir: str | Path) -> dict[str, Any] | None:
    p = paths(state_dir)
    if not p["emergency"].is_file():
        return None
    _check_private(p["emergency"])
    row = _read_json_file(p["emergency"], "emergency_block_corrupted")
    if not isinstance(row, dict) or row.get("schema_version") != EMERGENCY_SCHEMA:
        raise StateError("emergency_block_corrupted")
    if not isinstance(row.get("reason"), str) or not row["reason"]:
        raise StateError("emergency_block_reason_invalid")
    if row.get("boot_id") is not None and (
        not isinstance(row["boot_id"], str) or not row["boot_id"]
    ):
        raise StateError("emergency_block_boot_invalid")
    if not isinstance(row.get("created_at_utc"), str) or not row["created_at_utc"]:
        raise StateError("emergency_block_created_at_invalid")
    allowed = {"schema_version", "reason", "boot_id", "created_at_utc"}
    if set(row) - allowed:
        raise StateError("emergency_block_unknown_field")
    return row


def block_state_error(state_dir: str | Path, *, boot_id: str) -> str | None:
    p = paths(state_dir)
    emergency = read_emergency_block(state_dir)
    if emergency is not None:
        emergency_boot = emergency.get("boot_id")
        if emergency_boot is not None and emergency_boot != boot_id:
            raise StateError(
                f"stale_emergency_block:old_boot={emergency_boot}:"
                "requires_recovery"
            )
        raise StateError("emergency_block_active")
    state = load_state(state_dir)
    progress = run_in_progress_error(state_dir, boot_id=boot_id)
    if progress:
        raise StateError(progress)
    history = read_history(state_dir)
    block = read_block(state_dir)
    if block is None:
        for row in history:
            if row.get("boot_id") == boot_id:
                raise StateError("block_state_missing_but_history_active")
        return None
    if block.get("boot_id") == boot_id:
        return f"blocked_until_reboot:{block.get('run_id')}:{block.get('reason')}"
    for row in history:
        if row.get("boot_id") == boot_id:
            raise StateError("block_state_missing_but_history_active")
    return None


def _bump_generation(base: Path, state: dict[str, Any]) -> dict[str, Any]:
    new_state = dict(state)
    new_state["generation"] = state["generation"] + 1
    _atomic_write(
        paths(base)["state"],
        json.dumps(new_state, ensure_ascii=False, indent=2) + "\n",
    )
    return new_state


def write_block_state(
    state_dir: str | Path,
    *,
    boot_id: str,
    run_id: str,
    reason: str,
) -> dict[str, Any]:
    base = Path(state_dir)
    state = load_state(base)
    history = read_history(base)
    new_state = _bump_generation(base, state)
    prev_hash = history[-1]["checksum"] if history else "genesis"
    checksum = _checksum(
        state["state_id"], prev_hash, new_state["generation"], boot_id, run_id, reason
    )
    history_row = {
        "schema_version": HISTORY_SCHEMA,
        "generation": new_state["generation"],
        "boot_id": boot_id,
        "run_id": run_id,
        "reason": reason,
        "prev_hash": prev_hash,
        "checksum": checksum,
        "created_at_utc": utc_now(),
    }
    p = paths(base)
    with p["history"].open("a+", encoding="utf-8") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            handle.seek(0, os.SEEK_END)
            handle.write(_canonical(history_row) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    block = {
        "schema_version": BLOCK_SCHEMA,
        "state_id": state["state_id"],
        "generation": new_state["generation"],
        "boot_id": boot_id,
        "run_id": run_id,
        "reason": reason,
        "prev_hash": prev_hash,
        "checksum": checksum,
        "created_at_utc": history_row["created_at_utc"],
    }
    _atomic_write(p["block"], json.dumps(block, ensure_ascii=False, indent=2) + "\n")
    _append_generation_entry(
        base,
        new_state,
        event="block",
        boot_id=boot_id,
        run_id=run_id,
        reason=reason,
    )
    return block


def _validate_registry_identity(row: dict[str, Any]) -> None:
    for field in (
        "run_id",
        "boot_id",
        "role",
        "model_id",
        "model_revision",
        "model_quantization",
        "prompt_id",
        "prompt_sha256",
        "experiment_type",
        "run_kind",
    ):
        if not isinstance(row.get(field), str) or not row[field]:
            raise StateError(f"run_registry_field_invalid:{field}")
    if row["role"] not in {"A", "B"}:
        raise StateError("run_registry_role_invalid")
    if type(row.get("context_size")) is not int or row["context_size"] <= 0:
        raise StateError("run_registry_context_invalid")
    if len(row["prompt_sha256"]) != 64 or any(
        char not in "0123456789abcdef" for char in row["prompt_sha256"]
    ):
        raise StateError("run_registry_prompt_sha_invalid")


def register_run(
    state_dir: str | Path,
    *,
    run_id: str,
    boot_id: str,
    role: str,
    model_id: str,
    model_revision: str,
    model_quantization: str,
    context_size: int,
    prompt_id: str,
    prompt_sha256: str,
    experiment_type: str,
    run_kind: str,
) -> None:
    identity = {
        "run_id": run_id,
        "boot_id": boot_id,
        "role": role,
        "model_id": model_id,
        "model_revision": model_revision,
        "model_quantization": model_quantization,
        "context_size": context_size,
        "prompt_id": prompt_id,
        "prompt_sha256": prompt_sha256,
        "experiment_type": experiment_type,
        "run_kind": run_kind,
    }
    _validate_registry_identity(identity)
    base = Path(state_dir)
    rows = read_registry(base)
    if any(
        row.get("run_id") == run_id and row.get("record_type") == "reserve"
        for row in rows
    ):
        raise StateError(f"run_id_already_registered:{run_id}")
    state = load_state(base)
    new_state = _bump_generation(base, state)
    p = paths(base)
    row = {
        "schema_version": REGISTRY_SCHEMA,
        "record_type": "reserve",
        "generation": new_state["generation"],
        **identity,
        "registered_at_utc": utc_now(),
    }
    with p["registry"].open("a+", encoding="utf-8") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            handle.seek(0, os.SEEK_END)
            handle.write(_canonical(row) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    _append_generation_entry(
        base,
        new_state,
        event="register_run",
        boot_id=boot_id,
        run_id=run_id,
    )


def seal_run(
    state_dir: str | Path,
    *,
    run_id: str,
    boot_id: str,
    result_sha256: str,
    status: str,
    experiment_status: str,
) -> None:
    if not isinstance(result_sha256, str) or len(result_sha256) != 64 or any(
        char not in "0123456789abcdef" for char in result_sha256
    ):
        raise StateError("seal_result_sha_invalid")
    if status not in {"completed", "aborted", "NOT RUN"}:
        raise StateError("seal_status_invalid")
    if not isinstance(experiment_status, str) or not experiment_status:
        raise StateError("seal_experiment_status_invalid")
    base = Path(state_dir)
    rows = read_registry(base)
    reserves = [
        row
        for row in rows
        if row.get("run_id") == run_id
        and row.get("record_type") == "reserve"
    ]
    if len(reserves) != 1:
        raise StateError(f"seal_without_reserve:{run_id}")
    if reserves[0].get("boot_id") != boot_id:
        raise StateError(f"seal_boot_mismatch:{run_id}")
    if any(
        row.get("run_id") == run_id and row.get("record_type") == "seal"
        for row in rows
    ):
        raise StateError(f"seal_already_exists:{run_id}")
    state = load_state(base)
    new_state = _bump_generation(base, state)
    p = paths(base)
    row = {
        "schema_version": REGISTRY_SCHEMA,
        "record_type": "seal",
        "generation": new_state["generation"],
        **{key: reserves[0][key] for key in (
            "run_id", "boot_id", "role", "model_id", "model_revision",
            "model_quantization", "context_size", "prompt_id",
            "prompt_sha256", "experiment_type", "run_kind",
        )},
        "result_sha256": result_sha256,
        "status": status,
        "experiment_status": experiment_status,
        "registered_at_utc": reserves[0]["registered_at_utc"],
        "sealed_at_utc": utc_now(),
    }
    with p["registry"].open("a+", encoding="utf-8") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            handle.seek(0, os.SEEK_END)
            handle.write(_canonical(row) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    _append_generation_entry(
        base,
        new_state,
        event="seal_run",
        boot_id=boot_id,
        run_id=run_id,
    )


def publish_run(
    state_dir: str | Path,
    *,
    run_id: str,
    boot_id: str,
    out_dir: str,
    result_sha256: str,
    result_file_sha256: str,
    jsonl_line_sha256: str,
) -> None:
    for value in (result_sha256, result_file_sha256, jsonl_line_sha256):
        if not isinstance(value, str) or len(value) != 64 or any(
            char not in "0123456789abcdef" for char in value
        ):
            raise StateError("publish_hash_invalid")
    if not isinstance(out_dir, str) or not out_dir:
        raise StateError("publish_out_dir_invalid")
    base = Path(state_dir)
    rows = read_registry(base)
    seals = [
        row
        for row in rows
        if row.get("run_id") == run_id and row.get("record_type") == "seal"
    ]
    if len(seals) != 1:
        raise StateError(f"publish_without_seal:{run_id}")
    seal = seals[0]
    if seal.get("boot_id") != boot_id:
        raise StateError(f"publish_boot_mismatch:{run_id}")
    if seal.get("result_sha256") != result_sha256:
        raise StateError(f"publish_result_sha_mismatch:{run_id}")
    existing = [
        row
        for row in rows
        if row.get("run_id") == run_id and row.get("record_type") == "publish"
    ]
    if existing:
        current = existing[0]
        if (
            current.get("result_sha256") == result_sha256
            and current.get("result_file_sha256") == result_file_sha256
            and current.get("jsonl_line_sha256") == jsonl_line_sha256
            and current.get("out_dir") == out_dir
        ):
            return
        raise StateError(f"publish_already_different:{run_id}")
    state = load_state(base)
    new_state = _bump_generation(base, state)
    p = paths(base)
    row = {
        "schema_version": REGISTRY_SCHEMA,
        "record_type": "publish",
        "generation": new_state["generation"],
        **{key: seal[key] for key in (
            "run_id", "boot_id", "role", "model_id", "model_revision",
            "model_quantization", "context_size", "prompt_id",
            "prompt_sha256", "experiment_type", "run_kind",
            "status", "experiment_status",
        )},
        "out_dir": out_dir,
        "result_sha256": result_sha256,
        "result_file_sha256": result_file_sha256,
        "jsonl_line_sha256": jsonl_line_sha256,
        "registered_at_utc": seal["registered_at_utc"],
        "published_at_utc": utc_now(),
    }
    with p["registry"].open("a+", encoding="utf-8") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            handle.seek(0, os.SEEK_END)
            handle.write(_canonical(row) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    _append_generation_entry(
        base,
        new_state,
        event="publish_run",
        boot_id=boot_id,
        run_id=run_id,
    )


def write_run_in_progress(
    state_dir: str | Path,
    *,
    run_id: str,
    boot_id: str,
    supervisor_pid: int,
    child_pid: int | None,
    child_pgid: int | None,
) -> None:
    base = Path(state_dir)
    state = load_state(base)
    new_state = _bump_generation(base, state)
    payload = {
        "schema_version": PROGRESS_SCHEMA,
        "state_id": state["state_id"],
        "generation": new_state["generation"],
        "run_id": run_id,
        "boot_id": boot_id,
        "supervisor_pid": supervisor_pid,
        "child_pid": child_pid,
        "child_pgid": child_pgid,
        "started_at_utc": utc_now(),
    }
    _atomic_write(
        paths(base)["progress"],
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
    )
    _append_generation_entry(
        base,
        new_state,
        event="run_in_progress",
        boot_id=boot_id,
        run_id=run_id,
    )


def clear_run_in_progress(state_dir: str | Path, *, run_id: str) -> None:
    base = Path(state_dir)
    row = read_run_in_progress(base)
    if row is None:
        return
    if row.get("run_id") != run_id:
        raise StateError("run_progress_foreign_run")
    state = load_state(base)
    new_state = _bump_generation(base, state)
    try:
        paths(base)["progress"].unlink()
    except FileNotFoundError:
        pass
    _append_generation_entry(
        base,
        new_state,
        event="run_finished",
        run_id=run_id,
    )


def write_emergency_block(
    state_dir: str | Path,
    *,
    reason: str,
    boot_id: str | None = None,
) -> None:
    base = Path(state_dir)
    p = paths(base)
    p["dir"].mkdir(parents=True, exist_ok=True)
    os.chmod(p["dir"], 0o700)
    payload = {
        "schema_version": EMERGENCY_SCHEMA,
        "reason": reason,
        "boot_id": boot_id,
        "created_at_utc": utc_now(),
    }
    try:
        state = load_state(base)
    except StateError:
        state = None
    if state is not None:
        new_state = _bump_generation(base, state)
        _atomic_write(
            p["emergency"],
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        )
        _append_generation_entry(
            base,
            new_state,
            event="emergency_block",
            reason=reason,
        )
        return
    _atomic_write(
        p["emergency"],
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
    )


def _pid_alive(pid: int | None) -> bool:
    if pid is None:
        return False
    if type(pid) is not int or pid <= 0:
        raise StateError("pid_invalid")
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError as exc:
        raise StateError("pid_check_failed") from exc
    return True


def clear_stale_run_in_progress(
    state_dir: str | Path,
    *,
    current_boot_id: str,
    confirm_no_processes: bool,
    process_alive: Any = _pid_alive,
) -> None:
    row = read_run_in_progress(state_dir)
    if row is None:
        return
    if not isinstance(row.get("boot_id"), str) or not row["boot_id"]:
        raise StateError("run_progress_boot_unknown")
    if row.get("boot_id") == current_boot_id:
        raise StateError("run_progress_is_current_boot")
    if not confirm_no_processes:
        raise StateError("recovery_requires_no_process_confirmation")
    if process_alive(row.get("child_pid")) or process_alive(
        row.get("supervisor_pid")
    ):
        raise StateError("recovery_process_still_alive")
    clear_run_in_progress(state_dir, run_id=row.get("run_id"))


def clear_stale_emergency_block(
    state_dir: str | Path,
    *,
    current_boot_id: str,
    confirm_no_processes: bool,
) -> None:
    row = read_emergency_block(state_dir)
    if row is None:
        return
    if not isinstance(row.get("boot_id"), str) or not row["boot_id"]:
        raise StateError("emergency_block_boot_unknown")
    if row.get("boot_id") == current_boot_id:
        raise StateError("emergency_block_is_current_boot")
    if not confirm_no_processes:
        raise StateError("recovery_requires_no_process_confirmation")
    state = load_state(state_dir)
    new_state = _bump_generation(state_dir, state)
    p = paths(state_dir)
    p["emergency"].unlink()
    _append_generation_entry(
        state_dir,
        new_state,
        event="stale_emergency_cleared",
        reason=row.get("reason"),
    )


@contextmanager
def run_lock(state_dir: str | Path) -> Iterator[None]:
    """Exclusive lock on the state directory inode, not on a deletable file."""
    base = Path(state_dir)
    if not base.is_dir():
        raise StateError("state_not_initialized")
    _check_private(base, directory=True)
    flags = os.O_RDONLY
    if hasattr(os, "O_DIRECTORY"):
        flags |= os.O_DIRECTORY
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        dir_fd = os.open(base, flags)
    except OSError as exc:
        raise StateError("state_dir_open_failed") from exc
    try:
        opened = os.fstat(dir_fd)
        if not stat.S_ISDIR(opened.st_mode):
            raise StateError("state_dir_not_directory")
        try:
            current = os.stat(base, follow_symlinks=False)
        except OSError as exc:
            raise StateError("state_dir_changed") from exc
        if (opened.st_dev, opened.st_ino) != (current.st_dev, current.st_ino):
            raise StateError("state_dir_changed")
        try:
            fcntl.flock(dir_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise LockBusy("another_run_in_progress") from exc
        lock_path = paths(base)["lock"]
        if lock_path.is_symlink():
            raise StateError("state_lock_symlink")
        with lock_path.open("a+", encoding="utf-8") as handle:
            handle.seek(0)
            handle.truncate()
            handle.write(f"{os.getpid()}\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(lock_path, 0o600)
        yield
    finally:
        try:
            fcntl.flock(dir_fd, fcntl.LOCK_UN)
        finally:
            os.close(dir_fd)
