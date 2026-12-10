"""M4.18 independent read-only probes.

Offline/mocked only.  All fixtures are temporary directories inside the
project.  No model, tokenizer, smoke CLI, matrix CLI or real run directory is
used.  Every experiment spawn site is mocked; one Python helper process is used
only to test cross-process flock/crash release (not an experiment process).
"""

from __future__ import annotations

import contextlib
import fcntl
import hashlib
import inspect
import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import config
import matrix
import safeio
import smoke

PROJECT = config.PROJECT_ROOT


def sha(path: Path) -> str:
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


def row(value: dict, digest: str) -> dict:
    return {
        "run_id": value["run_id"],
        "config_id": value["config_id"],
        "model_key": value["model_key"],
        "context_size": value["context_size"],
        "prompt_id": value["prompt_id"],
        "question_id": value["question_id"],
        "top_k": value["top_k"],
        "plan_sha256": digest,
        "prompt_sha256": value["prompt_sha256"],
        "status": "completed_valid",
        "exit_code": 0,
        "guard": {"stop_requested": False, "termination": None},
    }


def artifacts(run_dir: Path, value: dict) -> None:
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
    (run_dir / "plan.json").write_bytes(json.dumps(plan).encode("utf-8"))
    (run_dir / "run_meta.json").write_text(
        json.dumps(
            {
                "schema_version": matrix.RUN_META_SCHEMA,
                "created_at_utc": "2026-01-01T00:00:00Z",
                "plan_sha256": digest,
                "plan_file_sha256": sha(run_dir / "plan.json"),
                "source_plan_sha256": None,
                "plan_version": plan.get("plan_version"),
            }
        ),
        encoding="utf-8",
    )
    rows = []
    for value in completed:
        rows.append(row(value, digest))
        artifacts(run_dir, value)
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


# ==========================================================================
# F1 -- hard links
# ==========================================================================


