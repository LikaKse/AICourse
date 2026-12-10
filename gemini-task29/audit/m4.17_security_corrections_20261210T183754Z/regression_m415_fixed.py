"""M4.15 security regression tests.

Offline/mocked only.  Isolated temp directories, no model/tokenizer/smoke CLI.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import shutil
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import config
import matrix
import safeio
import smoke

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


def verify(spec):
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


def row(cell_value: dict, plan_sha: str, answer: str = "ok") -> dict:
    return {
        "run_id": cell_value["run_id"],
        "config_id": cell_value["config_id"],
        "model_key": cell_value["model_key"],
        "context_size": cell_value["context_size"],
        "prompt_id": cell_value["prompt_id"],
        "question_id": cell_value["question_id"],
        "top_k": cell_value["top_k"],
        "plan_sha256": plan_sha,
        "prompt_sha256": cell_value["prompt_sha256"],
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


def artifacts(run_dir: Path, row_value: dict, answer: str = "ok") -> None:
    base = run_dir / row_value["config_id"] / row_value["run_id"]
    base.mkdir(parents=True, exist_ok=True)
    (base / "answer.txt").write_text(answer + "\n", encoding="utf-8")
    (base / "stdout.txt").write_text("stdout\n", encoding="utf-8")
    (base / "stderr.txt").write_text("", encoding="utf-8")
    (base / "metrics.json").write_text(
        json.dumps({"answer": answer, "answer_chars": len(answer), "status": "completed_valid"}) + "\n",
        encoding="utf-8",
    )


def prepare_run(run_dir: Path, plan: dict, completed: dict, row_value: dict) -> None:
    digest = matrix.plan_sha256(plan)
    run_dir.mkdir(parents=True)
    (run_dir / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
    (run_dir / "run_meta.json").write_text(
        json.dumps({"schema_version": matrix.RUN_META_SCHEMA, "created_at_utc": "x", "plan_sha256": digest, "plan_file_sha256": sha(run_dir / "plan.json"), "source_plan_sha256": None, "plan_version": None}),
        encoding="utf-8",
    )
    artifacts(run_dir, row_value)
    (run_dir / "runs.jsonl").write_text(json.dumps(row_value) + "\n", encoding="utf-8")


class PlanTOCTOU(unittest.TestCase):
    def _copy(self, tmp: Path) -> tuple[Path, dict, dict]:
        original = json.loads(M49_PLAN.read_text(encoding="utf-8"))
        target = tmp / "plan.json"
        target.write_text(json.dumps(original, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        (tmp / "manifest.json").write_text(
            json.dumps({"plan_path": str(target), "plan_sha256": sha(target)}),
            encoding="utf-8",
        )
        altered = copy.deepcopy(original)
        over = next(c for c in altered["cells"] if c["status"] == "context_overflow")
        over["status"] = "planned"
        over["prompt_tokens"] = 10
        over["prompt_tokens_measured"] = 10
        over["total_required"] = 202
        over["reason"] = None
        altered["counts"]["planned"] += 1
        altered["counts"]["context_overflow"] -= 1
        return target, original, altered

    def test_swap_after_hash_does_not_replace_parsed_plan(self) -> None:
        with tempfile.TemporaryDirectory(dir=config.PROJECT_ROOT) as tmpdir:
            tmp = Path(tmpdir)
            target, original, altered = self._copy(tmp)
            original_read = safeio.read_bytes
            swapped = {"done": False}
            def swap(path, root):
                data = original_read(path, root)
                if Path(path).resolve() == target.resolve() and not swapped["done"]:
                    swapped["done"] = True
                    target.write_text(json.dumps(altered, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                return data
            with mock.patch.object(safeio, "read_bytes", side_effect=swap):
                plan, got = matrix.load_verified_plan(target)
            self.assertEqual(got, sha_for(original))
            self.assertEqual(plan["counts"], original["counts"])

    def test_change_during_read_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory(dir=config.PROJECT_ROOT) as tmpdir:
            tmp = Path(tmpdir)
            target, original, altered = self._copy(tmp)
            original_read = safeio.read_bytes
            def altered_read(path, root):
                if Path(path).resolve() == target.resolve():
                    return json.dumps(altered, ensure_ascii=False).encode("utf-8")
                return original_read(path, root)
            with mock.patch.object(safeio, "read_bytes", side_effect=altered_read):
                with self.assertRaises(matrix.PlanValidationError):
                    matrix.load_verified_plan(target)

    def test_manifest_mismatch_is_rejected_and_source_unchanged(self) -> None:
        with tempfile.TemporaryDirectory(dir=config.PROJECT_ROOT) as tmpdir:
            tmp = Path(tmpdir)
            target, _original, _altered = self._copy(tmp)
            before = sha(target)
            (tmp / "manifest.json").write_text(
                json.dumps({"plan_path": str(target), "plan_sha256": "0" * 64}),
                encoding="utf-8",
            )
            with self.assertRaises(matrix.PlanValidationError):
                matrix.load_verified_plan(target)
            self.assertEqual(sha(target), before)

    def test_swapped_plan_never_reaches_run_matrix(self) -> None:
        with tempfile.TemporaryDirectory(dir=config.PROJECT_ROOT) as tmpdir:
            tmp = Path(tmpdir)
            target, _original, altered = self._copy(tmp)
            target.write_text(json.dumps(altered), encoding="utf-8")
            with mock.patch.object(matrix, "run_matrix") as run:
                code = matrix.main(["--run", "--approved", "--plan-path", str(target)])
            self.assertEqual(code, 2)
            run.assert_not_called()


def sha_for(value: dict) -> str:
    return hashlib.sha256(
        (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    ).hexdigest()


class LockAndConcurrency(unittest.TestCase):
    def test_lock_busy_release_and_crash_recovery(self) -> None:
        with tempfile.TemporaryDirectory(dir=config.PROJECT_ROOT) as tmp:
            run_dir = Path(tmp) / "run"
            run_dir.mkdir()
            first = matrix.RunLock(run_dir, config.PROJECT_ROOT)
            second = matrix.RunLock(run_dir, config.PROJECT_ROOT)
            self.assertTrue(first.acquire())
            self.assertFalse(second.acquire())
            first.release()
            self.assertTrue(second.acquire())
            second.release()
            third = matrix.RunLock(run_dir, config.PROJECT_ROOT)
            self.assertTrue(third.acquire())
            os.close(third.fd)  # simulate owner crash without unlink
            third.fd = None
            fourth = matrix.RunLock(run_dir, config.PROJECT_ROOT)
            self.assertTrue(fourth.acquire())
            fourth.release()
            self.assertTrue((run_dir / ".m4.lock").exists())

    def test_two_resumes_one_owner(self) -> None:
        with tempfile.TemporaryDirectory(dir=config.PROJECT_ROOT) as tmp:
            run_dir = Path(tmp) / "run"
            c1, c2 = cell("C01_q01"), cell("C01_q02")
            plan = {"cells": [c1, c2], "model_sha256": {}}
            digest = matrix.plan_sha256(plan)
            prepare_run(run_dir, plan, c1, row(c1, digest))
            entered = threading.Event()
            release = threading.Event()
            spawned = []
            results = []
            def fake(*args, **kwargs):
                entered.set()
                release.wait(timeout=5)
                c = next(x for x in plan["cells"] if x["run_id"] == args[0]["id"])
                r = row(c, digest)
                artifacts(run_dir, r)
                spawned.append(c["run_id"])
                return r
            def work(tag):
                try:
                    with mock.patch.object(matrix.models, "verify_model", side_effect=verify), \
                         mock.patch.object(matrix.memory_guard, "preflight", return_value={"ok": True, "checks": [], "violations": []}), \
                         mock.patch.object(matrix.smoke, "run_one", side_effect=fake):
                        results.append((tag, matrix.run_matrix(plan, run_dir, resume=True)))
                except BaseException as exc:
                    results.append((tag, type(exc).__name__, str(exc)))
            first = threading.Thread(target=work, args=("first",))
            first.start()
            self.assertTrue(entered.wait(timeout=3))
            second = threading.Thread(target=work, args=("second",))
            second.start()
            second.join(timeout=3)
            release.set()
            first.join(timeout=5)
            second.join(timeout=5)
            self.assertIn(("second", 2), results)
            self.assertEqual(len(spawned), 1, spawned)
            rows = [json.loads(line) for line in (run_dir / "runs.jsonl").read_text().splitlines()]
            self.assertEqual(sum(1 for r in rows if r["run_id"] == "C01_q02"), 1)

    def test_two_fresh_runs_same_dir_one_owner(self) -> None:
        with tempfile.TemporaryDirectory(dir=config.PROJECT_ROOT) as tmp:
            run_dir = Path(tmp) / "run"
            c1 = cell()
            plan = {"cells": [c1], "model_sha256": {}}
            digest = matrix.plan_sha256(plan)
            results = []
            barrier = threading.Barrier(2, timeout=5)
            def fake(*args, **kwargs):
                r = row(c1, digest)
                artifacts(run_dir, r)
                return r
            def work():
                try:
                    barrier.wait()
                    results.append(matrix.run_matrix(plan, run_dir))
                except BaseException as exc:
                    results.append(type(exc).__name__)
            # One shared mock context in the test thread.  Per-thread nested
            # patches restore smoke.run_one out of order (M4.16 F6).
            with mock.patch.object(matrix.models, "verify_model", side_effect=verify), \
                 mock.patch.object(matrix.memory_guard, "preflight", return_value={"ok": True, "checks": [], "violations": []}), \
                 mock.patch.object(matrix.smoke, "run_one", side_effect=fake):
                threads = [threading.Thread(target=work) for _ in range(2)]
                for thread in threads: thread.start()
                for thread in threads: thread.join()
            self.assertIn(0, results)
            self.assertIn(2, results)
            self.assertLessEqual(len((run_dir / "runs.jsonl").read_text().splitlines()), 1)


class SymlinkAndPath(unittest.TestCase):
    def _base(self, tmp: Path) -> tuple[Path, dict, dict]:
        run_dir = tmp / "run"
        c1 = cell()
        plan = {"cells": [c1], "model_sha256": {}}
        digest = matrix.plan_sha256(plan)
        prepare_run(run_dir, plan, c1, row(c1, digest))
        return run_dir, plan, digest

    def _resume(self, run_dir: Path, plan: dict):
        with mock.patch.object(matrix.models, "verify_model", side_effect=verify), \
             mock.patch.object(matrix.memory_guard, "preflight", return_value={"ok": True, "checks": [], "violations": []}), \
             mock.patch.object(matrix.smoke, "run_one") as run_one:
            code = matrix.run_matrix(plan, run_dir, resume=True)
        return code, run_one

    def test_symlink_each_critical_file_is_rejected(self) -> None:
        names = ("runs.jsonl", "progress.json", "run_meta.json", "preflight.json", "stopped.json", "summary.json", "plan.json")
        for name in names:
            with self.subTest(name=name), tempfile.TemporaryDirectory(dir=config.PROJECT_ROOT) as tmpdir:
                tmp = Path(tmpdir)
                run_dir, plan, _digest = self._base(tmp)
                outside = tmp / f"outside-{name}"
                outside.write_text("sentinel", encoding="utf-8")
                target = run_dir / name
                if target.exists():
                    target.unlink()
                target.symlink_to(outside)
                code, run_one = self._resume(run_dir, plan)
                self.assertEqual(code, 2)
                self.assertEqual(run_one.call_count, 0)
                self.assertEqual(outside.read_text(encoding="utf-8"), "sentinel")

    def test_symlink_artifacts_are_rejected(self) -> None:
        for name in ("answer.txt", "metrics.json"):
            with self.subTest(name=name), tempfile.TemporaryDirectory(dir=config.PROJECT_ROOT) as tmpdir:
                tmp = Path(tmpdir)
                run_dir, plan, _digest = self._base(tmp)
                target = run_dir / "C01" / "C01_q01" / name
                outside = tmp / f"outside-{name}"
                outside.write_text("sentinel", encoding="utf-8")
                target.unlink()
                target.symlink_to(outside)
                code, run_one = self._resume(run_dir, plan)
                self.assertEqual(code, 2)
                self.assertEqual(run_one.call_count, 0)
                self.assertEqual(outside.read_text(encoding="utf-8"), "sentinel")

    def test_symlinked_config_directory_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory(dir=config.PROJECT_ROOT) as tmpdir:
            tmp = Path(tmpdir)
            run_dir, plan, _digest = self._base(tmp)
            outside = tmp / "outside-dir"
            outside.mkdir()
            shutil.rmtree(run_dir / "C01")
            (run_dir / "C01").symlink_to(outside, target_is_directory=True)
            code, run_one = self._resume(run_dir, plan)
            self.assertEqual(code, 2)
            self.assertEqual(run_one.call_count, 0)

    def test_paths_outside_project_and_traversal_are_refused(self) -> None:
        with self.assertRaises(PermissionError):
            matrix.write_plan({}, Path("/tmp/m415-plan.json"))
        with tempfile.TemporaryDirectory(dir=config.PROJECT_ROOT) as tmp:
            with self.assertRaises(PermissionError):
                matrix.run_matrix({"cells": []}, Path("/tmp/m415-run"))
            with self.assertRaises(PermissionError):
                matrix.run_matrix(
                    {"cells": []}, Path(tmp) / ".." / ".." / "m415-run"
                )

    def test_smoke_artifact_writer_rejects_symlink(self) -> None:
        with tempfile.TemporaryDirectory(dir=config.PROJECT_ROOT) as tmp:
            run_dir = Path(tmp) / "run"
            run_dir.mkdir()
            outside = Path(tmp) / "outside-answer"
            outside.write_text("sentinel", encoding="utf-8")
            (run_dir / "answer.txt").symlink_to(outside)
            with self.assertRaises(safeio.UnsafePathError):
                smoke.RunArtifacts(run_dir, root=run_dir).write_text("answer.txt", "new")
            self.assertEqual(outside.read_text(encoding="utf-8"), "sentinel")


class Protected(unittest.TestCase):
    def test_hashes(self) -> None:
        for relative, expected in PROTECTED.items():
            self.assertEqual(sha(config.PROJECT_ROOT / relative), expected, relative)


if __name__ == "__main__":
    unittest.main()
