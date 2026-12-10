"""M4.13 regression tests for resume integrity and fail-closed fixes.

Offline/mocked only: no matrix CLI, model, tokenizer, smoke or Popen is used.
"""

from __future__ import annotations

import copy
import hashlib
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import config
import matrix

M49_PLAN = config.PROJECT_ROOT / "results" / "m4.9_plan_20261210T170825Z" / "plan.json"
M49_SHA = "a69ab73faf5eaa87a54bb91f602ca256645903f8f606461395eacf901bcba651"
PROTECTED = {
    "results/m4.9_plan_20261210T170825Z/plan.json": M49_SHA,
    "results/m4.9_plan_20261210T170825Z/manifest.json": "a38fe88e8f0aaf5ae7d10abe9c58763d51156a78de420c55bd64e5276566dc42",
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


def make_cell(run_id: str = "C01_q01") -> dict:
    return {
        "run_id": run_id,
        "config_id": "C01",
        "model_key": "model",
        "context_size": 1024,
        "prompt_id": "P1",
        "question_id": "q01",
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


def make_row(cell: dict, plan_sha: str) -> dict:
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
        "status": "completed",
        "exit_code": 0,
        "guard": {"stop_reason": None},
        "quality": {"is_correct": True, "evidence_copy_suspected": False, "needs_manual_review": False},
        "ttft_ms": 10.0,
        "prompt_tokens": 5,
        "completion_tokens": 5,
        "generation_tokens_per_s": 1.0,
        "peak_rss_kb": 1000,
    }


def write_artifacts(run_dir: Path, row: dict, answer: str = "ok", *, answer_file=True, metrics_file=True) -> None:
    base = run_dir / row["config_id"] / row["run_id"]
    base.mkdir(parents=True, exist_ok=True)
    if answer_file:
        (base / "answer.txt").write_text(answer + "\n", encoding="utf-8")
    if metrics_file:
        (base / "metrics.json").write_text(
            json.dumps({"answer": answer, "answer_chars": len(answer), "status": "completed_valid"}) + "\n",
            encoding="utf-8",
        )
    (base / "stdout.txt").write_text("stdout\n", encoding="utf-8")
    (base / "stderr.txt").write_text("", encoding="utf-8")


class ManifestM413(unittest.TestCase):
    def test_missing_manifest_is_rejected_even_with_explicit_sha(self) -> None:
        with tempfile.TemporaryDirectory(dir=config.PROJECT_ROOT) as tmp:
            target = Path(tmp) / "plan.json"
            shutil.copyfile(M49_PLAN, target)
            with self.assertRaises(matrix.PlanValidationError):
                matrix.load_verified_plan(target, M49_SHA)

    def test_corrupt_manifest_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory(dir=config.PROJECT_ROOT) as tmp:
            target = Path(tmp) / "plan.json"
            shutil.copyfile(M49_PLAN, target)
            (Path(tmp) / "manifest.json").write_text("{broken", encoding="utf-8")
            with self.assertRaises(matrix.PlanValidationError):
                matrix.load_verified_plan(target)

    def test_mismatched_manifest_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory(dir=config.PROJECT_ROOT) as tmp:
            target = Path(tmp) / "plan.json"
            shutil.copyfile(M49_PLAN, target)
            (Path(tmp) / "manifest.json").write_text(
                json.dumps({"plan_sha256": "0" * 64}), encoding="utf-8"
            )
            with self.assertRaises(matrix.PlanValidationError):
                matrix.load_verified_plan(target)

    def test_explicit_sha_must_match_manifest(self) -> None:
        with self.assertRaises(matrix.PlanValidationError):
            matrix.load_verified_plan(M49_PLAN, "0" * 64)

    def test_valid_manifest_and_plan_are_accepted(self) -> None:
        before = sha(M49_PLAN)
        plan, got = matrix.load_verified_plan(M49_PLAN, M49_SHA)
        self.assertEqual(got, M49_SHA)
        self.assertEqual(plan["counts"]["context_overflow"], 26)
        self.assertEqual(sha(M49_PLAN), before)


class DuplicateM413(unittest.TestCase):
    def test_duplicate_in_large_journal_is_rejected_before_writes(self) -> None:
        with tempfile.TemporaryDirectory(dir=config.PROJECT_ROOT) as tmp:
            run_dir = Path(tmp) / "run"
            run_dir.mkdir()
            rows = [json.dumps({"run_id": f"R{i:03d}"}) for i in range(50)]
            rows.append(rows[-1])
            journal = run_dir / "runs.jsonl"
            journal.write_text("\n".join(rows) + "\n", encoding="utf-8")
            before = journal.read_bytes()
            with self.assertRaises(ValueError):
                matrix._read_jsonl_strict(journal)
            code = matrix.run_matrix({"cells": []}, run_dir, resume=True)
            self.assertEqual(code, 2)
            self.assertEqual(journal.read_bytes(), before)

    def test_duplicate_run_id_resume_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory(dir=config.PROJECT_ROOT) as tmp:
            run_dir = Path(tmp) / "run"
            run_dir.mkdir()
            cell = make_cell()
            plan = {"cells": [cell], "model_sha256": {}}
            digest = matrix.plan_sha256(plan)
            row = make_row(cell, digest)
            (run_dir / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
            (run_dir / "runs.jsonl").write_text(
                json.dumps(row) + "\n" + json.dumps(row) + "\n", encoding="utf-8"
            )
            before = (run_dir / "runs.jsonl").read_bytes()
            code = matrix.run_matrix(plan, run_dir, resume=True)
            self.assertEqual(code, 2)
            self.assertEqual((run_dir / "runs.jsonl").read_bytes(), before)


class ArtifactConflictM413(unittest.TestCase):
    def _fresh_two_cells(self, run_dir: Path, plan: dict, cells: list[dict]) -> None:
        digest = matrix.plan_sha256(plan)
        pending = [make_row(cell, digest) for cell in cells]

        def fake_run(*args, **kwargs):
            row = pending.pop(0)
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

    def _resume_expect_integrity(self, run_dir: Path, plan: dict, *, answer=True, metrics=True):
        rows = (run_dir / "runs.jsonl").read_text().splitlines()
        (run_dir / "runs.jsonl").write_text(rows[0] + "\n", encoding="utf-8")
        base = run_dir / "C01" / "C01_q02"
        if not answer:
            (base / "answer.txt").unlink()
        if not metrics:
            (base / "metrics.json").unlink()
        journal_before = (run_dir / "runs.jsonl").read_bytes()
        artifact_before = {
            name: (base / name).read_bytes()
            for name in ("answer.txt", "metrics.json")
            if (base / name).is_file()
        }
        with mock.patch.object(matrix.models, "verify_model", side_effect=verifications()):
            with mock.patch.object(
                matrix.memory_guard, "preflight",
                return_value={"ok": True, "checks": [], "violations": []},
            ):
                with mock.patch.object(matrix.smoke, "run_one") as run_one:
                    code = matrix.run_matrix(plan, run_dir, resume=True)
        self.assertEqual(code, 2)
        self.assertEqual(run_one.call_count, 0)
        self.assertEqual((run_dir / "runs.jsonl").read_bytes(), journal_before)
        for name, value in artifact_before.items():
            self.assertEqual((base / name).read_bytes(), value)

    def test_missing_row_with_both_artifacts(self) -> None:
        with tempfile.TemporaryDirectory(dir=config.PROJECT_ROOT) as tmp:
            run_dir = Path(tmp) / "run"
            c1, c2 = make_cell("C01_q01"), make_cell("C01_q02")
            plan = {"cells": [c1, c2], "model_sha256": {}}
            self._fresh_two_cells(run_dir, plan, [c1, c2])
            self._resume_expect_integrity(run_dir, plan)

    def test_missing_row_with_answer_only(self) -> None:
        with tempfile.TemporaryDirectory(dir=config.PROJECT_ROOT) as tmp:
            run_dir = Path(tmp) / "run"
            c1, c2 = make_cell("C01_q01"), make_cell("C01_q02")
            plan = {"cells": [c1, c2], "model_sha256": {}}
            self._fresh_two_cells(run_dir, plan, [c1, c2])
            self._resume_expect_integrity(run_dir, plan, metrics=False)

    def test_missing_row_with_metrics_only(self) -> None:
        with tempfile.TemporaryDirectory(dir=config.PROJECT_ROOT) as tmp:
            run_dir = Path(tmp) / "run"
            c1, c2 = make_cell("C01_q01"), make_cell("C01_q02")
            plan = {"cells": [c1, c2], "model_sha256": {}}
            self._fresh_two_cells(run_dir, plan, [c1, c2])
            self._resume_expect_integrity(run_dir, plan, answer=False)


class GuardCheckpointM413(unittest.TestCase):
    def test_preflight_exception_writes_stopped_and_reraises(self) -> None:
        with tempfile.TemporaryDirectory(dir=config.PROJECT_ROOT) as tmp:
            run_dir = Path(tmp) / "run"
            plan = {"cells": [make_cell()], "model_sha256": {}}
            preflight = [
                {"ok": True, "checks": [], "violations": []},
                RuntimeError("preflight probe"),
            ]
            with mock.patch.object(matrix.models, "verify_model", side_effect=verifications()):
                with mock.patch.object(matrix.memory_guard, "preflight", side_effect=preflight):
                    with mock.patch.object(matrix.smoke, "run_one") as run_one:
                        with self.assertRaises(RuntimeError):
                            matrix.run_matrix(plan, run_dir)
            self.assertEqual(run_one.call_count, 0)
            self.assertFalse((run_dir / "runs.jsonl").exists())
            stopped = json.loads((run_dir / "stopped.json").read_text())
            self.assertEqual(stopped["stage"], "preflight_exception")
            self.assertEqual(stopped["error_type"], "RuntimeError")

    def test_sigint_writes_stopped_and_reraises(self) -> None:
        with tempfile.TemporaryDirectory(dir=config.PROJECT_ROOT) as tmp:
            run_dir = Path(tmp) / "run"
            plan = {"cells": [make_cell()], "model_sha256": {}}
            preflight = [
                {"ok": True, "checks": [], "violations": []},
                {"ok": True, "checks": [], "violations": []},
            ]
            with mock.patch.object(matrix.models, "verify_model", side_effect=verifications()):
                with mock.patch.object(matrix.memory_guard, "preflight", side_effect=preflight):
                    with mock.patch.object(matrix.smoke, "run_one", side_effect=KeyboardInterrupt()):
                        with self.assertRaises(KeyboardInterrupt):
                            matrix.run_matrix(plan, run_dir)
            self.assertFalse((run_dir / "runs.jsonl").exists())
            stopped = json.loads((run_dir / "stopped.json").read_text())
            self.assertEqual(stopped["stage"], "sigint")


class ProgressM413(unittest.TestCase):
    def test_corrupt_progress_is_derived_and_regenerated(self) -> None:
        with tempfile.TemporaryDirectory(dir=config.PROJECT_ROOT) as tmp:
            run_dir = Path(tmp) / "run"
            cell = make_cell()
            plan = {"cells": [cell], "model_sha256": {}}
            digest = matrix.plan_sha256(plan)
            row = make_row(cell, digest)

            def fake_run(*args, **kwargs):
                write_artifacts(run_dir, row)
                return row

            with mock.patch.object(matrix.models, "verify_model", side_effect=verifications()):
                with mock.patch.object(
                    matrix.memory_guard, "preflight",
                    return_value={"ok": True, "checks": [], "violations": []},
                ):
                    with mock.patch.object(matrix.smoke, "run_one", side_effect=fake_run):
                        self.assertEqual(matrix.run_matrix(plan, run_dir), 0)
            (run_dir / "progress.json").write_text("{broken", encoding="utf-8")
            journal_before = (run_dir / "runs.jsonl").read_bytes()
            with mock.patch.object(matrix.models, "verify_model", side_effect=verifications()):
                with mock.patch.object(
                    matrix.memory_guard, "preflight",
                    return_value={"ok": True, "checks": [], "violations": []},
                ):
                    with mock.patch.object(matrix.smoke, "run_one") as run_one:
                        code = matrix.run_matrix(plan, run_dir, resume=True)
            self.assertEqual(code, 0)
            self.assertEqual(run_one.call_count, 0)
            self.assertEqual((run_dir / "runs.jsonl").read_bytes(), journal_before)
            self.assertIn("cells", json.loads((run_dir / "progress.json").read_text()))


class ProtectedM413(unittest.TestCase):
    def test_protected_hashes(self) -> None:
        for relative, expected in PROTECTED.items():
            self.assertEqual(sha(config.PROJECT_ROOT / relative), expected, relative)


if __name__ == "__main__":
    unittest.main()
