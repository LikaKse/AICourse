"""M4.17 offline security regression tests for F1-F5.

No model, tokenizer, smoke CLI, matrix CLI or real run directory is used.
Every spawn site is mocked and every fixture is a temporary directory inside
the project root.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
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

PROJECT = config.PROJECT_ROOT


def sha_file(path: Path) -> str:
    import hashlib

    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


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


def write_artifacts(run_dir: Path, value: dict, answer: str = "ok") -> None:
    base = run_dir / value["config_id"] / value["run_id"]
    base.mkdir(parents=True, exist_ok=True)
    (base / "answer.txt").write_text(answer + "\n", encoding="utf-8")
    (base / "stdout.txt").write_text(answer + "\n", encoding="utf-8")
    (base / "stderr.txt").write_text("", encoding="utf-8")
    (base / "metrics.json").write_text(
        json.dumps(
            {"answer": answer, "answer_chars": len(answer), "status": "completed_valid"}
        ),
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
                "plan_file_sha256": sha_file(run_dir / "plan.json"),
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


class Patched:
    def __init__(self, run_one):
        self.patches = [
            mock.patch.object(matrix.models, "verify_model", side_effect=verified),
            mock.patch.object(
                matrix.memory_guard,
                "preflight",
                return_value={"ok": True, "checks": [], "violations": []},
            ),
            mock.patch.object(matrix.smoke, "run_one", side_effect=run_one),
        ]

    def __enter__(self):
        return [patch.start() for patch in self.patches]

    def __exit__(self, *exc):
        for patch in reversed(self.patches):
            patch.stop()
        return False


# --------------------------------------------------------------------------
# F1 -- hard links
# --------------------------------------------------------------------------


class HardLinkF1(unittest.TestCase):
    def test_write_text_rejects_hardlink_and_preserves_external_bytes(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            tmp = Path(tmpdir)
            root = tmp / "run"
            root.mkdir()
            outside = tmp / "outside.txt"
            outside.write_text("ORIGINAL", encoding="utf-8")
            target = root / "answer.txt"
            os.link(outside, target)
            with self.assertRaises(safeio.UnsafePathError):
                safeio.write_text(target, "NEW", root=root)
            self.assertEqual(outside.read_text(encoding="utf-8"), "ORIGINAL")
            self.assertEqual(target.read_text(encoding="utf-8"), "ORIGINAL")

    def test_append_text_rejects_hardlink_and_preserves_external_bytes(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            tmp = Path(tmpdir)
            root = tmp / "run"
            root.mkdir()
            outside = tmp / "outside.jsonl"
            outside.write_text('{"existing": true}\n', encoding="utf-8")
            target = root / "runs.jsonl"
            os.link(outside, target)
            with self.assertRaises(safeio.UnsafePathError):
                safeio.append_text(target, '{"run_id": "x"}\n', root=root)
            self.assertEqual(
                outside.read_text(encoding="utf-8"), '{"existing": true}\n'
            )

    def test_resume_with_hardlinked_journal_refused_before_spawn(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            tmp = Path(tmpdir)
            run_dir = tmp / "run"
            completed, pending = cell("C01_q01"), cell("C01_q02")
            plan = {"cells": [completed, pending], "model_sha256": {}}
            prepare(run_dir, plan, completed=[completed])
            outside = tmp / "external-journal.jsonl"
            outside.write_bytes((run_dir / "runs.jsonl").read_bytes())
            before = outside.read_bytes()
            (run_dir / "runs.jsonl").unlink()
            os.link(outside, run_dir / "runs.jsonl")
            spawned: list[str] = []
            with Patched(lambda *a, **k: spawned.append(a[0]["id"])), \
                 contextlib.redirect_stderr(io.StringIO()) as err:
                code = matrix.run_matrix(plan, run_dir, resume=True)
            self.assertEqual(code, 2)
            self.assertIn("hard-linked", err.getvalue())
            self.assertEqual(spawned, [])
            self.assertEqual(outside.read_bytes(), before)

    def test_resume_with_hardlinked_artifact_refused_before_spawn(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            tmp = Path(tmpdir)
            run_dir = tmp / "run"
            first, pending = cell("C01_q01"), cell("C01_q02")
            plan = {"cells": [first, pending], "model_sha256": {}}
            prepare(run_dir, plan, completed=[first])
            artifact = run_dir / "C01" / "C01_q01" / "answer.txt"
            outside = tmp / "external-answer.txt"
            outside.write_text("ORIGINAL", encoding="utf-8")
            artifact.unlink()
            os.link(outside, artifact)
            spawned: list[str] = []
            with Patched(lambda *a, **k: spawned.append(a[0]["id"])), \
                 contextlib.redirect_stderr(io.StringIO()) as err:
                code = matrix.run_matrix(plan, run_dir, resume=True)
            self.assertEqual(code, 2)
            self.assertIn("hard-linked", err.getvalue())
            self.assertEqual(spawned, [])
            self.assertEqual(outside.read_text(encoding="utf-8"), "ORIGINAL")

    def test_hardlink_created_immediately_before_replace_is_harmless(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            tmp = Path(tmpdir)
            root = tmp / "run"
            root.mkdir()
            outside = tmp / "outside.txt"
            outside.write_text("ORIGINAL", encoding="utf-8")
            target = root / "answer.txt"
            real_replace = os.replace
            armed = {"value": True}

            def replace_after_link(src, dst, *args, **kwargs):
                if armed["value"] and dst == target.name:
                    armed["value"] = False
                    try:
                        os.unlink(target)
                    except FileNotFoundError:
                        pass
                    os.link(outside, target)
                return real_replace(src, dst, *args, **kwargs)

            with mock.patch.object(safeio.os, "replace", side_effect=replace_after_link):
                safeio.write_text(target, "NEW", root=root)
            self.assertEqual(outside.read_text(encoding="utf-8"), "ORIGINAL")
            self.assertEqual(target.read_text(encoding="utf-8"), "NEW")

    def test_hardlink_created_during_append_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            tmp = Path(tmpdir)
            root = tmp / "run"
            root.mkdir()
            outside = tmp / "outside.jsonl"
            outside.write_text('{"old": true}\n', encoding="utf-8")
            target = root / "runs.jsonl"
            real_replace = safeio._atomic_replace_at_locked
            armed = {"value": True}

            def link_before_replace(parent_fd, name, data, **kwargs):
                if armed["value"]:
                    armed["value"] = False
                    try:
                        os.unlink(target)
                    except FileNotFoundError:
                        pass
                    os.link(outside, target)
                return real_replace(parent_fd, name, data, **kwargs)

            with mock.patch.object(
                safeio, "_atomic_replace_at_locked", side_effect=link_before_replace
            ):
                with self.assertRaises(safeio.UnsafePathError):
                    safeio.append_text(target, '{"new": true}\n', root=root)
            self.assertEqual(
                outside.read_text(encoding="utf-8"), '{"old": true}\n'
            )

    def test_write_and_append_preserve_existing_mode(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            root = Path(tmpdir) / "run"
            root.mkdir()
            target = root / "answer.txt"
            target.write_text("OLD", encoding="utf-8")
            os.chmod(target, 0o640)
            safeio.write_text(target, "NEW", root=root)
            self.assertEqual(target.stat().st_mode & 0o777, 0o640)
            safeio.append_text(target, "-MORE", root=root)
            self.assertEqual(target.stat().st_mode & 0o777, 0o640)
            self.assertEqual(target.read_text(encoding="utf-8"), "NEW-MORE")

    def test_concurrent_appends_do_not_lose_rows(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            root = Path(tmpdir) / "run"
            root.mkdir()
            target = root / "runs.jsonl"
            errors: list[BaseException] = []

            def append_worker(worker: int):
                try:
                    for index in range(10):
                        safeio.append_text(
                            target,
                            json.dumps({"worker": worker, "index": index}) + "\n",
                            root=root,
                        )
                except BaseException as exc:  # pragma: no cover - diagnostic
                    errors.append(exc)

            threads = [threading.Thread(target=append_worker, args=(i,)) for i in range(12)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=30)
            self.assertEqual(errors, [])
            lines = target.read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(lines), 120)
            keys = {
                (json.loads(line)["worker"], json.loads(line)["index"])
                for line in lines
            }
            self.assertEqual(len(keys), 120)

    def test_write_exception_preserves_old_bytes_and_leaves_no_temp(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            root = Path(tmpdir) / "run"
            root.mkdir()
            target = root / "answer.txt"
            target.write_text("OLD", encoding="utf-8")
            with mock.patch.object(
                safeio, "_write_all", side_effect=OSError("disk full")
            ):
                with self.assertRaises(OSError):
                    safeio.write_text(target, "NEW", root=root)
            self.assertEqual(target.read_text(encoding="utf-8"), "OLD")
            leftovers = [p.name for p in root.iterdir() if p.name.endswith(".tmp")]
            self.assertEqual(leftovers, [])


# --------------------------------------------------------------------------
# F2 -- descriptor-based TOCTOU resistance
# --------------------------------------------------------------------------


class DescriptorF2(unittest.TestCase):
    def test_parent_directory_symlink_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            tmp = Path(tmpdir)
            root = tmp / "run"
            root.mkdir()
            outside = tmp / "outside"
            outside.mkdir()
            (root / "C01").symlink_to(outside, target_is_directory=True)
            with self.assertRaises(safeio.UnsafePathError):
                safeio.write_text(root / "C01" / "answer.txt", "x", root=root)
            self.assertEqual(list(outside.iterdir()), [])

    def test_directory_swapped_after_walk_cannot_redirect_write(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            tmp = Path(tmpdir)
            root = tmp / "run"
            cell_dir = root / "C01" / "C01_q01"
            cell_dir.mkdir(parents=True)
            outside = tmp / "outside"
            outside.mkdir()
            target = cell_dir / "answer.txt"
            moved = cell_dir.parent / "C01_q01_moved"
            real_walk = safeio._walk_dirs
            armed = {"value": True}

            def walk_then_swap(root_fd, parts, *args, **kwargs):
                fd = real_walk(root_fd, parts, *args, **kwargs)
                if armed["value"]:
                    armed["value"] = False
                    cell_dir.rename(moved)
                    cell_dir.symlink_to(outside, target_is_directory=True)
                return fd

            with mock.patch.object(safeio, "_walk_dirs", side_effect=walk_then_swap):
                safeio.write_text(target, "RACE", root=root)
            self.assertEqual(list(outside.iterdir()), [])
            self.assertEqual(
                (moved / "answer.txt").read_text(encoding="utf-8"), "RACE"
            )

    def test_directory_swapped_before_temp_creation_cannot_redirect(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            tmp = Path(tmpdir)
            root = tmp / "run"
            cell_dir = root / "C01" / "C01_q01"
            cell_dir.mkdir(parents=True)
            outside = tmp / "outside"
            outside.mkdir()
            target = cell_dir / "answer.txt"
            moved = cell_dir.parent / "C01_q01_moved"
            real_name = safeio._unique_temp_name
            armed = {"value": True}

            def name_then_swap(name):
                if armed["value"]:
                    armed["value"] = False
                    cell_dir.rename(moved)
                    cell_dir.symlink_to(outside, target_is_directory=True)
                return real_name(name)

            with mock.patch.object(safeio, "_unique_temp_name", side_effect=name_then_swap):
                safeio.write_text(target, "RACE", root=root)
            self.assertEqual(list(outside.iterdir()), [])
            self.assertEqual(
                (moved / "answer.txt").read_text(encoding="utf-8"), "RACE"
            )

    def test_directory_swapped_immediately_before_replace_cannot_redirect(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            tmp = Path(tmpdir)
            root = tmp / "run"
            cell_dir = root / "C01" / "C01_q01"
            cell_dir.mkdir(parents=True)
            outside = tmp / "outside"
            outside.mkdir()
            target = cell_dir / "answer.txt"
            moved = cell_dir.parent / "C01_q01_moved"
            real_replace = os.replace
            armed = {"value": True}

            def replace_then_swap(src, dst, *args, **kwargs):
                if armed["value"] and dst == target.name:
                    armed["value"] = False
                    cell_dir.rename(moved)
                    cell_dir.symlink_to(outside, target_is_directory=True)
                return real_replace(src, dst, *args, **kwargs)

            with mock.patch.object(safeio.os, "replace", side_effect=replace_then_swap):
                safeio.write_text(target, "RACE", root=root)
            self.assertEqual(list(outside.iterdir()), [])
            self.assertEqual(
                (moved / "answer.txt").read_text(encoding="utf-8"), "RACE"
            )

    def test_concurrent_directory_substitution_never_escapes(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            tmp = Path(tmpdir)
            root = tmp / "run"
            cell_dir = root / "C01" / "C01_q01"
            cell_dir.mkdir(parents=True)
            outside = tmp / "outside"
            outside.mkdir()
            moved = cell_dir.parent / "C01_q01_moved"
            target = cell_dir / "answer.txt"
            stop = threading.Event()

            def attacker():
                while not stop.is_set():
                    try:
                        cell_dir.rename(moved)
                        cell_dir.symlink_to(outside, target_is_directory=True)
                        cell_dir.unlink()
                        moved.rename(cell_dir)
                    except OSError:
                        pass

            thread = threading.Thread(target=attacker)
            thread.start()
            try:
                for index in range(80):
                    try:
                        safeio.write_text(target, f"v{index}", root=root)
                    except (safeio.UnsafePathError, OSError):
                        # The racing attacker may unlink or rename the verified
                        # directory; the safe outcome is a refusal, never an
                        # outside write.
                        pass
            finally:
                stop.set()
                thread.join(timeout=10)
            self.assertEqual(list(outside.iterdir()), [])

    def test_non_regular_and_traversal_still_rejected(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            tmp = Path(tmpdir)
            root = tmp / "run"
            root.mkdir()
            (root / "summary.json").mkdir()
            with self.assertRaises(safeio.UnsafePathError):
                safeio.write_text(root / "summary.json", "x", root=root)
            outside = tmp / "outside.txt"
            outside.write_text("sentinel", encoding="utf-8")
            with self.assertRaises(safeio.UnsafePathError):
                safeio.write_text(root / ".." / "outside.txt", "x", root=root)
            self.assertEqual(outside.read_text(encoding="utf-8"), "sentinel")


# --------------------------------------------------------------------------
# smoke.py hard-link pre-spawn check
# --------------------------------------------------------------------------


class SmokeHardLink(unittest.TestCase):
    def test_run_one_refuses_hardlinked_artifact_before_popen(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            tmp = Path(tmpdir)
            run_dir = tmp / "run"
            cell_dir = run_dir / "C01" / "C01_q01"
            cell_dir.mkdir(parents=True)
            outside = tmp / "outside-answer.txt"
            outside.write_text("ORIGINAL", encoding="utf-8")
            os.link(outside, cell_dir / "answer.txt")
            value = {
                "id": "C01_q01",
                "model_key": config.MODEL_SPECS[0].key,
                "context_size": 1024,
                "prompt_id": "P1",
                "question_id": "q01",
                "top_k": 1,
            }
            with mock.patch.object(smoke.subprocess, "Popen") as popen, \
                 self.assertRaises(safeio.UnsafePathError):
                smoke.run_one(value, {}, {}, run_dir / "C01", root=run_dir)
            popen.assert_not_called()
            self.assertEqual(outside.read_text(encoding="utf-8"), "ORIGINAL")


# --------------------------------------------------------------------------
# F3 -- fresh-run lock ordering
# --------------------------------------------------------------------------


class FreshLockF3(unittest.TestCase):
    def _run(self, run_dir: Path, plan: dict, fake):
        with Patched(fake):
            return matrix.run_matrix(plan, run_dir)

    def test_lockonly_leftover_is_adopted(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            run_dir = Path(tmpdir) / "run"
            run_dir.mkdir()
            (run_dir / ".m4.lock").write_text("", encoding="utf-8")
            plan = {"cells": [cell()], "model_sha256": {}}
            digest = matrix.plan_sha256(plan)

            def fake(*args, **kwargs):
                write_artifacts(run_dir, plan["cells"][0])
                return row(plan["cells"][0], digest)

            self.assertEqual(self._run(run_dir, plan, fake), 0)
            self.assertTrue((run_dir / "run_meta.json").is_file())
            self.assertTrue((run_dir / "runs.jsonl").is_file())

    def test_plan_leftover_without_run_meta_is_adopted_and_rebound(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            run_dir = Path(tmpdir) / "run"
            run_dir.mkdir()
            (run_dir / ".m4.lock").write_text("", encoding="utf-8")
            (run_dir / "plan.json").write_text("{\"stale\": true}", encoding="utf-8")
            (run_dir / "preflight.json").write_text("{}", encoding="utf-8")
            plan = {"cells": [cell()], "model_sha256": {}}
            digest = matrix.plan_sha256(plan)

            def fake(*args, **kwargs):
                write_artifacts(run_dir, plan["cells"][0])
                return row(plan["cells"][0], digest)

            self.assertEqual(self._run(run_dir, plan, fake), 0)
            stored = json.loads((run_dir / "plan.json").read_text(encoding="utf-8"))
            self.assertEqual(matrix.plan_sha256(stored), digest)

    def test_initialized_directory_is_still_refused(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            run_dir = Path(tmpdir) / "run"
            plan = {"cells": [cell()], "model_sha256": {}}
            prepare(run_dir, plan)
            with Patched(lambda *a, **k: self.fail("spawned")), \
                 contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(matrix.run_matrix(plan, run_dir), 2)

    def test_lock_is_held_before_initialization_writes(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            run_dir = Path(tmpdir) / "run"
            plan = {"cells": [cell()], "model_sha256": {}}
            digest = matrix.plan_sha256(plan)
            state = {"held": False}
            seen: list[bool] = []
            real_acquire = matrix.RunLock.acquire
            real_write = matrix._atomic_write_json

            def acquire(self):
                result = real_acquire(self)
                state["held"] = result
                return result

            def write(path, *args, **kwargs):
                seen.append(state["held"])
                return real_write(path, *args, **kwargs)

            def fake(*args, **kwargs):
                write_artifacts(run_dir, plan["cells"][0])
                return row(plan["cells"][0], digest)

            with mock.patch.object(matrix.RunLock, "acquire", acquire), \
                 mock.patch.object(matrix, "_atomic_write_json", write), \
                 Patched(fake):
                self.assertEqual(matrix.run_matrix(plan, run_dir), 0)
            self.assertGreaterEqual(len(seen), 3)
            self.assertTrue(all(seen), seen)

    def test_failed_lock_leaves_adoptable_directory_and_next_run_succeeds(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            run_dir = Path(tmpdir) / "run"
            plan = {"cells": [cell()], "model_sha256": {}}
            digest = matrix.plan_sha256(plan)
            with mock.patch.object(matrix.RunLock, "acquire", return_value=False), \
                 Patched(lambda *a, **k: self.fail("spawned")), \
                 contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(matrix.run_matrix(plan, run_dir), 2)
            self.assertTrue(matrix._fresh_dir_adoptable(run_dir))

            def fake(*args, **kwargs):
                write_artifacts(run_dir, plan["cells"][0])
                return row(plan["cells"][0], digest)

            self.assertEqual(self._run(run_dir, plan, fake), 0)


# --------------------------------------------------------------------------
# F4 -- unique resume evidence
# --------------------------------------------------------------------------


class ResumeEvidenceF4(unittest.TestCase):
    def test_same_second_summaries_are_unique_and_preserved(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            run_dir = Path(tmpdir) / "run"
            plan = {"cells": [cell()], "model_sha256": {}}
            prepare(run_dir, plan, completed=[cell()])
            (run_dir / "summary.json").write_text("{}", encoding="utf-8")
            with Patched(lambda *a, **k: self.fail("spawned")), \
                 mock.patch.object(
                     matrix, "utc_stamp", return_value="20260101T000000Z"
                 ):
                self.assertEqual(matrix.run_matrix(plan, run_dir, resume=True), 0)
                first = sorted(run_dir.glob("summary_resume_20260101T000000Z_*.json"))
                self.assertEqual(len(first), 1)
                first[0].write_text("SENTINEL", encoding="utf-8")
                self.assertEqual(matrix.run_matrix(plan, run_dir, resume=True), 0)
                second = sorted(run_dir.glob("summary_resume_20260101T000000Z_*.json"))
            self.assertEqual(len(second), 2)
            self.assertEqual(first[0].read_text(encoding="utf-8"), "SENTINEL")

    def test_same_second_stopped_evidence_is_unique(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            run_dir = Path(tmpdir) / "run"
            plan = {"cells": [cell()], "model_sha256": {}}
            prepare(run_dir, plan, completed=[cell()])
            (run_dir / "stopped.json").write_text("{}", encoding="utf-8")
            with Patched(lambda *a, **k: self.fail("spawned")), \
                 mock.patch.object(
                     matrix, "utc_stamp", return_value="20260101T000000Z"
                 ):
                self.assertEqual(matrix.run_matrix(plan, run_dir, resume=True), 0)
                self.assertEqual(matrix.run_matrix(plan, run_dir, resume=True), 0)
                files = sorted(run_dir.glob("stopped_resume_20260101T000000Z_*.json"))
            self.assertEqual(len(files), 2)


# --------------------------------------------------------------------------
# F5 -- exclusive plan creation
# --------------------------------------------------------------------------


class PlanRaceF5(unittest.TestCase):
    def test_existing_plan_is_refused_without_change(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            target = Path(tmpdir) / "plan.json"
            target.write_text("SENTINEL", encoding="utf-8")
            with self.assertRaises(PermissionError):
                matrix.write_plan({"cells": []}, target)
            self.assertEqual(target.read_text(encoding="utf-8"), "SENTINEL")

    def test_concurrent_writers_have_exactly_one_winner(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            target = Path(tmpdir) / "plan.json"
            barrier = threading.Barrier(8, timeout=10)
            outcomes: list[object] = []
            lock = threading.Lock()

            def work(index: int):
                try:
                    barrier.wait()
                    matrix.write_plan({"writer": index}, target)
                    outcome = ("ok", index)
                except PermissionError:
                    outcome = ("refused", index)
                except BaseException as exc:  # pragma: no cover - diagnostic
                    outcome = ("error", type(exc).__name__)
                with lock:
                    outcomes.append(outcome)

            threads = [threading.Thread(target=work, args=(i,)) for i in range(8)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=15)
            winners = [item for item in outcomes if item[0] == "ok"]
            refused = [item for item in outcomes if item[0] == "refused"]
            self.assertEqual(len(winners), 1, outcomes)
            self.assertEqual(len(refused), 7, outcomes)
            self.assertEqual(
                json.loads(target.read_text(encoding="utf-8")),
                {"writer": winners[0][1]},
            )
            self.assertEqual(
                [p.name for p in Path(tmpdir).iterdir() if p.name.endswith(".tmp")],
                [],
            )


if __name__ == "__main__":
    unittest.main()
