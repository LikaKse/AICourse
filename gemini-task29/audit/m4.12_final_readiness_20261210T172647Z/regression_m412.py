"""Independent M4.12 readiness regression tests.

Offline only.  Every runner path uses mocked model verification, mocked
preflight and mocked ``smoke.run_one``; no model, tokenizer or matrix CLI is
started.
"""

from __future__ import annotations

import copy
import hashlib
import json
import shutil
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import config
import matrix

M49_PLAN = config.PROJECT_ROOT / "results" / "m4.9_plan_20261210T170825Z" / "plan.json"
M49_SHA = "a69ab73faf5eaa87a54bb91f602ca256645903f8f606461395eacf901bcba651"
M49_MANIFEST_SHA = "a38fe88e8f0aaf5ae7d10abe9c58763d51156a78de420c55bd64e5276566dc42"
HISTORICAL = {
    "results/m3_plan.json": "e6fd61b42f9cfdb9f6eda21578755b1dc26882498902fe3edef92e11a9b08ae8",
    "results/m3_matrix_20261210T140607Z/runs.jsonl": "e8b4a27d40ae31705a14a8ce82d5af54602e1c0a8cdf67bd5d65da6e47530bab",
    "results/m3_matrix_20261210T140607Z/progress.json": "ad973b8e4e0f2485a02ac5666806f61c52fd43b5fd3b49600f6612004c3ce584",
    "results/m3_matrix_20261210T140607Z/resume_meta.json": "50038e5ad978b4b37de4637fa38ede1dedb3d48fa4e7f9553c7aa56e80b8d926",
}


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verifications():
    return [
        SimpleNamespace(
            spec=spec,
            status=matrix.models.STATUS_VERIFIED,
            local_sha256=spec.expected_sha256,
            blocked_reason=None,
        )
        for spec in config.MODEL_SPECS
    ]


def make_cell(
    run_id: str = "C01_q01",
    *,
    status: str = "planned",
    config_id: str = "C01",
    context_size: int = 1024,
    question_id: str = "q01",
    prompt_id: str = "P1",
    model_key: str = "model",
) -> dict:
    budget = context_size - 192
    tokens = budget + 1 if status == "context_overflow" else 10
    return {
        "run_id": run_id,
        "config_id": config_id,
        "model_key": model_key,
        "context_size": context_size,
        "prompt_id": prompt_id,
        "question_id": question_id,
        "top_k": 1,
        "prompt_tokens": tokens,
        "prompt_tokens_measured": tokens,
        "output_reserve": 192,
        "total_required": tokens + 192,
        "prompt_budget": budget,
        "prompt_sha256": "a" * 64,
        "status": status,
        "reason": "overflow" if status == "context_overflow" else None,
    }


def row_for(cell: dict, plan_sha: str, *, answer: str = "ok", status: str = "completed", exit_code: int = 0) -> dict:
    return {
        "run_id": cell["run_id"],
        "config_id": cell["config_id"],
        "model_key": cell["model_key"],
        "context_size": cell["context_size"],
        "prompt_id": cell["prompt_id"],
        "question_id": cell["question_id"],
        "top_k": cell["top_k"],
        "plan_sha256": plan_sha,
        "prompt_sha256": cell["prompt_sha256"],
        "status": status,
        "exit_code": exit_code,
        "guard": {"stop_reason": None},
        "quality": {
            "is_correct": True,
            "evidence_copy_suspected": False,
            "needs_manual_review": False,
        },
        "ttft_ms": 10.0,
        "prompt_tokens": 5,
        "completion_tokens": 5,
        "generation_tokens_per_s": 1.0,
        "peak_rss_kb": 1000,
    }