class HardLinksF1(unittest.TestCase):
    def test_write_hardlink_is_refused_and_external_inode_unchanged(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            tmp = Path(tmpdir)
            root = tmp / "run"
            root.mkdir()
            outside = tmp / "outside.txt"
            outside.write_text("EXTERNAL", encoding="utf-8")
            inode = outside.stat().st_ino
            target = root / "answer.txt"
            os.link(outside, target)
            with self.assertRaises(safeio.UnsafePathError):
                safeio.write_text(target, "ATTACK", root=root)
            self.assertEqual(outside.read_text(encoding="utf-8"), "EXTERNAL")
            self.assertEqual(outside.stat().st_ino, inode)
            self.assertEqual(target.stat().st_ino, inode)

    def test_append_hardlink_is_refused_and_external_inode_unchanged(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            tmp = Path(tmpdir)
            root = tmp / "run"
            root.mkdir()
            outside = tmp / "outside.jsonl"
            outside.write_text('{"old": 1}\n', encoding="utf-8")
            inode = outside.stat().st_ino
            target = root / "runs.jsonl"
            os.link(outside, target)
            with self.assertRaises(safeio.UnsafePathError):
                safeio.append_text(target, '{"new": 2}\n', root=root)
            self.assertEqual(outside.read_text(encoding="utf-8"), '{"old": 1}\n')
            self.assertEqual(outside.stat().st_ino, inode)

    def test_atomic_json_hardlink_is_refused(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            tmp = Path(tmpdir)
            root = tmp / "run"
            root.mkdir()
            outside = tmp / "outside.json"
            outside.write_text('{"original": true}', encoding="utf-8")
            target = root / "progress.json"
            os.link(outside, target)
            with self.assertRaises(safeio.UnsafePathError):
                safeio.atomic_write_json(target, {"new": True}, root=root)
            self.assertEqual(outside.read_text(encoding="utf-8"), '{"original": true}')

    def test_smoke_artifacts_reject_hardlink(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            tmp = Path(tmpdir)
            run_dir = tmp / "run"
            cell_dir = run_dir / "C01" / "C01_q01"
            cell_dir.mkdir(parents=True)
            outside = tmp / "outside-answer.txt"
            outside.write_text("EXTERNAL", encoding="utf-8")
            os.link(outside, cell_dir / "answer.txt")
            with self.assertRaises(safeio.UnsafePathError):
                smoke.RunArtifacts(cell_dir, root=run_dir).write_text(
                    "answer.txt", "ATTACK"
                )
            self.assertEqual(outside.read_text(encoding="utf-8"), "EXTERNAL")

    def test_resume_hardlinked_journal_refused_before_spawn(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            tmp = Path(tmpdir)
            run_dir = tmp / "run"
            done, pending = cell("C01_q01"), cell("C01_q02")
            plan = {"cells": [done, pending], "model_sha256": {}}
            prepare(run_dir, plan, completed=[done])
            outside = tmp / "external.jsonl"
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

    def test_resume_hardlinked_answer_refused_before_spawn(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            tmp = Path(tmpdir)
            run_dir = tmp / "run"
            done, pending = cell("C01_q01"), cell("C01_q02")
            plan = {"cells": [done, pending], "model_sha256": {}}
            prepare(run_dir, plan, completed=[done])
            target = run_dir / "C01" / "C01_q01" / "answer.txt"
            outside = tmp / "external-answer.txt"
            outside.write_text("EXTERNAL", encoding="utf-8")
            target.unlink()
            os.link(outside, target)
            spawned: list[str] = []
            with Patched(lambda *a, **k: spawned.append(a[0]["id"])), \
                 contextlib.redirect_stderr(io.StringIO()) as err:
                code = matrix.run_matrix(plan, run_dir, resume=True)
            self.assertEqual(code, 2)
            self.assertIn("hard-linked", err.getvalue())
            self.assertEqual(spawned, [])
            self.assertEqual(outside.read_text(encoding="utf-8"), "EXTERNAL")

    def test_hardlink_created_during_write_does_not_modify_external(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            tmp = Path(tmpdir)
            root = tmp / "run"
            root.mkdir()
            outside = tmp / "outside.txt"
            outside.write_text("EXTERNAL", encoding="utf-8")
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
            self.assertEqual(outside.read_text(encoding="utf-8"), "EXTERNAL")
            self.assertEqual(target.read_text(encoding="utf-8"), "NEW")

    def test_hardlink_created_during_append_is_refused(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            tmp = Path(tmpdir)
            root = tmp / "run"
            root.mkdir()
            outside = tmp / "outside.jsonl"
            outside.write_text('{"old": 1}\n', encoding="utf-8")
            target = root / "runs.jsonl"
            real_locked = safeio._atomic_replace_at_locked
            armed = {"value": True}

            def link_first(parent_fd, name, data, **kwargs):
                if armed["value"]:
                    armed["value"] = False
                    try:
                        os.unlink(target)
                    except FileNotFoundError:
                        pass
                    os.link(outside, target)
                return real_locked(parent_fd, name, data, **kwargs)

            with mock.patch.object(
                safeio, "_atomic_replace_at_locked", side_effect=link_first
            ):
                with self.assertRaises(safeio.UnsafePathError):
                    safeio.append_text(target, '{"new": 2}\n', root=root)
            self.assertEqual(outside.read_text(encoding="utf-8"), '{"old": 1}\n')

    def test_interrupted_write_preserves_old_target(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            root = Path(tmpdir) / "run"
            root.mkdir()
            target = root / "answer.txt"
            target.write_text("OLD", encoding="utf-8")
            real_write_all = safeio._write_all

            def partial(fd, data):
                real_write_all(fd, data[:2])
                raise OSError("simulated disk failure")

            with mock.patch.object(safeio, "_write_all", side_effect=partial):
                with self.assertRaises(OSError):
                    safeio.write_text(target, "NEW", root=root)
            self.assertEqual(target.read_text(encoding="utf-8"), "OLD")
            self.assertEqual(
                [p.name for p in root.iterdir() if p.name.endswith(".tmp")], []
            )

    def test_replace_failure_preserves_old_target_and_cleans_temp(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            root = Path(tmpdir) / "run"
            root.mkdir()
            target = root / "answer.txt"
            target.write_text("OLD", encoding="utf-8")
            with mock.patch.object(
                safeio.os, "replace", side_effect=OSError("simulated replace failure")
            ):
                with self.assertRaises(OSError):
                    safeio.write_text(target, "NEW", root=root)
            self.assertEqual(target.read_text(encoding="utf-8"), "OLD")
            self.assertEqual(
                [p.name for p in root.iterdir() if p.name.endswith(".tmp")], []
            )

    def test_mode_is_preserved(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            root = Path(tmpdir) / "run"
            root.mkdir()
            target = root / "answer.txt"
            target.write_text("OLD", encoding="utf-8")
            os.chmod(target, 0o640)
            safeio.write_text(target, "NEW", root=root)
            self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o640)
            safeio.append_text(target, "-MORE", root=root)
            self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o640)
            self.assertEqual(target.read_text(encoding="utf-8"), "NEW-MORE")

    def test_concurrent_appends_do_not_lose_rows(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            root = Path(tmpdir) / "run"
            root.mkdir()
            target = root / "runs.jsonl"
            errors: list[BaseException] = []

            def worker(index: int):
                try:
                    for row_index in range(8):
                        safeio.append_text(
                            target,
                            json.dumps({"w": index, "r": row_index}) + "\n",
                            root=root,
                        )
                except BaseException as exc:  # pragma: no cover
                    errors.append(exc)

            threads = [threading.Thread(target=worker, args=(i,)) for i in range(10)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=30)
            self.assertEqual(errors, [])
            rows = [json.loads(line) for line in target.read_text().splitlines()]
            self.assertEqual(len(rows), 80)
            self.assertEqual({(item["w"], item["r"]) for item in rows}, {
                (w, r) for w in range(10) for r in range(8)
            })

    def test_atomic_json_never_exposes_partial_content(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            root = Path(tmpdir) / "run"
            root.mkdir()
            target = root / "progress.json"
            safeio.atomic_write_json(target, {"value": 0}, root=root)
            stop = threading.Event()
            failures: list[str] = []

            def reader():
                while not stop.is_set():
                    try:
                        json.loads(target.read_text(encoding="utf-8"))
                    except json.JSONDecodeError as exc:
                        failures.append(str(exc))

            thread = threading.Thread(target=reader)
            thread.start()
            try:
                for index in range(150):
                    safeio.atomic_write_json(target, {"value": index}, root=root)
            finally:
                stop.set()
                thread.join(timeout=10)
            self.assertEqual(failures, [])
            self.assertEqual(
                [p.name for p in root.iterdir() if p.name.endswith(".tmp")], []
            )


# ==========================================================================
# F2 -- descriptor traversal / TOCTOU
# ==========================================================================


class DescriptorF2(unittest.TestCase):
    def test_source_uses_descriptor_primitives(self) -> None:
        source = inspect.getsource(safeio)
        for token in (
            "dir_fd=parent_fd",
            "src_dir_fd=parent_fd",
            "dst_dir_fd=parent_fd",
            "follow_symlinks=False",
            "O_NOFOLLOW",
            "O_DIRECTORY",
        ):
            self.assertIn(token, source)

    def test_parent_symlink_rejected(self) -> None:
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

    def test_swap_after_walk_cannot_redirect(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            tmp = Path(tmpdir)
            root = tmp / "run"
            cell_dir = root / "C01" / "C01_q01"
            cell_dir.mkdir(parents=True)
            outside = tmp / "outside"
            outside.mkdir()
            target = cell_dir / "answer.txt"
            moved = cell_dir.parent / "moved"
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
            self.assertEqual((moved / "answer.txt").read_text(), "RACE")

    def test_swap_before_temp_creation_cannot_redirect(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            tmp = Path(tmpdir)
            root = tmp / "run"
            cell_dir = root / "C01" / "C01_q01"
            cell_dir.mkdir(parents=True)
            outside = tmp / "outside"
            outside.mkdir()
            target = cell_dir / "answer.txt"
            moved = cell_dir.parent / "moved"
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
            self.assertEqual((moved / "answer.txt").read_text(), "RACE")

    def test_swap_before_replace_cannot_redirect(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            tmp = Path(tmpdir)
            root = tmp / "run"
            cell_dir = root / "C01" / "C01_q01"
            cell_dir.mkdir(parents=True)
            outside = tmp / "outside"
            outside.mkdir()
            target = cell_dir / "answer.txt"
            moved = cell_dir.parent / "moved"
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
            self.assertEqual((moved / "answer.txt").read_text(), "RACE")

    def test_concurrent_symlink_churn_never_escapes(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            tmp = Path(tmpdir)
            root = tmp / "run"
            cell_dir = root / "C01" / "C01_q01"
            cell_dir.mkdir(parents=True)
            outside = tmp / "outside"
            outside.mkdir()
            moved = cell_dir.parent / "moved"
            target = cell_dir / "answer.txt"
            stop = threading.Event()

            def churn():
                while not stop.is_set():
                    try:
                        cell_dir.rename(moved)
                        cell_dir.symlink_to(outside, target_is_directory=True)
                        cell_dir.unlink()
                        moved.rename(cell_dir)
                    except OSError:
                        pass

            thread = threading.Thread(target=churn)
            thread.start()
            try:
                for index in range(120):
                    try:
                        safeio.write_text(target, f"v{index}", root=root)
                    except (safeio.UnsafePathError, OSError):
                        pass
            finally:
                stop.set()
                thread.join(timeout=10)
            self.assertEqual(list(outside.iterdir()), [])

    def test_directory_flock_supported_on_macos(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            fd1 = os.open(tmpdir, os.O_RDONLY | os.O_DIRECTORY)
            fd2 = os.open(tmpdir, os.O_RDONLY | os.O_DIRECTORY)
            try:
                fcntl.flock(fd1, fcntl.LOCK_EX | fcntl.LOCK_NB)
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(fd2, fcntl.LOCK_EX | fcntl.LOCK_NB)
            finally:
                os.close(fd2)
                fcntl.flock(fd1, fcntl.LOCK_UN)
                os.close(fd1)

    def test_append_blocks_while_directory_lock_is_held(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            root = Path(tmpdir) / "run"
            root.mkdir()
            target = root / "runs.jsonl"
            lock_fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
            fcntl.flock(lock_fd, fcntl.LOCK_EX)
            done = threading.Event()

            def append():
                safeio.append_text(target, '{"row": 1}\n', root=root)
                done.set()

            thread = threading.Thread(target=append)
            thread.start()
            try:
                self.assertFalse(done.wait(timeout=0.3), "append did not block")
            finally:
                fcntl.flock(lock_fd, fcntl.LOCK_UN)
                os.close(lock_fd)
            thread.join(timeout=10)
            self.assertTrue(done.is_set())
            self.assertEqual(target.read_text(), '{"row": 1}\n')

    def test_mixed_append_and_atomic_write_do_not_deadlock(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            root = Path(tmpdir) / "run"
            root.mkdir()
            journal = root / "runs.jsonl"
            progress = root / "progress.json"
            errors: list[BaseException] = []
            finished = threading.Event()

            def append_worker():
                try:
                    for index in range(50):
                        safeio.append_text(journal, f'{{"i": {index}}}\n', root=root)
                except BaseException as exc:  # pragma: no cover
                    errors.append(exc)

            def write_worker():
                try:
                    for index in range(50):
                        safeio.atomic_write_json(progress, {"i": index}, root=root)
                except BaseException as exc:  # pragma: no cover
                    errors.append(exc)

            threads = [threading.Thread(target=append_worker), threading.Thread(target=write_worker)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=30)
            finished.set()
            self.assertFalse(any(thread.is_alive() for thread in threads), "deadlock")
            self.assertEqual(errors, [])
            self.assertEqual(len(journal.read_text().splitlines()), 50)

    def test_symlink_final_and_non_regular_rejected(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            tmp = Path(tmpdir)
            root = tmp / "run"
            root.mkdir()
            outside = tmp / "outside.txt"
            outside.write_text("EXTERNAL", encoding="utf-8")
            (root / "answer.txt").symlink_to(outside)
            with self.assertRaises(safeio.UnsafePathError):
                safeio.write_text(root / "answer.txt", "x", root=root)
            with self.assertRaises(safeio.UnsafePathError):
                safeio.read_text(root / "answer.txt", root=root)
            (root / "summary.json").mkdir()
            with self.assertRaises(safeio.UnsafePathError):
                safeio.atomic_write_json(root / "summary.json", {}, root=root)
            self.assertEqual(outside.read_text(encoding="utf-8"), "EXTERNAL")


# ==========================================================================
# F3 -- fresh-run lock ordering / crash recovery
# ==========================================================================


class FreshLockF3(unittest.TestCase):
    def _run(self, run_dir: Path, plan: dict, fake):
        with Patched(fake):
            return matrix.run_matrix(plan, run_dir)

    def _fake(self, run_dir: Path, value: dict, digest: str):
        def fake(*args, **kwargs):
            artifacts(run_dir, value)
            return row(value, digest)

        return fake

    def test_lock_is_held_before_every_init_write(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            run_dir = Path(tmpdir) / "run"
            value = cell()
            plan = {"cells": [value], "model_sha256": {}}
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

            with mock.patch.object(matrix.RunLock, "acquire", acquire), \
                 mock.patch.object(matrix, "_atomic_write_json", write), \
                 Patched(self._fake(run_dir, value, digest)):
                self.assertEqual(matrix.run_matrix(plan, run_dir), 0)
            self.assertTrue(seen and all(seen), seen)
            self.assertGreaterEqual(len(seen), 3)

    def test_lockonly_leftover_adopted(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            run_dir = Path(tmpdir) / "run"
            run_dir.mkdir()
            (run_dir / ".m4.lock").write_text("", encoding="utf-8")
            value = cell()
            plan = {"cells": [value], "model_sha256": {}}
            digest = matrix.plan_sha256(plan)
            self.assertEqual(self._run(run_dir, plan, self._fake(run_dir, value, digest)), 0)

    def test_plan_leftover_adopted_and_rebound(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            run_dir = Path(tmpdir) / "run"
            run_dir.mkdir()
            (run_dir / ".m4.lock").write_text("", encoding="utf-8")
            (run_dir / "plan.json").write_text('{"stale": true}', encoding="utf-8")
            (run_dir / "preflight.json").write_text("{}", encoding="utf-8")
            value = cell()
            plan = {"cells": [value], "model_sha256": {}}
            digest = matrix.plan_sha256(plan)
            self.assertEqual(self._run(run_dir, plan, self._fake(run_dir, value, digest)), 0)
            self.assertEqual(matrix.plan_sha256(json.loads((run_dir / "plan.json").read_text())), digest)

    def test_run_meta_leftover_is_not_adopted_but_resume_works(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            run_dir = Path(tmpdir) / "run"
            value = cell()
            plan = {"cells": [value], "model_sha256": {}}
            digest = prepare(run_dir, plan)
            with Patched(lambda *a, **k: self.fail("spawned")), \
                 contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(matrix.run_matrix(plan, run_dir), 2)
            fake = self._fake(run_dir, value, digest)
            with Patched(fake):
                self.assertEqual(matrix.run_matrix(plan, run_dir, resume=True), 0)
            self.assertTrue((run_dir / "summary.json").is_file())

    def test_runs_or_unrelated_leftover_not_adopted(self) -> None:
        for name in ("runs.jsonl", "sentinel.txt"):
            with self.subTest(name=name), \
                 tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
                run_dir = Path(tmpdir) / "run"
                run_dir.mkdir()
                (run_dir / name).write_text("x", encoding="utf-8")
                plan = {"cells": [cell()], "model_sha256": {}}
                with Patched(lambda *a, **k: self.fail("spawned")), \
                     contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(matrix.run_matrix(plan, run_dir), 2)
                self.assertEqual((run_dir / name).read_text(), "x")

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
                artifacts(run_dir, value)
                return row(value, digest)

            def work():
                try:
                    barrier.wait()
                    results.append(matrix.run_matrix(plan, run_dir))
                except BaseException as exc:  # pragma: no cover
                    results.append(type(exc).__name__)

            with mock.patch.object(matrix.models, "verify_model", side_effect=verified), \
                 mock.patch.object(matrix.memory_guard, "preflight",
                                   return_value={"ok": True, "checks": [], "violations": []}), \
                 mock.patch.object(matrix.smoke, "run_one", side_effect=fake):
                threads = [threading.Thread(target=work) for _ in range(2)]
                for thread in threads:
                    thread.start()
                for thread in threads:
                    thread.join(timeout=15)
            self.assertIn(0, results)
            self.assertIn(2, results)
            self.assertEqual(spawned, ["C01_q01"])
            self.assertEqual(len((run_dir / "runs.jsonl").read_text().splitlines()), 1)

    def test_resume_and_fresh_cannot_share_the_dir(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            run_dir = Path(tmpdir) / "run"
            done, pending = cell("C01_q01"), cell("C01_q02")
            plan = {"cells": [done, pending], "model_sha256": {}}
            digest = prepare(run_dir, plan, completed=[done])
            entered = threading.Event()
            release = threading.Event()
            spawned: list[str] = []

            def fake(*args, **kwargs):
                entered.set()
                release.wait(timeout=5)
                artifacts(run_dir, pending)
                spawned.append(pending["run_id"])
                return row(pending, digest)

            def resume_work():
                matrix.run_matrix(plan, run_dir, resume=True)

            with Patched(fake):
                thread = threading.Thread(target=resume_work)
                thread.start()
                self.assertTrue(entered.wait(timeout=5))
                before = (run_dir / "runs.jsonl").read_bytes()
                with contextlib.redirect_stderr(io.StringIO()):
                    code = matrix.run_matrix(plan, run_dir)
                self.assertEqual(code, 2)
                self.assertEqual((run_dir / "runs.jsonl").read_bytes(), before)
                release.set()
                thread.join(timeout=10)
            self.assertEqual(spawned, ["C01_q02"])

    def test_lock_file_symlink_and_hardlink_are_refused(self) -> None:
        for kind in ("symlink", "hardlink"):
            with self.subTest(kind=kind), \
                 tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
                tmp = Path(tmpdir)
                run_dir = tmp / "run"
                value = cell()
                plan = {"cells": [value], "model_sha256": {}}
                prepare(run_dir, plan, completed=[value])
                outside = tmp / "outside-lock"
                outside.write_text("EXTERNAL", encoding="utf-8")
                lock_path = run_dir / ".m4.lock"
                if kind == "symlink":
                    lock_path.symlink_to(outside)
                else:
                    os.link(outside, lock_path)
                spawned: list[str] = []
                with Patched(lambda *a, **k: spawned.append(a[0]["id"])), \
                     contextlib.redirect_stderr(io.StringIO()):
                    code = matrix.run_matrix(plan, run_dir, resume=True)
                self.assertEqual(code, 2)
                self.assertEqual(spawned, [])
                self.assertEqual(outside.read_text(encoding="utf-8"), "EXTERNAL")

    def test_symlinked_run_dir_outside_project_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as outside_tmp:
            outside = Path(outside_tmp)
            with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
                link = Path(tmpdir) / "run"
                link.symlink_to(outside, target_is_directory=True)
                plan = {"cells": [cell()], "model_sha256": {}}
                with Patched(lambda *a, **k: self.fail("spawned")):
                    with self.assertRaises(PermissionError):
                        matrix.run_matrix(plan, link)
            self.assertEqual(list(outside.iterdir()), [])


# ==========================================================================
# F4 -- unique resume evidence
# ==========================================================================


class EvidenceF4(unittest.TestCase):
    def test_same_second_summary_files_are_unique(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            run_dir = Path(tmpdir) / "run"
            value = cell()
            plan = {"cells": [value], "model_sha256": {}}
            prepare(run_dir, plan, completed=[value])
            (run_dir / "summary.json").write_text("{}", encoding="utf-8")
            with Patched(lambda *a, **k: self.fail("spawned")), \
                 mock.patch.object(matrix, "utc_stamp", return_value="20260101T000000Z"):
                self.assertEqual(matrix.run_matrix(plan, run_dir, resume=True), 0)
                first = sorted(run_dir.glob("summary_resume_20260101T000000Z_*.json"))
                self.assertEqual(len(first), 1)
                first[0].write_text("SENTINEL", encoding="utf-8")
                self.assertEqual(matrix.run_matrix(plan, run_dir, resume=True), 0)
                total = sorted(run_dir.glob("summary_resume_20260101T000000Z_*.json"))
            self.assertEqual(len(total), 2)
            self.assertEqual(first[0].read_text(), "SENTINEL")
            for path in total:
                self.assertRegex(path.name, r"^summary_resume_20260101T000000Z_\d+_[0-9a-f]{8}\.json$")

    def test_same_second_stopped_files_are_unique(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            run_dir = Path(tmpdir) / "run"
            value = cell()
            plan = {"cells": [value], "model_sha256": {}}
            prepare(run_dir, plan, completed=[value])
            (run_dir / "stopped.json").write_text("{}", encoding="utf-8")
            with Patched(lambda *a, **k: self.fail("spawned")), \
                 mock.patch.object(matrix, "utc_stamp", return_value="20260101T000000Z"):
                self.assertEqual(matrix.run_matrix(plan, run_dir, resume=True), 0)
                self.assertEqual(matrix.run_matrix(plan, run_dir, resume=True), 0)
                total = sorted(run_dir.glob("stopped_resume_20260101T000000Z_*.json"))
            self.assertEqual(len(total), 2)


# ==========================================================================
# F5 -- exclusive plan creation
# ==========================================================================


class PlanRaceF5(unittest.TestCase):
    def test_existing_plan_is_untouched(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            target = Path(tmpdir) / "plan.json"
            target.write_text("SENTINEL", encoding="utf-8")
            with self.assertRaises(PermissionError):
                matrix.write_plan({"x": 1}, target)
            self.assertEqual(target.read_text(), "SENTINEL")

    def test_concurrent_writers_one_winner(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            target = Path(tmpdir) / "plan.json"
            barrier = threading.Barrier(12, timeout=10)
            outcomes: list[tuple[str, int]] = []
            lock = threading.Lock()

            def work(index: int):
                try:
                    barrier.wait()
                    matrix.write_plan({"writer": index}, target)
                    outcome = ("ok", index)
                except PermissionError:
                    outcome = ("refused", index)
                except BaseException as exc:  # pragma: no cover
                    outcome = ("error", index)
                with lock:
                    outcomes.append(outcome)

            threads = [threading.Thread(target=work, args=(i,)) for i in range(12)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=15)
            winners = [item for item in outcomes if item[0] == "ok"]
            refused = [item for item in outcomes if item[0] == "refused"]
            self.assertEqual(len(winners), 1, outcomes)
            self.assertEqual(len(refused), 11, outcomes)
            self.assertEqual(json.loads(target.read_text()), {"writer": winners[0][1]})
            self.assertEqual([p for p in Path(tmpdir).iterdir() if p.name.endswith(".tmp")], [])

    def test_link_failure_cleans_temp(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            target = Path(tmpdir) / "plan.json"
            with mock.patch.object(safeio.os, "link", side_effect=OSError("no links")):
                with self.assertRaises(OSError):
                    matrix.write_plan({"x": 1}, target)
            self.assertFalse(target.exists())
            self.assertEqual([p for p in Path(tmpdir).iterdir() if p.name.endswith(".tmp")], [])

    def test_symlink_target_refused(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            tmp = Path(tmpdir)
            outside = tmp / "outside.json"
            outside.write_text("EXTERNAL", encoding="utf-8")
            target = tmp / "plan.json"
            target.symlink_to(outside)
            with self.assertRaises(PermissionError):
                matrix.write_plan({"x": 1}, target)
            self.assertEqual(outside.read_text(), "EXTERNAL")


# ==========================================================================
# F6 -- runtime single-owner + cross-process lock
# ==========================================================================


class ConcurrencyF6(unittest.TestCase):
    def test_two_fresh_runs_single_owner_runtime(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            run_dir = Path(tmpdir) / "run"
            value = cell()
            plan = {"cells": [value], "model_sha256": {}}
            digest = matrix.plan_sha256(plan)
            results: list[int] = []
            spawned: list[str] = []
            barrier = threading.Barrier(2, timeout=10)

            def fake(*args, **kwargs):
                spawned.append(args[0]["id"])
                artifacts(run_dir, value)
                return row(value, digest)

            def work():
                barrier.wait()
                results.append(matrix.run_matrix(plan, run_dir))

            with mock.patch.object(matrix.models, "verify_model", side_effect=verified), \
                 mock.patch.object(matrix.memory_guard, "preflight",
                                   return_value={"ok": True, "checks": [], "violations": []}), \
                 mock.patch.object(matrix.smoke, "run_one", side_effect=fake):
                threads = [threading.Thread(target=work) for _ in range(2)]
                for thread in threads:
                    thread.start()
                for thread in threads:
                    thread.join(timeout=15)
            self.assertEqual(sorted(results), [0, 2])
            self.assertEqual(spawned, ["C01_q01"])
            self.assertEqual(len((run_dir / "runs.jsonl").read_text().splitlines()), 1)

    def test_two_resumes_single_owner_runtime(self) -> None:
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
                artifacts(run_dir, pending)
                spawned.append(pending["run_id"])
                return row(pending, digest)

            def work():
                results.append(matrix.run_matrix(plan, run_dir, resume=True))

            with mock.patch.object(matrix.models, "verify_model", side_effect=verified), \
                 mock.patch.object(matrix.memory_guard, "preflight",
                                   return_value={"ok": True, "checks": [], "violations": []}), \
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
            rows = [json.loads(line) for line in (run_dir / "runs.jsonl").read_text().splitlines()]
            self.assertEqual(sum(1 for item in rows if item["run_id"] == "C01_q02"), 1)

    def test_cross_process_lock_and_crash_release(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            run_dir = Path(tmpdir) / "run"
            run_dir.mkdir()
            script = (
                "import sys, time, safeio\n"
                "fd = safeio.open_lock(sys.argv[1], sys.argv[2])\n"
                "print('READY', flush=True)\n"
                "time.sleep(60)\n"
            )
            proc = subprocess.Popen(
                [sys.executable, "-B", "-c", script, str(run_dir / ".m4.lock"), str(PROJECT)],
                cwd=str(PROJECT),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            try:
                self.assertEqual(proc.stdout.readline().strip(), "READY")
                probe = matrix.RunLock(run_dir, PROJECT)
                self.assertFalse(probe.acquire())
                proc.kill()
                proc.wait(timeout=10)
                self.assertTrue(probe.acquire())
                probe.release()
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(timeout=10)


# ==========================================================================
# Additional observations (documented residual risks)
# ==========================================================================


class ResidualObservations(unittest.TestCase):
    def test_advisory_lock_can_be_defeated_by_unlinking_the_lock_file(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            run_dir = Path(tmpdir) / "run"
            run_dir.mkdir()
            first = matrix.RunLock(run_dir, PROJECT)
            self.assertTrue(first.acquire())
            try:
                (run_dir / ".m4.lock").unlink()
                second = matrix.RunLock(run_dir, PROJECT)
                self.assertTrue(second.acquire())
                second.release()
            finally:
                first.release()

    def test_rename_of_open_parent_moves_data_but_does_not_escape_to_symlink(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            tmp = Path(tmpdir)
            root = tmp / "run"
            cell_dir = root / "C01" / "C01_q01"
            cell_dir.mkdir(parents=True)
            outside = tmp / "outside"
            outside.mkdir()
            target = cell_dir / "answer.txt"
            moved = tmp / "moved-cell"
            real_walk = safeio._walk_dirs
            armed = {"value": True}

            def walk_then_move(root_fd, parts, *args, **kwargs):
                fd = real_walk(root_fd, parts, *args, **kwargs)
                if armed["value"]:
                    armed["value"] = False
                    cell_dir.rename(moved)
                    cell_dir.symlink_to(outside, target_is_directory=True)
                return fd

            with mock.patch.object(safeio, "_walk_dirs", side_effect=walk_then_move):
                safeio.write_text(target, "DATA", root=root)
            self.assertEqual(list(outside.iterdir()), [])
            self.assertTrue((moved / "answer.txt").is_file())

    def test_stale_temp_is_not_auto_cleaned(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            root = Path(tmpdir) / "run"
            root.mkdir()
            stale = root / ".answer.txt.deadbeef.tmp"
            stale.write_text("stale", encoding="utf-8")
            safeio.write_text(root / "answer.txt", "NEW", root=root)
            self.assertTrue(stale.exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
