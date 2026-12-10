"""Independent M4.14 audit tests.

All execution is mocked.  Fixtures are isolated temporary directories; no
matrix CLI, model, tokenizer, smoke or Popen is used.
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


def row(cell_value: dict, plan_sha: str, status: str = "completed", exit_code: int = 0) -> dict:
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
        "status": status,
        "exit_code": exit_code,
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


def prepare_resume_run(run_dir: Path, plan: dict, completed_cell: dict, completed_row: dict) -> None:
    digest = matrix.plan_sha256(plan)
    run_dir.mkdir(parents=True)
    (run_dir / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
    (run_dir / "run_meta.json").write_text(
        json.dumps(
            {
                "schema_version": matrix.RUN_META_SCHEMA,
                "created_at_utc": "2026-12-11T00:00:00Z",
                "plan_sha256": digest,
                "plan_file_sha256": sha(run_dir / "plan.json"),
                "source_plan_sha256": None,
                "plan_version": None,
            }
        ),
        encoding="utf-8",
    )
    artifacts(run_dir, completed_row)
    (run_dir / "runs.jsonl").write_text(json.dumps(completed_row) + "\n", encoding="utf-8")


class ManifestM414(unittest.TestCase):
    def test_missing_manifest_with_explicit_sha(self) -> None:
        with tempfile.TemporaryDirectory(dir=config.PROJECT_ROOT) as tmp:
            target = Path(tmp) / "plan.json"
            shutil.copyfile(M49_PLAN, target)
            with self.assertRaises(matrix.PlanValidationError):
                matrix.load_verified_plan(target, M49_SHA)

    def test_corrupt_and_mismatched_manifest(self) -> None:
        for payload in ("{broken", json.dumps({"plan_sha256": "0" * 64})):
            with tempfile.TemporaryDirectory(dir=config.PROJECT_ROOT) as tmp:
                target = Path(tmp) / "plan.json"
                shutil.copyfile(M49_PLAN, target)
                (Path(tmp) / "manifest.json").write_text(payload, encoding="utf-8")
                with self.assertRaises(matrix.PlanValidationError):
                    matrix.load_verified_plan(target)

    def test_valid_manifest(self) -> None:
        plan, got = matrix.load_verified_plan(M49_PLAN, M49_SHA)
        self.assertEqual(got, M49_SHA)
        self.assertEqual(plan["counts"]["context_overflow"], 26)


class CliM414(unittest.TestCase):
    def test_plan_and_refresh_require_explicit_outputs(self) -> None:
        with mock.patch.object(matrix, "build_plan") as build:
            self.assertEqual(matrix.main(["--plan"]), 2)
            build.assert_not_called()
        with mock.patch.object(matrix, "write_plan") as write:
            self.assertEqual(matrix.main(["--refresh", "--plan-path", str(M49_PLAN)]), 2)
            write.assert_not_called()

    def test_run_and_resume_require_plan_path(self) -> None:
        with mock.patch.object(matrix, "run_matrix") as run:
            self.assertEqual(matrix.main(["--run", "--approved"]), 2)
            self.assertEqual(matrix.main(["--run", "--approved", "--resume", "/tmp"]), 2)
            run.assert_not_called()

    def test_historical_plan_is_rejected(self) -> None:
        with self.assertRaises(matrix.PlanValidationError):
            matrix.load_verified_plan(matrix.HISTORICAL_PLAN_PATH)


class DuplicateArtifactM414(unittest.TestCase):
    def test_duplicate_run_id_fails_before_writes(self) -> None:
        with tempfile.TemporaryDirectory(dir=config.PROJECT_ROOT) as tmp:
            run_dir = Path(tmp) / "run"
            run_dir.mkdir()
            rows = [json.dumps({"run_id": f"R{i:03d}"}) for i in range(40)]
            (run_dir / "runs.jsonl").write_text("\n".join(rows + [rows[-1]]) + "\n", encoding="utf-8")
            before = (run_dir / "runs.jsonl").read_bytes()
            self.assertEqual(matrix.run_matrix({"cells": []}, run_dir, resume=True), 2)
            self.assertEqual((run_dir / "runs.jsonl").read_bytes(), before)

    def test_artifact_without_journal_row_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory(dir=config.PROJECT_ROOT) as tmp:
            run_dir = Path(tmp) / "run"
            c1, c2 = cell("C01_q01"), cell("C01_q02")
            plan = {"cells": [c1, c2], "model_sha256": {}}
            digest = matrix.plan_sha256(plan)
            prepare_resume_run(run_dir, plan, c1, row(c1, digest))
            artifacts(run_dir, row(c2, digest), answer="keep")
            before_answer = (run_dir / "C01" / "C01_q02" / "answer.txt").read_bytes()
            before_journal = (run_dir / "runs.jsonl").read_bytes()
            with mock.patch.object(matrix.models, "verify_model", side_effect=verify), \
                 mock.patch.object(matrix.memory_guard, "preflight", return_value={"ok": True, "checks": [], "violations": []}), \
                 mock.patch.object(matrix.smoke, "run_one") as run_one:
                code = matrix.run_matrix(plan, run_dir, resume=True)
            self.assertEqual(code, 2)
            self.assertEqual(run_one.call_count, 0)
            self.assertEqual((run_dir / "runs.jsonl").read_bytes(), before_journal)
            self.assertEqual((run_dir / "C01" / "C01_q02" / "answer.txt").read_bytes(), before_answer)


class GuardM414(unittest.TestCase):
    def _run(self, plan: dict, preflight, fake):
        self._tmp = tempfile.TemporaryDirectory(dir=config.PROJECT_ROOT)
        self.addCleanup(self._tmp.cleanup)
        run_dir = Path(self._tmp.name) / "run"
        with mock.patch.object(matrix.models, "verify_model", side_effect=verify), \
             mock.patch.object(matrix.memory_guard, "preflight", side_effect=preflight), \
             mock.patch.object(matrix.smoke, "run_one", side_effect=fake) as run_one:
            try:
                code = matrix.run_matrix(plan, run_dir)
                error = None
            except BaseException as exc:
                code = None
                error = exc
        return code, error, run_dir, run_one

    def test_preflight_runs_before_each_cell_and_overflow_never_spawns(self) -> None:
        c1, c2 = cell("C01_q01"), cell("C01_q02")
        plan = {"cells": [c1, c2], "model_sha256": {}}
        digest = matrix.plan_sha256(plan)
        events = []
        def preflight(*args, **kwargs):
            events.append("guard")
            return {"ok": True, "checks": [], "violations": []}
        def fake(*args, **kwargs):
            events.append("spawn")
            cell_value = next(c for c in plan["cells"] if c["run_id"] == args[0]["id"])
            r = row(cell_value, digest)
            artifacts(Path(args[3]).parent, r)
            return r
        code, error, _run_dir, run_one = self._run(plan, preflight, fake)
        self.assertIsNone(error)
        self.assertEqual(code, 0)
        self.assertEqual(run_one.call_count, 2)
        self.assertEqual(events, ["guard", "guard", "spawn", "guard", "spawn"])

    def test_preflight_exception_records_stopped(self) -> None:
        plan = {"cells": [cell()], "model_sha256": {}}
        preflight = [
            {"ok": True, "checks": [], "violations": []},
            RuntimeError("guard probe"),
        ]
        code, error, run_dir, run_one = self._run(plan, preflight, [])
        self.assertIsInstance(error, RuntimeError)
        self.assertIsNone(code)
        self.assertEqual(run_one.call_count, 0)
        stopped = json.loads((run_dir / "stopped.json").read_text())
        self.assertEqual(stopped["stage"], "preflight_exception")

    def test_sigint_records_stopped(self) -> None:
        plan = {"cells": [cell()], "model_sha256": {}}
        preflight = [
            {"ok": True, "checks": [], "violations": []},
            {"ok": True, "checks": [], "violations": []},
        ]
        def fake(*args, **kwargs):
            raise KeyboardInterrupt()
        code, error, run_dir, run_one = self._run(plan, preflight, fake)
        self.assertIsInstance(error, KeyboardInterrupt)
        self.assertIsNone(code)
        self.assertFalse((run_dir / "runs.jsonl").exists())
        stopped = json.loads((run_dir / "stopped.json").read_text())
        self.assertEqual(stopped["stage"], "sigint")

    def test_overflow_plan_never_reaches_mock_spawn(self) -> None:
        with tempfile.TemporaryDirectory(dir=config.PROJECT_ROOT) as tmp:
            plan = json.loads(M49_PLAN.read_text(encoding="utf-8"))
            run_dir = Path(tmp) / "run"
            spawned = []
            def fake(*args, **kwargs):
                spawned.append(args[0]["id"])
                cell_value = next(c for c in plan["cells"] if c["run_id"] == args[0]["id"])
                r = row(cell_value, matrix.plan_sha256(plan))
                artifacts(run_dir, r)
                return r
            with mock.patch.object(matrix.models, "verify_model", side_effect=verify), \
                 mock.patch.object(matrix.memory_guard, "preflight", return_value={"ok": True, "checks": [], "violations": []}), \
                 mock.patch.object(matrix.smoke, "run_one", side_effect=fake):
                code = matrix.run_matrix(plan, run_dir)
            self.assertEqual(code, 0)
            overflow = {c["run_id"] for c in plan["cells"] if c["status"] == "context_overflow"}
            self.assertEqual(len(spawned), 94)
            self.assertFalse(set(spawned) & overflow)
            rows = [json.loads(line) for line in (run_dir / "runs.jsonl").read_text().splitlines()]
            self.assertEqual(sum(1 for r in rows if r["status"] == "context_overflow"), 26)


class ProgressM414(unittest.TestCase):
    def test_corrupt_progress_is_derived(self) -> None:
        with tempfile.TemporaryDirectory(dir=config.PROJECT_ROOT) as tmp:
            run_dir = Path(tmp) / "run"
            c1 = cell()
            plan = {"cells": [c1], "model_sha256": {}}
            digest = matrix.plan_sha256(plan)
            prepare_resume_run(run_dir, plan, c1, row(c1, digest))
            (run_dir / "progress.json").write_text("{broken", encoding="utf-8")
            before = (run_dir / "runs.jsonl").read_bytes()
            with mock.patch.object(matrix.models, "verify_model", side_effect=verify), \
                 mock.patch.object(matrix.memory_guard, "preflight", return_value={"ok": True, "checks": [], "violations": []}), \
                 mock.patch.object(matrix.smoke, "run_one") as run_one:
                code = matrix.run_matrix(plan, run_dir, resume=True)
            self.assertEqual(code, 0)
            self.assertEqual(run_one.call_count, 0)
            self.assertEqual((run_dir / "runs.jsonl").read_bytes(), before)
            self.assertIn("cells", json.loads((run_dir / "progress.json").read_text()))


class SecurityM414(unittest.TestCase):
    def test_plan_hash_toctou_does_not_accept_swapped_plan(self) -> None:
        with tempfile.TemporaryDirectory(dir=config.PROJECT_ROOT) as tmp:
            target = Path(tmp) / "plan.json"
            original = json.loads(M49_PLAN.read_text(encoding="utf-8"))
            target.write_text(json.dumps(original, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            original_sha = sha(target)
            (Path(tmp) / "manifest.json").write_text(
                json.dumps({"plan_path": str(target), "plan_sha256": original_sha}),
                encoding="utf-8",
            )
            altered = copy.deepcopy(original)
            overflow_cell = next(c for c in altered["cells"] if c["status"] == "context_overflow")
            overflow_cell["status"] = "planned"
            overflow_cell["prompt_tokens"] = 10
            overflow_cell["prompt_tokens_measured"] = 10
            overflow_cell["total_required"] = 202
            overflow_cell["reason"] = None
            altered["counts"]["planned"] += 1
            altered["counts"]["context_overflow"] -= 1
            original_hash = matrix.models.sha256_file
            swapped = {"done": False}
            def swap_hash(path):
                value = original_hash(path)
                if Path(path).resolve() == target.resolve() and not swapped["done"]:
                    swapped["done"] = True
                    target.write_text(json.dumps(altered, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                return value
            loaded = None
            with mock.patch.object(matrix.models, "sha256_file", side_effect=swap_hash):
                try:
                    loaded, _ = matrix.load_verified_plan(target)
                except matrix.PlanValidationError:
                    loaded = None
            if loaded is not None:
                self.assertEqual(loaded["counts"], original["counts"], "TOCTOU swapped plan was accepted")

    def test_concurrent_resume_is_single_owner(self) -> None:
        with tempfile.TemporaryDirectory(dir=config.PROJECT_ROOT) as tmp:
            run_dir = Path(tmp) / "run"
            c1, c2 = cell("C01_q01"), cell("C01_q02")
            plan = {"cells": [c1, c2], "model_sha256": {}}
            digest = matrix.plan_sha256(plan)
            prepare_resume_run(run_dir, plan, c1, row(c1, digest))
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

    def test_symlinked_journal_cannot_write_outside_run_dir(self) -> None:
        with tempfile.TemporaryDirectory(dir=config.PROJECT_ROOT) as tmp:
            run_dir = Path(tmp) / "run"
            outside = Path(tmp) / "outside.jsonl"
            outside.write_text("", encoding="utf-8")
            c1 = cell()
            plan = {"cells": [c1], "model_sha256": {}}
            digest = matrix.plan_sha256(plan)
            run_dir.mkdir(parents=True)
            (run_dir / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
            (run_dir / "run_meta.json").write_text(
                json.dumps({"schema_version": matrix.RUN_META_SCHEMA, "created_at_utc": "x", "plan_sha256": digest, "plan_file_sha256": sha(run_dir / "plan.json"), "source_plan_sha256": None, "plan_version": None}),
                encoding="utf-8",
            )
            (run_dir / "runs.jsonl").symlink_to(outside)
            def fake(*args, **kwargs):
                r = row(c1, digest)
                artifacts(run_dir, r)
                return r
            with mock.patch.object(matrix.models, "verify_model", side_effect=verify), \
                 mock.patch.object(matrix.memory_guard, "preflight", return_value={"ok": True, "checks": [], "violations": []}), \
                 mock.patch.object(matrix.smoke, "run_one", side_effect=fake):
                code = matrix.run_matrix(plan, run_dir, resume=True)
            self.assertEqual(code, 2)
            self.assertEqual(outside.read_bytes(), b"")

    def test_path_outside_project_is_refused(self) -> None:
        with self.assertRaises(PermissionError):
            matrix.write_plan({}, Path("/tmp/m414-outside-plan.json"))
        with tempfile.TemporaryDirectory(dir=config.PROJECT_ROOT) as tmp:
            with self.assertRaises(PermissionError):
                matrix.run_matrix({"cells": []}, Path("/tmp/m414-run-dir"))


class ProtectedM414(unittest.TestCase):
    def test_protected_hashes(self) -> None:
        for relative, expected in PROTECTED.items():
            self.assertEqual(sha(config.PROJECT_ROOT / relative), expected, relative)


if __name__ == "__main__":
    unittest.main()