def write_artifacts(run_dir: Path, row: dict, answer: str = "ok") -> None:
    base = run_dir / row["config_id"] / row["run_id"]
    base.mkdir(parents=True, exist_ok=True)
    (base / "answer.txt").write_text(answer + "\n", encoding="utf-8")
    (base / "stdout.txt").write_text("stdout\n", encoding="utf-8")
    (base / "stderr.txt").write_text("", encoding="utf-8")
    (base / "metrics.json").write_text(
        json.dumps({"answer": answer, "answer_chars": len(answer), "status": "completed_valid"}) + "\n",
        encoding="utf-8",
    )


class PlanSelectionM412(unittest.TestCase):
    def test_run_requires_plan_path(self) -> None:
        with mock.patch.object(matrix, "run_matrix") as run:
            self.assertEqual(matrix.main(["--run", "--approved"]), 2)
            run.assert_not_called()

    def test_resume_requires_plan_path(self) -> None:
        with tempfile.TemporaryDirectory(dir=config.PROJECT_ROOT) as tmp:
            with mock.patch.object(matrix, "run_matrix") as run:
                self.assertEqual(
                    matrix.main(["--run", "--approved", "--resume", tmp]), 2
                )
                run.assert_not_called()

    def test_wrong_sha_blocks_before_run(self) -> None:
        with mock.patch.object(matrix, "run_matrix") as run:
            self.assertEqual(
                matrix.main(
                    ["--run", "--approved", "--plan-path", str(M49_PLAN), "--plan-sha256", "0" * 64]
                ),
                2,
            )
            run.assert_not_called()

    def test_historical_plan_is_not_a_fallback(self) -> None:
        with mock.patch.object(matrix, "run_matrix") as run:
            self.assertEqual(matrix.main(["--run", "--approved"]), 2)
            run.assert_not_called()
        with self.assertRaises(matrix.PlanValidationError):
            matrix.load_verified_plan(matrix.HISTORICAL_PLAN_PATH)

    def test_m49_plan_accepted_without_modifying_source(self) -> None:
        before = sha(M49_PLAN)
        plan, got = matrix.load_verified_plan(M49_PLAN)
        after = sha(M49_PLAN)
        self.assertEqual(before, after)
        self.assertEqual(got, M49_SHA)
        self.assertEqual(plan["counts"], {"cells": 120, "planned": 94, "context_overflow": 26})

    def test_manifest_sha_used(self) -> None:
        manifest = json.loads((M49_PLAN.parent / "manifest.json").read_text())
        _, got = matrix.load_verified_plan(M49_PLAN)
        self.assertEqual(got, manifest["plan_sha256"])

    def test_corrupt_manifest_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory(dir=config.PROJECT_ROOT) as tmp:
            target = Path(tmp) / "plan.json"
            shutil.copyfile(M49_PLAN, target)
            (Path(tmp) / "manifest.json").write_text("{broken", encoding="utf-8")
            with self.assertRaises(matrix.PlanValidationError):
                matrix.load_verified_plan(target)

    def test_missing_manifest_with_explicit_sha_must_fail_closed(self) -> None:
        with tempfile.TemporaryDirectory(dir=config.PROJECT_ROOT) as tmp:
            target = Path(tmp) / "plan.json"
            shutil.copyfile(M49_PLAN, target)
            with self.assertRaises(matrix.PlanValidationError):
                matrix.load_verified_plan(target, M49_SHA)


