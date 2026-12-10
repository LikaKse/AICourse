"""Day29 M2 orchestration: model verification, manifest, preflight, matrix.

This module cannot generate text.  Any request to run a model is refused while
``config.ALLOW_MODEL_RUNS`` is false; inference belongs to M3 after a separate
approval.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import config
import memory_guard
import models
import prompts

EXIT_OK = 0
EXIT_USAGE = 2
EXIT_NOT_VERIFIED = 5
EXIT_PREFLIGHT_FAILED = 4


class ExperimentError(RuntimeError):
    pass


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def load_control_questions(path: Path = config.DAY22_DATASET) -> list[dict]:
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    questions = payload.get("questions", [])
    if len(questions) != config.EXPECTED_QUESTIONS:
        raise ExperimentError(
            f"expected {config.EXPECTED_QUESTIONS} control questions, got {len(questions)}"
        )
    ids = [item["id"] for item in questions]
    if len(set(ids)) != len(ids):
        raise ExperimentError("control question ids are not unique")
    return questions


def load_evidence(path: Path = config.DAY28_RETRIEVAL, top_k: int = config.TOP_K) -> dict:
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if payload.get("run_id") != config.DAY28_RETRIEVAL_RUN_ID:
        raise ExperimentError(
            f"unexpected Day28 run id: {payload.get('run_id')!r}"
        )
    if payload.get("db_sha256_before") != config.EXPECTED_DB_SHA256:
        raise ExperimentError("Day28 retrieval DB SHA does not match the pinned value")

    evidence: dict[str, dict] = {}
    for item in payload.get("questions", []):
        seen: set[tuple[str, int, int]] = set()
        chunks: list[prompts.Evidence] = []
        for chunk in item.get("top20", []):
            key = (chunk["source"], int(chunk["char_start"]), int(chunk["char_end"]))
            if key in seen:
                continue
            seen.add(key)
            chunks.append(
                prompts.Evidence(
                    label=f"S{len(chunks) + 1}",
                    source=chunk["source"],
                    section=chunk["section"],
                    line_start=int(chunk["line_start"]),
                    line_end=int(chunk["line_end"]),
                    text=chunk["text"],
                )
            )
            if len(chunks) >= top_k:
                break
        if len(chunks) != top_k:
            raise ExperimentError(
                f"{item['question_id']}: expected {top_k} evidence chunks, "
                f"got {len(chunks)}"
            )
        evidence[item["question_id"]] = {
            "question": item["question"],
            "question_set": item.get("question_set"),
            "evidence": tuple(chunks),
        }
    return evidence


def build_matrix() -> list[dict]:
    ordered = sorted(config.MODEL_SPECS, key=lambda spec: spec.expected_size)
    matrix: list[dict] = []
    index = 0
    for spec in ordered:
        for context_size in config.CONTEXTS:
            for prompt_id in config.PROMPT_IDS:
                index += 1
                matrix.append(
                    {
                        "config_id": f"C{index:02d}",
                        "model_key": spec.key,
                        "model_label": spec.label,
                        "context_size": context_size,
                        "prompt_id": prompt_id,
                        "questions": config.EXPECTED_QUESTIONS,
                        "planned_runs": config.EXPECTED_QUESTIONS,
                    }
                )
    return matrix


def planned_runs() -> int:
    return sum(item["planned_runs"] for item in build_matrix())


def verify_all() -> list[models.ModelVerification]:
    verifications = [models.verify_model(spec) for spec in config.MODEL_SPECS]
    _cross_check_qwen(verifications)
    return verifications


def _find(verifications: list[models.ModelVerification], key: str):
    for item in verifications:
        if item.spec.key == key:
            return item
    return None


def _cross_check_qwen(verifications: list[models.ModelVerification]) -> None:
    """Q4 and Q8 must share architecture, tokenizer size and chat template."""

    q4 = _find(verifications, "qwen2.5-0.5b-instruct-q4_k_m")
    q8 = _find(verifications, "qwen2.5-0.5b-instruct-q8_0")
    if not q4 or not q8 or not q4.gguf or not q8.gguf:
        return
    checks = {
        "same_architecture": q4.gguf.architecture == q8.gguf.architecture,
        "same_vocab_size": q4.gguf.vocab_size == q8.gguf.vocab_size,
        "same_chat_template": (
            q4.gguf.chat_template_sha256 == q8.gguf.chat_template_sha256
        ),
        "same_model_name": q4.gguf.name == q8.gguf.name,
    }
    q4.cross_checks = {**checks, "reference": q8.spec.key}
    q8.cross_checks = {**checks, "reference": q4.spec.key}
    if not all(checks[key] for key in ("same_architecture", "same_vocab_size", "same_chat_template")):
        reason = "Qwen Q4/Q8 cross-check failed: " + json.dumps(
            checks, ensure_ascii=False, sort_keys=True
        )
        for item in (q4, q8):
            item.status = models.STATUS_BLOCKED
            item.blocked_reason = reason
    else:
        for item in (q4, q8):
            item.unknown_reason = None


def overall_status(verifications: list[models.ModelVerification]) -> str:
    statuses = {item.status for item in verifications}
    if models.STATUS_BLOCKED in statuses:
        return models.STATUS_BLOCKED
    if models.STATUS_UNKNOWN in statuses:
        return models.STATUS_UNKNOWN
    return models.STATUS_VERIFIED


def runtime_payload() -> dict:
    return {
        "build": config.RUNTIME_BUILD,
        "commit": config.RUNTIME_COMMIT,
        "platform": "macOS x86_64",
        "llama_cli": {
            "path": config.relative_to_repo(config.LLAMA_CLI),
            "expected_sha256": config.LLAMA_CLI_SHA256,
            "actual_sha256": (
                models.sha256_file(config.LLAMA_CLI)
                if config.LLAMA_CLI.is_file()
                else None
            ),
        },
        "llama_tokenize": {
            "path": config.relative_to_repo(config.LLAMA_TOKENIZE),
            "expected_sha256": config.LLAMA_TOKENIZE_SHA256,
            "actual_sha256": (
                models.sha256_file(config.LLAMA_TOKENIZE)
                if config.LLAMA_TOKENIZE.is_file()
                else None
            ),
        },
    }


def build_manifest(verifications: list[models.ModelVerification]) -> dict:
    evidence_sha = (
        models.sha256_file(config.DAY28_RETRIEVAL)
        if config.DAY28_RETRIEVAL.is_file()
        else None
    )
    return {
        "schema_version": "day29-m2-model-manifest",
        "generated_at_utc": utc_now(),
        "project": "gemini-task29",
        "stage": "M2",
        "note": "Static verification only; no model was loaded, no inference was run.",
        "runtime": runtime_payload(),
        "day28_evidence": {
            "run_id": config.DAY28_RETRIEVAL_RUN_ID,
            "path": config.relative_to_repo(config.DAY28_RETRIEVAL),
            "sha256": evidence_sha,
            "db_sha256": config.EXPECTED_DB_SHA256,
            "reused_read_only": True,
        },
        "matrix": {
            "configs": config.EXPECTED_MATRIX_CONFIGS,
            "questions_per_config": config.EXPECTED_QUESTIONS,
            "planned_runs": config.PLANNED_RUNS,
            "contexts": list(config.CONTEXTS),
            "prompt_ids": list(config.PROMPT_IDS),
        },
        "models": [item.to_dict() for item in verifications],
        "overall_status": overall_status(verifications),
        "m2_ready": overall_status(verifications) == models.STATUS_VERIFIED,
    }


def write_manifest(manifest: dict, path: Path = config.MANIFEST_PATH) -> Path:
    target = config.ensure_writable(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return target


def refuse_generation(reason: str) -> int:
    print(
        f"[day29-m2] REFUSED: {reason}. M2 is preparation only; "
        "M3 smoke tests require separate approval.",
        file=sys.stderr,
    )
    return EXIT_USAGE


def _print_json(payload) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Day29 M2 preparation (no inference)")
    parser.add_argument("--verify", action="store_true", help="verify all three models")
    parser.add_argument("--write-manifest", action="store_true", help="write model_manifest.json")
    parser.add_argument("--preflight", action="store_true", help="read-only memory/disk preflight")
    parser.add_argument("--report", action="store_true", help="preflight always exits 0")
    parser.add_argument("--matrix", action="store_true", help="print the 12-config matrix")
    parser.add_argument("--json", action="store_true", help="JSON output")
    parser.add_argument("--run", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--generate", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--smoke", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)

    if args.run or args.generate or args.smoke:
        return refuse_generation("model execution is disabled in M2")

    if args.matrix:
        matrix = build_matrix()
        payload = {
            "configs": len(matrix),
            "planned_runs": planned_runs(),
            "matrix": matrix,
        }
        if args.json:
            _print_json(payload)
        else:
            print(f"configs={payload['configs']} planned_runs={payload['planned_runs']}")
            for item in matrix:
                print(
                    f"{item['config_id']} {item['model_key']} "
                    f"ctx={item['context_size']} {item['prompt_id']}"
                )
        return EXIT_OK

    if args.preflight:
        report = memory_guard.preflight()
        _print_json(report)
        return EXIT_OK if report["ok"] else EXIT_PREFLIGHT_FAILED

    if args.verify:
        verifications = verify_all()
        manifest = build_manifest(verifications)
        if args.json:
            _print_json(manifest)
        else:
            for item in verifications:
                spec = item.spec
                print(
                    f"[{item.status}] {spec.key}: size={item.local_size} "
                    f"sha256={item.local_sha256}"
                )
                if item.blocked_reason:
                    print(f"  blocked: {item.blocked_reason}")
                if item.unknown_reason:
                    print(f"  unknown: {item.unknown_reason}")
            print(f"overall_status={manifest['overall_status']} m2_ready={manifest['m2_ready']}")
        if args.write_manifest:
            path = write_manifest(manifest)
            print(f"[manifest] wrote {path}")
        return EXIT_OK if manifest["m2_ready"] else EXIT_NOT_VERIFIED

    parser.print_help()
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
