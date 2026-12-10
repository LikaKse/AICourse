"""Offline safety tests for M4.11 matrix execution corrections.

No model, tokenizer, smoke or matrix CLI execution is performed here.  All
runner calls use mocked model verification, mocked preflight and mocked
``smoke.run_one``.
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
M49_PLAN_SHA = "a69ab73faf5eaa87a54bb91f602ca256645903f8f606461395eacf901bcba651"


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
) -> dict:
    budget = context_size - 192
    tokens = budget + 1 if status == "context_overflow" else 10
    return {
        "run_id": run_id,
        "config_id": config_id,
        "model_key": "model",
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


def make_row(
    run_id: str,
    *,
    plan_sha256: str,
    prompt_sha256: str = "a" * 64,
    status: str = "completed",
    exit_code: int = 0,
) -> dict:
    return {
        "run_id": run_id,
        "config_id": "C01",
        "model_key": "model",
        "context_size": 1024,
        "prompt_id": "P1",
        "question_id": "q01",
        "top_k": 1,
        "plan_sha256": plan_sha256,
        "prompt_sha256": prompt_sha256,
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
        json.dumps({"answer": answer, "answer_chars": len(answer), "status": "completed_valid"})
        + "\n",
        encoding="utf-8",
    )


class PlanSelectionTest(unittest.TestCase):
    def test_actual_m49_plan_is_accepted(self) -> None:
        plan, sha = matrix.load_verified_plan(M49_PLAN)
        self.assertEqual(sha, M49_PLAN_SHA)
        self.assertEqual(plan["counts"], {"cells": 120, "planned": 94, "context_overflow": 26})

    def test_wrong_sha_is_rejected(self) -> None:
        with self.assertRaises(matrix.PlanValidationError):
            matrix.load_verified_plan(M49_PLAN, "0" * 64)

    def test_manifest_is_used_for_sha(self) -> None:
        plan, sha = matrix.load_verified_plan(M49_PLAN)
        self.assertEqual(sha, json.loads((M49_PLAN.parent / "manifest.json").read_text())["plan_sha256"])

    def test_missing_sha_and_manifest_fail_closed(self) -> None:
        with tempfile.TemporaryDirectory(dir=config.PROJECT_ROOT) as tmp:
            target = Path(tmp) / "plan.json"
            shutil.copyfile(M49_PLAN, target)
            with self.assertRaises(matrix.PlanValidationError):
                matrix.load_verified_plan(target)

    def test_corrupt_manifest_fail_closed(self) -> None:
        with tempfile.TemporaryDirectory(dir=config.PROJECT_ROOT) as tmp:
            target = Path(tmp) / "plan.json"
            shutil.copyfile(M49_PLAN, target)
            (Path(tmp) / "manifest.json").write_text("{broken", encoding="utf-8")
            with self.assertRaises(matrix.PlanValidationError):
                matrix.load_verified_plan(target)

    def test_historical_plan_is_rejected(self) -> None:
        before = hashlib.sha256(matrix.HISTORICAL_PLAN_PATH.read_bytes()).hexdigest()
        with self.assertRaises(matrix.PlanValidationError):
            matrix.load_verified_plan(matrix.HISTORICAL_PLAN_PATH)
        after = hashlib.sha256(matrix.HISTORICAL_PLAN_PATH.read_bytes()).hexdigest()
        self.assertEqual(before, after)

    def test_bad_version_or_cell_is_rejected(self) -> None:
        plan = json.loads(M49_PLAN.read_text(encoding="utf-8"))
        bad = copy.deepcopy(plan)
        bad["plan_version"] = "wrong"
        with self.assertRaises(matrix.PlanValidationError):
            matrix.validate_plan(bad)
        bad = copy.deepcopy(plan)
        bad["cells"][0]["status"] = "planned"
        with self.assertRaises(matrix.PlanValidationError):
            matrix.validate_plan(bad)

    def test_direct_run_rejects_invalid_schema_plan(self) -> None:
        plan = json.loads(M49_PLAN.read_text(encoding="utf-8"))
        plan["plan_version"] = "wrong"
        with tempfile.TemporaryDirectory(dir=config.PROJECT_ROOT) as tmp:
            run_dir = Path(tmp) / "run"
            code = matrix.run_matrix(plan, run_dir)
            self.assertEqual(code, 2)
            self.assertFalse(run_dir.exists())

    def test_historical_write_is_refused(self) -> None:
        before = hashlib.sha256(matrix.HISTORICAL_PLAN_PATH.read_bytes()).hexdigest()
        with self.assertRaises(PermissionError):
            matrix.write_plan({}, matrix.HISTORICAL_PLAN_PATH)
        after = hashlib.sha256(matrix.HISTORICAL_PLAN_PATH.read_bytes()).hexdigest()
        self.assertEqual(before, after)

    def test_run_requires_plan_path(self) -> None:
        with mock.patch.object(matrix, "run_matrix") as run:
            self.assertEqual(matrix.main(["--run", "--approved"]), 2)
            run.assert_not_called()

    def test_run_with_wrong_sha_does_not_run(self) -> None:
        with mock.patch.object(matrix, "run_matrix") as run:
            code = matrix.main(
                ["--run", "--approved", "--plan-path", str(M49_PLAN), "--plan-sha256", "0" * 64]
            )
            self.assertEqual(code, 2)
            run.assert_not_called()

    def test_run_uses_explicit_plan(self) -> None:
        with mock.patch.object(matrix, "run_matrix", return_value=0) as run:
            code = matrix.main(
                [
                    "--run",
                    "--approved",
                    "--plan-path",
                    str(M49_PLAN),
                    "--plan-sha256",
                    M49_PLAN_SHA,
                ]
            )
            self.assertEqual(code, 0)
            plan = run.call_args.args[0]
            self.assertEqual(plan["counts"]["context_overflow"], 26)
            self.assertEqual(run.call_args.kwargs["source_plan_sha256"], M49_PLAN_SHA)
            self.assertIn("m3_matrix_", run.call_args.args[1].name)

    def test_resume_uses_explicit_plan(self) -> None:
        with tempfile.TemporaryDirectory(dir=config.PROJECT_ROOT) as tmp:
            with mock.patch.object(matrix, "run_matrix", return_value=0) as run:
                code = matrix.main(
                    [
                        "--run",
                        "--approved",
                        "--resume",
                        str(Path(tmp)),
                        "--plan-path",
                        str(M49_PLAN),
                        "--plan-sha256",
                        M49_PLAN_SHA,
                    ]
                )
                self.assertEqual(code, 0)
                self.assertTrue(run.call_args.kwargs["resume"])
                self.assertEqual(
                    run.call_args.kwargs["source_plan_sha256"], M49_PLAN_SHA
                )

    def test_resume_requires_plan_path(self) -> None:
        with tempfile.TemporaryDirectory(dir=config.PROJECT_ROOT) as tmp:
            with mock.patch.object(matrix, "run_matrix") as run:
                code = matrix.main(
                    ["--run", "--approved", "--resume", str(Path(tmp))]
                )
                self.assertEqual(code, 2)
                run.assert_not_called()

    def test_plan_requires_explicit_output(self) -> None:
        with mock.patch.object(matrix, "build_plan") as build:
            self.assertEqual(matrix.main(["--plan"]), 2)
            build.assert_not_called()

    def test_plan_historical_output_is_refused_before_tokenizer(self) -> None:
        with mock.patch.object(matrix, "build_plan") as build:
            code = matrix.main(
                ["--plan", "--plan-out", str(matrix.HISTORICAL_PLAN_PATH)]
            )
            self.assertEqual(code, 2)
            build.assert_not_called()

    def test_refresh_requires_explicit_output(self) -> None:
        with mock.patch.object(matrix, "write_plan") as write:
            code = matrix.main(
                ["--refresh", "--plan-path", str(M49_PLAN)]
            )
            self.assertEqual(code, 2)
            write.assert_not_called()

    def test_write_plan_refuses_existing_target(self) -> None:
        with tempfile.TemporaryDirectory(dir=config.PROJECT_ROOT) as tmp:
            target = Path(tmp) / "plan.json"
            target.write_text("existing\n", encoding="utf-8")
            with self.assertRaises(PermissionError):
                matrix.write_plan({"cells": []}, target)
            self.assertEqual(target.read_text(encoding="utf-8"), "existing\n")

    def test_refresh_historical_is_refused(self) -> None:
        before = hashlib.sha256(matrix.HISTORICAL_PLAN_PATH.read_bytes()).hexdigest()
        code = matrix.main(
            [
                "--refresh",
                "--plan-path",
                str(matrix.HISTORICAL_PLAN_PATH),
                "--plan-out",
                str(matrix.HISTORICAL_PLAN_PATH),
            ]
        )
        self.assertEqual(code, 2)
        after = hashlib.sha256(matrix.HISTORICAL_PLAN_PATH.read_bytes()).hexdigest()
        self.assertEqual(before, after)


class RunnerSafetyTest(unittest.TestCase):
    def _run(
        self,
        plan: dict,
        *,
        rows=None,
        preflight=None,
        resume: bool = False,
        run_dir: Path | None = None,
        source_sha: str | None = None,
    ):
        if rows is None:
            rows = []
        if run_dir is None:
            self._tmp = tempfile.TemporaryDirectory(dir=config.PROJECT_ROOT)
            self.addCleanup(self._tmp.cleanup)
            run_dir = Path(self._tmp.name) / "run"
        if preflight is None:
            preflight = [{"ok": True, "checks": [], "violations": []}]

        def fake_run(*args, **kwargs):
            row = dict(rows.pop(0))
            if row.get("status") in {"completed", "completed_valid"}:
                write_artifacts(Path(args[3]).parent, row)
            return row

        with mock.patch.object(matrix.models, "verify_model", side_effect=verifications()):
            with mock.patch.object(
                matrix.memory_guard, "preflight", side_effect=preflight
            ):
                with mock.patch.object(matrix.smoke, "run_one", side_effect=fake_run) as run_one:
                    code = matrix.run_matrix(
                        plan,
                        run_dir,
                        resume=resume,
                        source_plan_sha256=source_sha,
                    )
        return code, run_dir, run_one

    def test_fresh_run_creates_binding_without_preexisting_journal(self) -> None:
        cell = make_cell()
        plan = {"cells": [cell], "model_sha256": {}}
        row = make_row(cell["run_id"], plan_sha256=matrix.plan_sha256(plan))
        code, run_dir, run_one = self._run(plan, rows=[row], preflight=[
            {"ok": True, "checks": [], "violations": []},
            {"ok": True, "checks": [], "violations": []},
        ])
        self.assertEqual(code, 0)
        self.assertTrue((run_dir / "run_meta.json").is_file())
        meta = json.loads((run_dir / "run_meta.json").read_text())
        self.assertEqual(meta["plan_sha256"], matrix.plan_sha256(plan))
        self.assertEqual(meta["plan_file_sha256"], hashlib.sha256((run_dir / "plan.json").read_bytes()).hexdigest())
        self.assertEqual(run_one.call_count, 1)

    def test_all_overflow_cells_are_excluded_without_spawn(self) -> None:
        actual = json.loads(M49_PLAN.read_text(encoding="utf-8"))
        overflow = [c for c in actual["cells"] if c["status"] == "context_overflow"]
        self.assertEqual(len(overflow), 26)
        plan = {"cells": overflow, "model_sha256": {}}
        code, run_dir, run_one = self._run(plan, preflight=[
            {"ok": True, "checks": [], "violations": []}
        ])
        self.assertEqual(code, 0)
        self.assertEqual(run_one.call_count, 0)
        rows = [
            json.loads(line)
            for line in (run_dir / "runs.jsonl").read_text().splitlines()
            if line
        ]
        self.assertEqual(len(rows), 26)
        self.assertTrue(all(row["status"] == "context_overflow" for row in rows))
        self.assertTrue(all(row["plan_sha256"] == matrix.plan_sha256(plan) for row in rows))
        self.assertTrue(all(row["prompt_sha256"] for row in rows))

    def test_guard_fail_before_first_cell_prevents_spawn(self) -> None:
        plan = {"cells": [make_cell()], "model_sha256": {}}
        code, _run_dir, run_one = self._run(
            plan,
            preflight=[
                {"ok": True, "checks": [], "violations": []},
                {"ok": False, "checks": [], "violations": ["swap_free"]},
            ],
        )
        self.assertEqual(code, 1)
        self.assertEqual(run_one.call_count, 0)

    def test_guard_runs_before_second_cell_and_stops_it(self) -> None:
        first = make_cell("C01_q01")
        second = make_cell("C01_q02")
        plan = {"cells": [first, second], "model_sha256": {}}
        rows = [
            make_row(first["run_id"], plan_sha256=matrix.plan_sha256(plan)),
        ]
        code, _run_dir, run_one = self._run(
            plan,
            rows=rows,
            preflight=[
                {"ok": True, "checks": [], "violations": []},
                {"ok": True, "checks": [], "violations": []},
                {"ok": False, "checks": [], "violations": ["available_mib"]},
            ],
        )
        self.assertEqual(code, 1)
        self.assertEqual(run_one.call_count, 1)

    def test_failed_cell_is_not_retried(self) -> None:
        first = make_cell("C01_q01")
        second = make_cell("C01_q02")
        plan = {"cells": [first, second], "model_sha256": {}}
        rows = [
            make_row(first["run_id"], plan_sha256=matrix.plan_sha256(plan), status="failed", exit_code=1),
        ]
        code, run_dir, run_one = self._run(
            plan,
            rows=rows,
            preflight=[
                {"ok": True, "checks": [], "violations": []},
                {"ok": True, "checks": [], "violations": []},
            ],
        )
        self.assertEqual(code, 1)
        self.assertEqual(run_one.call_count, 1)
        self.assertEqual(len((run_dir / "runs.jsonl").read_text().splitlines()), 1)

    def test_resume_with_correct_hashes(self) -> None:
        cell = make_cell()
        plan = {"cells": [cell], "model_sha256": {}}
        row = make_row(cell["run_id"], plan_sha256=matrix.plan_sha256(plan))
        code, run_dir, _ = self._run(plan, rows=[row], preflight=[
            {"ok": True, "checks": [], "violations": []},
            {"ok": True, "checks": [], "violations": []},
        ])
        self.assertEqual(code, 0)
        code, _run_dir, run_one = self._run(
            plan,
            run_dir=run_dir,
            resume=True,
            preflight=[{"ok": True, "checks": [], "violations": []}],
        )
        self.assertEqual(code, 0)
        self.assertEqual(run_one.call_count, 0)

    def test_resume_wrong_plan_hash_is_fail_closed(self) -> None:
        cell = make_cell()
        plan = {"cells": [cell], "model_sha256": {}}
        row = make_row(cell["run_id"], plan_sha256=matrix.plan_sha256(plan))
        code, run_dir, _ = self._run(plan, rows=[row], preflight=[
            {"ok": True, "checks": [], "violations": []},
            {"ok": True, "checks": [], "violations": []},
        ])
        self.assertEqual(code, 0)
        before = (run_dir / "runs.jsonl").read_bytes()
        altered = copy.deepcopy(plan)
        altered["cells"][0]["prompt_tokens"] += 1
        code, _run_dir, run_one = self._run(
            altered, run_dir=run_dir, resume=True,
            preflight=[{"ok": True, "checks": [], "violations": []}],
        )
        self.assertEqual(code, 2)
        self.assertEqual(run_one.call_count, 0)
        self.assertEqual((run_dir / "runs.jsonl").read_bytes(), before)

    def test_resume_wrong_row_hash_is_fail_closed(self) -> None:
        cell = make_cell()
        plan = {"cells": [cell], "model_sha256": {}}
        row = make_row(cell["run_id"], plan_sha256=matrix.plan_sha256(plan))
        code, run_dir, _ = self._run(plan, rows=[row], preflight=[
            {"ok": True, "checks": [], "violations": []},
            {"ok": True, "checks": [], "violations": []},
        ])
        self.assertEqual(code, 0)
        rows = [json.loads(line) for line in (run_dir / "runs.jsonl").read_text().splitlines()]
        rows[0]["prompt_sha256"] = "0" * 64
        (run_dir / "runs.jsonl").write_text(
            "\n".join(json.dumps(item) for item in rows) + "\n", encoding="utf-8"
        )
        before = (run_dir / "runs.jsonl").read_bytes()
        code, _run_dir, run_one = self._run(
            plan, run_dir=run_dir, resume=True,
            preflight=[{"ok": True, "checks": [], "violations": []}],
        )
        self.assertEqual(code, 2)
        self.assertEqual(run_one.call_count, 0)
        self.assertEqual((run_dir / "runs.jsonl").read_bytes(), before)

    def test_resume_corrupt_journal_is_fail_closed(self) -> None:
        cell = make_cell()
        plan = {"cells": [cell], "model_sha256": {}}
        row = make_row(cell["run_id"], plan_sha256=matrix.plan_sha256(plan))
        code, run_dir, _ = self._run(plan, rows=[row], preflight=[
            {"ok": True, "checks": [], "violations": []},
            {"ok": True, "checks": [], "violations": []},
        ])
        self.assertEqual(code, 0)
        (run_dir / "runs.jsonl").write_text("{broken\n", encoding="utf-8")
        before = (run_dir / "runs.jsonl").read_bytes()
        code, _run_dir, run_one = self._run(
            plan, run_dir=run_dir, resume=True,
            preflight=[{"ok": True, "checks": [], "violations": []}],
        )
        self.assertEqual(code, 2)
        self.assertEqual(run_one.call_count, 0)
        self.assertEqual((run_dir / "runs.jsonl").read_bytes(), before)

    def test_resume_missing_run_meta_is_fail_closed(self) -> None:
        cell = make_cell()
        plan = {"cells": [cell], "model_sha256": {}}
        row = make_row(cell["run_id"], plan_sha256=matrix.plan_sha256(plan))
        code, run_dir, _ = self._run(plan, rows=[row], preflight=[
            {"ok": True, "checks": [], "violations": []},
            {"ok": True, "checks": [], "violations": []},
        ])
        self.assertEqual(code, 0)
        (run_dir / "run_meta.json").unlink()
        before = (run_dir / "runs.jsonl").read_bytes()
        code, _run_dir, run_one = self._run(
            plan, run_dir=run_dir, resume=True,
            preflight=[{"ok": True, "checks": [], "violations": []}],
        )
        self.assertEqual(code, 2)
        self.assertEqual(run_one.call_count, 0)
        self.assertEqual((run_dir / "runs.jsonl").read_bytes(), before)

    def test_resume_run_meta_file_hash_mismatch_is_fail_closed(self) -> None:
        cell = make_cell()
        plan = {"cells": [cell], "model_sha256": {}}
        row = make_row(cell["run_id"], plan_sha256=matrix.plan_sha256(plan))
        code, run_dir, _ = self._run(plan, rows=[row], preflight=[
            {"ok": True, "checks": [], "violations": []},
            {"ok": True, "checks": [], "violations": []},
        ])
        self.assertEqual(code, 0)
        meta = json.loads((run_dir / "run_meta.json").read_text())
        meta["plan_file_sha256"] = "0" * 64
        (run_dir / "run_meta.json").write_text(json.dumps(meta), encoding="utf-8")
        before = (run_dir / "runs.jsonl").read_bytes()
        code, _run_dir, run_one = self._run(
            plan, run_dir=run_dir, resume=True,
            preflight=[{"ok": True, "checks": [], "violations": []}],
        )
        self.assertEqual(code, 2)
        self.assertEqual(run_one.call_count, 0)
        self.assertEqual((run_dir / "runs.jsonl").read_bytes(), before)

    def test_resume_corrupt_run_meta_is_fail_closed(self) -> None:
        cell = make_cell()
        plan = {"cells": [cell], "model_sha256": {}}
        row = make_row(cell["run_id"], plan_sha256=matrix.plan_sha256(plan))
        code, run_dir, _ = self._run(plan, rows=[row], preflight=[
            {"ok": True, "checks": [], "violations": []},
            {"ok": True, "checks": [], "violations": []},
        ])
        self.assertEqual(code, 0)
        (run_dir / "run_meta.json").write_text("{broken", encoding="utf-8")
        before = (run_dir / "runs.jsonl").read_bytes()
        code, _run_dir, run_one = self._run(
            plan, run_dir=run_dir, resume=True,
            preflight=[{"ok": True, "checks": [], "violations": []}],
        )
        self.assertEqual(code, 2)
        self.assertEqual(run_one.call_count, 0)
        self.assertEqual((run_dir / "runs.jsonl").read_bytes(), before)

    def test_resume_source_plan_hash_mismatch_is_fail_closed(self) -> None:
        cell = make_cell()
        plan = {"cells": [cell], "model_sha256": {}}
        row = make_row(cell["run_id"], plan_sha256=matrix.plan_sha256(plan))
        code, run_dir, _ = self._run(
            plan, rows=[row],
            source_sha="a" * 64,
            preflight=[
                {"ok": True, "checks": [], "violations": []},
                {"ok": True, "checks": [], "violations": []},
            ],
        )
        self.assertEqual(code, 0)
        before = (run_dir / "runs.jsonl").read_bytes()
        code, _run_dir, run_one = self._run(
            plan, run_dir=run_dir, resume=True,
            source_sha="b" * 64,
            preflight=[{"ok": True, "checks": [], "violations": []}],
        )
        self.assertEqual(code, 2)
        self.assertEqual(run_one.call_count, 0)
        self.assertEqual((run_dir / "runs.jsonl").read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