class OverflowM412(unittest.TestCase):
    def test_all_120_overflow_never_spawns(self) -> None:
        plan = json.loads(M49_PLAN.read_text(encoding="utf-8"))
        spawns: list[str] = []
        with tempfile.TemporaryDirectory(dir=config.PROJECT_ROOT) as tmp:
            run_dir = Path(tmp) / "run"
            digest = matrix.plan_sha256(plan)

            def fake_run(*args, **kwargs):
                run = args[0]
                cell = next(c for c in plan["cells"] if c["run_id"] == run["id"])
                spawns.append(cell["run_id"])
                row = row_for(cell, digest)
                write_artifacts(run_dir, row)
                return row

            with mock.patch.object(matrix.models, "verify_model", side_effect=verifications()):
                with mock.patch.object(
                    matrix.memory_guard, "preflight",
                    return_value={"ok": True, "checks": [], "violations": []},
                ):
                    with mock.patch.object(matrix.smoke, "run_one", side_effect=fake_run):
                        code = matrix.run_matrix(plan, run_dir)
            self.assertEqual(code, 0)
            overflow = {c["run_id"] for c in plan["cells"] if c["status"] == "context_overflow"}
            planned = {c["run_id"] for c in plan["cells"] if c["status"] == "planned"}
            self.assertEqual(len(spawns), 94)
            self.assertEqual(set(spawns), planned)
            self.assertFalse(set(spawns) & overflow)
            rows = [json.loads(line) for line in (run_dir / "runs.jsonl").read_text().splitlines()]
            self.assertEqual(len(rows), 120)
            overflow_rows = [r for r in rows if r["status"] == "context_overflow"]
            self.assertEqual(len(overflow_rows), 26)
            self.assertTrue(all(r["plan_sha256"] == digest for r in overflow_rows))
            self.assertTrue(all(r["prompt_sha256"] for r in overflow_rows))
            summary = json.loads((run_dir / "summary.json").read_text())
            self.assertEqual(summary["context_overflow"], 26)
            self.assertEqual(summary["completed_valid"], 94)

    def test_resume_cannot_turn_overflow_into_planned(self) -> None:
        cell = make_cell("C01_q01", status="context_overflow")
        plan = {"cells": [cell], "model_sha256": {}}
        with tempfile.TemporaryDirectory(dir=config.PROJECT_ROOT) as tmp:
            run_dir = Path(tmp) / "run"
            with mock.patch.object(matrix.models, "verify_model", side_effect=verifications()):
                with mock.patch.object(
                    matrix.memory_guard, "preflight",
                    return_value={"ok": True, "checks": [], "violations": []},
                ):
                    with mock.patch.object(matrix.smoke, "run_one") as run_one:
                        self.assertEqual(matrix.run_matrix(plan, run_dir), 0)
                        self.assertEqual(run_one.call_count, 0)
            before = (run_dir / "runs.jsonl").read_bytes()
            altered = copy.deepcopy(plan)
            altered["cells"][0]["status"] = "planned"
            altered["cells"][0]["prompt_tokens"] = 10
            altered["cells"][0]["prompt_tokens_measured"] = 10
            altered["cells"][0]["total_required"] = 202
            altered["cells"][0]["reason"] = None
            with mock.patch.object(matrix.models, "verify_model", side_effect=verifications()):
                with mock.patch.object(
                    matrix.memory_guard, "preflight",
                    return_value={"ok": True, "checks": [], "violations": []},
                ):
                    with mock.patch.object(matrix.smoke, "run_one") as run_one:
                        code = matrix.run_matrix(altered, run_dir, resume=True)
            self.assertEqual(code, 2)
            self.assertEqual(run_one.call_count, 0)
            self.assertEqual((run_dir / "runs.jsonl").read_bytes(), before)


