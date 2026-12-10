"""M4.17 deterministic single-owner concurrency tests (F6).

The mock contexts live in the test thread, never in the worker threads: nested
per-thread patch contexts used to restore ``smoke.run_one`` out of order and
made the frozen M4.15 copy flaky (see M4.16 F6).  No model or real run
directory is used.
"""

from __future__ import annotations

import json
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import config
import matrix

PROJECT = config.PROJECT_ROOT


def verified(spec):
    return SimpleNamespace(
        spec=spec,
        status=matrix.models.STATUS_VERIFIED,
        local_sha256=spec.expected_sha256,
        blocked_reason=None,
    )


def cell(run_id: str = "C01_q01") -> dict:
    return {
        "run_id": run_id,
        "config_id": "C01",
        "model_key": config.MODEL_SPECS[0].key,
        "context_size": 1024,
        "prompt_id": "P1",
        "question_id": run_id.split("_", 1)[-1],
        "top_k": 1,
        "prompt_tokens": 10,
        "prompt_tokens_measured": 10,
        "output_reserve": 192,
        "total_required": 202,
        "prompt_budget": 832,
        "prompt_sha256": "a" * 64,
        "status": "planned",
        "reason": None,
    }


def row(value: dict, plan_digest: str) -> dict:
    return {
        "run_id": value["run_id"],
        "config_id": value["config_id"],
        "model_key": value["model_key"],
        "context_size": value["context_size"],
        "prompt_id": value["prompt_id"],
        "question_id": value["question_id"],
        "top_k": value["top_k"],
        "plan_sha256": plan_digest,
        "prompt_sha256": value["prompt_sha256"],
        "status": "completed_valid",
        "exit_code": 0,
        "guard": {"stop_requested": False, "termination": None},
    }


def write_artifacts(run_dir: Path, value: dict) -> None:
    base = run_dir / value["config_id"] / value["run_id"]
    base.mkdir(parents=True, exist_ok=True)
    (base / "answer.txt").write_text("ok\n", encoding="utf-8")
    (base / "stdout.txt").write_text("ok\n", encoding="utf-8")
    (base / "stderr.txt").write_text("", encoding="utf-8")
    (base / "metrics.json").write_text(
        json.dumps({"answer": "ok", "answer_chars": 2, "status": "completed_valid"}),
        encoding="utf-8",
    )


def prepare(run_dir: Path, plan: dict, completed: list[dict] | None = None) -> str:
    completed = completed or []
    digest = matrix.plan_sha256(plan)
    run_dir.mkdir(parents=True)
    (run_dir / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
    (run_dir / "run_meta.json").write_text(
        json.dumps(
            {
                "schema_version": matrix.RUN_META_SCHEMA,
                "created_at_utc": "2026-01-01T00:00:00Z",
                "plan_sha256": digest,
                "plan_file_sha256": __import__("hashlib").sha256(
                    (run_dir / "plan.json").read_bytes()
                ).hexdigest(),
                "source_plan_sha256": None,
                "plan_version": plan.get("plan_version"),
            }
        ),
        encoding="utf-8",
    )
    rows = []
    for value in completed:
        rows.append(row(value, digest))
        write_artifacts(run_dir, value)
    (run_dir / "runs.jsonl").write_text(
        "".join(json.dumps(item) + "\n" for item in rows), encoding="utf-8"
    )
    return digest


class ConcurrencyF6(unittest.TestCase):
    def test_two_fresh_runs_single_owner(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            run_dir = Path(tmpdir) / "run"
            value = cell()
            plan = {"cells": [value], "model_sha256": {}}
            digest = matrix.plan_sha256(plan)
            results: list[object] = []
            spawned: list[str] = []
            barrier = threading.Barrier(2, timeout=10)

            def fake(*args, **kwargs):
                spawned.append(args[0]["id"])
                write_artifacts(run_dir, value)
                return row(value, digest)

            def work():
                try:
                    barrier.wait()
                    results.append(matrix.run_matrix(plan, run_dir))
                except BaseException as exc:  # pragma: no cover - diagnostic
                    results.append(type(exc).__name__)

            with mock.patch.object(matrix.models, "verify_model", side_effect=verified), \
                 mock.patch.object(
                     matrix.memory_guard,
                     "preflight",
                     return_value={"ok": True, "checks": [], "violations": []},
                 ), \
                 mock.patch.object(matrix.smoke, "run_one", side_effect=fake):
                threads = [threading.Thread(target=work) for _ in range(2)]
                for thread in threads:
                    thread.start()
                for thread in threads:
                    thread.join(timeout=15)

            self.assertIn(0, results)
            self.assertIn(2, results)
            self.assertEqual(spawned, ["C01_q01"])
            self.assertEqual(
                len((run_dir / "runs.jsonl").read_text(encoding="utf-8").splitlines()),
                1,
            )

    def test_two_resumes_single_owner(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            run_dir = Path(tmpdir) / "run"
            done, pending = cell("C01_q01"), cell("C01_q02")
            plan = {"cells": [done, pending], "model_sha256": {}}
            digest = prepare(run_dir, plan, completed=[done])
            entered = threading.Event()
            release = threading.Event()
            spawned: list[str] = []
            results: list[int] = []

            def fake(*args, **kwargs):
                entered.set()
                release.wait(timeout=5)
                write_artifacts(run_dir, pending)
                spawned.append(pending["run_id"])
                return row(pending, digest)

            def work():
                results.append(matrix.run_matrix(plan, run_dir, resume=True))

            with mock.patch.object(matrix.models, "verify_model", side_effect=verified), \
                 mock.patch.object(
                     matrix.memory_guard,
                     "preflight",
                     return_value={"ok": True, "checks": [], "violations": []},
                 ), \
                 mock.patch.object(matrix.smoke, "run_one", side_effect=fake):
                first = threading.Thread(target=work)
                first.start()
                self.assertTrue(entered.wait(timeout=5))
                second = threading.Thread(target=work)
                second.start()
                second.join(timeout=5)
                release.set()
                first.join(timeout=10)

            self.assertEqual(sorted(results), [0, 2])
            self.assertEqual(spawned, ["C01_q02"])
            rows = [
                json.loads(line)
                for line in (run_dir / "runs.jsonl").read_text(encoding="utf-8").splitlines()
            ]
            self.assertEqual(sum(1 for item in rows if item["run_id"] == "C01_q02"), 1)


if __name__ == "__main__":
    unittest.main()