class GuardM412(unittest.TestCase):
    def _run(self, plan: dict, preflight, rows, **kwargs):
        run_dir = kwargs.pop("run_dir", None)
        events = kwargs.pop("events", None)
        if run_dir is None:
            self._tmp = tempfile.TemporaryDirectory(dir=config.PROJECT_ROOT)
            self.addCleanup(self._tmp.cleanup)
            run_dir = Path(self._tmp.name) / "run"
        digest = matrix.plan_sha256(plan)
        pending = list(rows)

        def fake_run(*args, **kwargs):
            if events is not None:
                events.append("spawn")
            run = args[0]
            row = pending.pop(0)
            if row.get("status") in {"completed", "completed_valid"}:
                write_artifacts(run_dir, row)
            return row

        with mock.patch.object(matrix.models, "verify_model", side_effect=verifications()):
            with mock.patch.object(matrix.memory_guard, "preflight", side_effect=preflight):
                with mock.patch.object(matrix.smoke, "run_one", side_effect=fake_run) as run_one:
                    try:
                        code = matrix.run_matrix(plan, run_dir, **kwargs)
                        error = None
                    except BaseException as exc:  # probe/assert no spawn on exception
                        code = None
                        error = exc
        return code, error, run_dir, run_one

    def test_preflight_before_each_planned_cell(self) -> None:
        c1, c2 = make_cell("C01_q01"), make_cell("C01_q02")
        plan = {"cells": [c1, c2], "model_sha256": {}}
        digest = matrix.plan_sha256(plan)
        events: list[str] = []

        def preflight(*args, **kwargs):
            events.append("guard")
            return {"ok": True, "checks": [], "violations": []}

        rows = [row_for(c1, digest), row_for(c2, digest)]
        code, error, _run_dir, run_one = self._run(plan, preflight, rows, events=events)
        self.assertIsNone(error)
        self.assertEqual(code, 0)
        self.assertEqual(run_one.call_count, 2)
        self.assertEqual(events, ["guard", "guard", "spawn", "guard", "spawn"])

    def test_fail_before_first_cell_blocks_spawn(self) -> None:
        plan = {"cells": [make_cell()], "model_sha256": {}}
        preflight = [
            {"ok": True, "checks": [], "violations": []},
            {"ok": False, "checks": [], "violations": ["swap_free"]},
        ]
        code, error, run_dir, run_one = self._run(plan, preflight, [])
        self.assertIsNone(error)
        self.assertEqual(code, 1)
        self.assertEqual(run_one.call_count, 0)
        self.assertFalse((run_dir / "runs.jsonl").exists())
        stopped = json.loads((run_dir / "stopped.json").read_text())
        self.assertEqual(stopped["stage"], "preflight")

    def test_fail_between_cells_stops_without_second_spawn(self) -> None:
        c1, c2 = make_cell("C01_q01"), make_cell("C01_q02")
        plan = {"cells": [c1, c2], "model_sha256": {}}
        digest = matrix.plan_sha256(plan)
        preflight = [
            {"ok": True, "checks": [], "violations": []},
            {"ok": True, "checks": [], "violations": []},
            {"ok": False, "checks": [], "violations": ["available_mib"]},
        ]
        code, error, run_dir, run_one = self._run(plan, preflight, [row_for(c1, digest)])
        self.assertIsNone(error)
        self.assertEqual(code, 1)
        self.assertEqual(run_one.call_count, 1)
        self.assertEqual(len((run_dir / "runs.jsonl").read_text().splitlines()), 1)

    def test_preflight_exception_blocks_spawn_and_row(self) -> None:
        plan = {"cells": [make_cell()], "model_sha256": {}}
        preflight = [
            {"ok": True, "checks": [], "violations": []},
            RuntimeError("preflight failed to execute"),
        ]
        code, error, run_dir, run_one = self._run(plan, preflight, [])
        self.assertIsNotNone(error)
        self.assertIsNone(code)
        self.assertEqual(run_one.call_count, 0)
        self.assertFalse((run_dir / "runs.jsonl").exists())

    def test_sigint_propagates_without_false_success_row(self) -> None:
        plan = {"cells": [make_cell()], "model_sha256": {}}
        preflight = [
            {"ok": True, "checks": [], "violations": []},
            {"ok": True, "checks": [], "violations": []},
        ]
        with tempfile.TemporaryDirectory(dir=config.PROJECT_ROOT) as tmp:
            run_dir = Path(tmp) / "run"
            with mock.patch.object(matrix.models, "verify_model", side_effect=verifications()):
                with mock.patch.object(matrix.memory_guard, "preflight", side_effect=preflight):
                    with mock.patch.object(matrix.smoke, "run_one", side_effect=KeyboardInterrupt()):
                        with self.assertRaises(KeyboardInterrupt):
                            matrix.run_matrix(plan, run_dir)
            self.assertFalse((run_dir / "runs.jsonl").exists())

    def test_timeout_is_recorded_once_and_not_retried(self) -> None:
        c1, c2 = make_cell("C01_q01"), make_cell("C01_q02")
        plan = {"cells": [c1, c2], "model_sha256": {}}
        digest = matrix.plan_sha256(plan)
        timeout = row_for(c1, digest, status="timeout")
        timeout["timed_out"] = True
        timeout["guard"] = {"stop_reason": None, "stop_requested": True, "termination": {"status": "terminated"}}
        preflight = [
            {"ok": True, "checks": [], "violations": []},
            {"ok": True, "checks": [], "violations": []},
        ]
        code, error, run_dir, run_one = self._run(plan, preflight, [timeout])
        self.assertIsNone(error)
        self.assertEqual(code, 1)
        self.assertEqual(run_one.call_count, 1)
        self.assertEqual(len((run_dir / "runs.jsonl").read_text().splitlines()), 1)

    def test_nonzero_exit_is_recorded_once_and_not_retried(self) -> None:
        c1, c2 = make_cell("C01_q01"), make_cell("C01_q02")
        plan = {"cells": [c1, c2], "model_sha256": {}}
        digest = matrix.plan_sha256(plan)
        failed = row_for(c1, digest, status="failed", exit_code=1)
        failed["failure_reason"] = "nonzero_exit"
        preflight = [
            {"ok": True, "checks": [], "violations": []},
            {"ok": True, "checks": [], "violations": []},
        ]
        code, error, run_dir, run_one = self._run(plan, preflight, [failed])
        self.assertIsNone(error)
        self.assertEqual(code, 1)
        self.assertEqual(run_one.call_count, 1)
        self.assertEqual(len((run_dir / "runs.jsonl").read_text().splitlines()), 1)

    def test_sigterm_stop_event_prevents_spawn(self) -> None:
        plan = {"cells": [make_cell()], "model_sha256": {}}
        event = threading.Event()
        event.set()
        preflight = [{"ok": True, "checks": [], "violations": []}]
        code, error, run_dir, run_one = self._run(plan, preflight, [], stop_event=event)
        self.assertIsNone(error)
        self.assertEqual(code, 130)
        self.assertEqual(run_one.call_count, 0)
        self.assertFalse((run_dir / "runs.jsonl").exists())


class ResumeM412(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(dir=config.PROJECT_ROOT)
        self.addCleanup(self.tmp.cleanup)
        self.run_dir = Path(self.tmp.name) / "run"

    def _create(self, plan: dict, rows: list[dict], answers: list[str] | None = None) -> None:
        digest = matrix.plan_sha256(plan)
        pending = list(rows)
        answers = answers or ["ok"] * len(rows)

        def fake_run(*args, **kwargs):
            row = pending.pop(0)
            write_artifacts(self.run_dir, row, answers[len(rows) - len(pending) - 1])
            return row

        with mock.patch.object(matrix.models, "verify_model", side_effect=verifications()):
            with mock.patch.object(
                matrix.memory_guard, "preflight",
                return_value={"ok": True, "checks": [], "violations": []},
            ):
                with mock.patch.object(matrix.smoke, "run_one", side_effect=fake_run):
                    code = matrix.run_matrix(plan, self.run_dir)
        self.assertEqual(code, 0)

    def _resume(self, plan: dict, *, source_sha=None, spawn=None):
        with mock.patch.object(matrix.models, "verify_model", side_effect=verifications()):
            with mock.patch.object(
                matrix.memory_guard, "preflight",
                return_value={"ok": True, "checks": [], "violations": []},
            ):
                with mock.patch.object(matrix.smoke, "run_one", side_effect=spawn) as run_one:
                    return matrix.run_matrix(plan, self.run_dir, resume=True, source_plan_sha256=source_sha), run_one

    def test_correct_resume_skips_completed_and_adds_no_journal_row(self) -> None:
        cell = make_cell()
        plan = {"cells": [cell], "model_sha256": {}}
        self._create(plan, [row_for(cell, matrix.plan_sha256(plan))])
        before = (self.run_dir / "runs.jsonl").read_bytes()
        code, run_one = self._resume(plan)
        self.assertEqual(code, 0)
        self.assertEqual(run_one.call_count, 0)
        self.assertEqual((self.run_dir / "runs.jsonl").read_bytes(), before)

    def _assert_resume_fail(self, plan: dict, *, source_sha=None) -> None:
        before = (self.run_dir / "runs.jsonl").read_bytes()
        code, run_one = self._resume(plan, source_sha=source_sha)
        self.assertEqual(code, 2)
        self.assertEqual(run_one.call_count, 0)
        self.assertEqual((self.run_dir / "runs.jsonl").read_bytes(), before)

    def test_wrong_plan_meta_sha(self) -> None:
        cell = make_cell(); plan = {"cells": [cell], "model_sha256": {}}
        self._create(plan, [row_for(cell, matrix.plan_sha256(plan))])
        meta = json.loads((self.run_dir / "run_meta.json").read_text())
        meta["plan_sha256"] = "0" * 64
        (self.run_dir / "run_meta.json").write_text(json.dumps(meta), encoding="utf-8")
        self._assert_resume_fail(plan)

    def test_wrong_plan_file_sha(self) -> None:
        cell = make_cell(); plan = {"cells": [cell], "model_sha256": {}}
        self._create(plan, [row_for(cell, matrix.plan_sha256(plan))])
        meta = json.loads((self.run_dir / "run_meta.json").read_text())
        meta["plan_file_sha256"] = "0" * 64
        (self.run_dir / "run_meta.json").write_text(json.dumps(meta), encoding="utf-8")
        self._assert_resume_fail(plan)

    def test_wrong_prompt_sha(self) -> None:
        cell = make_cell(); plan = {"cells": [cell], "model_sha256": {}}
        self._create(plan, [row_for(cell, matrix.plan_sha256(plan))])
        row = json.loads((self.run_dir / "runs.jsonl").read_text())
        row["prompt_sha256"] = "0" * 64
        (self.run_dir / "runs.jsonl").write_text(json.dumps(row) + "\n", encoding="utf-8")
        self._assert_resume_fail(plan)

    def test_wrong_plan_sha_in_row(self) -> None:
        cell = make_cell(); plan = {"cells": [cell], "model_sha256": {}}
        self._create(plan, [row_for(cell, matrix.plan_sha256(plan))])
        row = json.loads((self.run_dir / "runs.jsonl").read_text())
        row["plan_sha256"] = "0" * 64
        (self.run_dir / "runs.jsonl").write_text(json.dumps(row) + "\n", encoding="utf-8")
        self._assert_resume_fail(plan)

    def test_wrong_run_id(self) -> None:
        cell = make_cell(); plan = {"cells": [cell], "model_sha256": {}}
        self._create(plan, [row_for(cell, matrix.plan_sha256(plan))])
        row = json.loads((self.run_dir / "runs.jsonl").read_text())
        row["run_id"] = "C99_q99"
        (self.run_dir / "runs.jsonl").write_text(json.dumps(row) + "\n", encoding="utf-8")
        self._assert_resume_fail(plan)

    def test_wrong_config_and_identity_fields(self) -> None:
        for key, value in (
            ("config_id", "C99"),
            ("model_key", "other"),
            ("context_size", 2048),
            ("question_id", "q99"),
            ("prompt_id", "P9"),
        ):
            with self.subTest(key=key):
                with tempfile.TemporaryDirectory(dir=config.PROJECT_ROOT) as tmp:
                    self.run_dir = Path(tmp) / "run"
                    cell = make_cell(); plan = {"cells": [cell], "model_sha256": {}}
                    self._create(plan, [row_for(cell, matrix.plan_sha256(plan))])
                    row = json.loads((self.run_dir / "runs.jsonl").read_text())
                    row[key] = value
                    (self.run_dir / "runs.jsonl").write_text(json.dumps(row) + "\n", encoding="utf-8")
                    self._assert_resume_fail(plan)

    def test_corrupt_jsonl(self) -> None:
        cell = make_cell(); plan = {"cells": [cell], "model_sha256": {}}
        self._create(plan, [row_for(cell, matrix.plan_sha256(plan))])
        (self.run_dir / "runs.jsonl").write_text("{broken\n", encoding="utf-8")
        self._assert_resume_fail(plan)

    def test_missing_run_meta(self) -> None:
        cell = make_cell(); plan = {"cells": [cell], "model_sha256": {}}
        self._create(plan, [row_for(cell, matrix.plan_sha256(plan))])
        (self.run_dir / "run_meta.json").unlink()
        self._assert_resume_fail(plan)

    def test_corrupt_run_meta(self) -> None:
        cell = make_cell(); plan = {"cells": [cell], "model_sha256": {}}
        self._create(plan, [row_for(cell, matrix.plan_sha256(plan))])
        (self.run_dir / "run_meta.json").write_text("{broken", encoding="utf-8")
        self._assert_resume_fail(plan)

    def test_source_plan_sha_mismatch(self) -> None:
        cell = make_cell(); plan = {"cells": [cell], "model_sha256": {}}
        self._create(plan, [row_for(cell, matrix.plan_sha256(plan))])
        self._assert_resume_fail(plan, source_sha="0" * 64)

    def test_duplicate_run_id_must_fail_closed(self) -> None:
        cell = make_cell(); plan = {"cells": [cell], "model_sha256": {}}
        self._create(plan, [row_for(cell, matrix.plan_sha256(plan))])
        line = (self.run_dir / "runs.jsonl").read_text().strip()
        (self.run_dir / "runs.jsonl").write_text(line + "\n" + line + "\n", encoding="utf-8")
        self._assert_resume_fail(plan)

    def test_truncated_journal_with_artifacts_must_not_rerun(self) -> None:
        c1, c2 = make_cell("C01_q01"), make_cell("C01_q02")
        plan = {"cells": [c1, c2], "model_sha256": {}}
        digest = matrix.plan_sha256(plan)
        self._create(plan, [row_for(c1, digest), row_for(c2, digest)], answers=["old1", "old2"])
        rows = (self.run_dir / "runs.jsonl").read_text().splitlines()
        self.assertEqual(len(rows), 2)
        (self.run_dir / "runs.jsonl").write_text(rows[0] + "\n", encoding="utf-8")
        before_answer = (self.run_dir / c2["config_id"] / c2["run_id"] / "answer.txt").read_text()
        spawned: list[str] = []
        def spawn(*args, **kwargs):
            run = args[0]
            spawned.append(run["id"])
            cell = next(c for c in plan["cells"] if c["run_id"] == run["id"])
            row = row_for(cell, digest)
            write_artifacts(self.run_dir, row, answer="new")
            return row
        before_journal = (self.run_dir / "runs.jsonl").read_bytes()
        code, run_one = self._resume(plan, spawn=spawn)
        self.assertEqual(code, 2)
        self.assertEqual(spawned, [])
        self.assertEqual((self.run_dir / "runs.jsonl").read_bytes(), before_journal)
        self.assertEqual(
            (self.run_dir / c2["config_id"] / c2["run_id"] / "answer.txt").read_text(),
            before_answer,
        )


class HistoricalM412(unittest.TestCase):
    def test_protected_hashes(self) -> None:
        self.assertEqual(sha(M49_PLAN), M49_SHA)
        self.assertEqual(sha(M49_PLAN.parent / "manifest.json"), M49_MANIFEST_SHA)
        for relative, expected in HISTORICAL.items():
            self.assertEqual(sha(config.PROJECT_ROOT / relative), expected, relative)


if __name__ == "__main__":
    unittest.main()
