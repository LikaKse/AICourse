"""M4.17 corrected M4.16 regression (frozen original left untouched).

Runs every acceptance test from the M4.16 probe, skips the two tests that
encoded the old (now superseded) implementation details, and replaces the five
characterisation tests with secure expectations.  The original
``probe_m416.py`` remains byte-identical in its own audit directory.

Offline/mocked only; no model or real run directory is used.
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import config
import matrix
import safeio

PROBE = (
    config.PROJECT_ROOT
    / "audit"
    / "m4.16_independent_readiness_20261210T182733Z"
    / "probe_m416.py"
)


def _load():
    spec = importlib.util.spec_from_file_location("probe_m416_frozen", PROBE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


m = _load()
PROJECT = m.PROJECT
SKIP = {
    "SafeioCoverage": {
        "test_atomic_write_over_hardlink_does_not_modify_external_inode",
        "test_final_component_swap_to_symlink_is_blocked",
    }
}


class SecureResidualRisk(unittest.TestCase):
    """The M4.16 characterisation tests, inverted after the M4.17 fixes."""

    def test_f1_hardlink_write_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            tmp = Path(tmpdir)
            root = tmp / "run"
            root.mkdir()
            outside = tmp / "outside.txt"
            outside.write_text("ORIGINAL", encoding="utf-8")
            target = root / "answer.txt"
            os.link(outside, target)
            with self.assertRaises(safeio.UnsafePathError):
                safeio.write_text(target, "HARD-LINK", root=root)
            self.assertEqual(outside.read_text(encoding="utf-8"), "ORIGINAL")

    def test_f1_hardlink_append_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            tmp = Path(tmpdir)
            root = tmp / "run"
            root.mkdir()
            outside = tmp / "outside.jsonl"
            outside.write_text("", encoding="utf-8")
            target = root / "runs.jsonl"
            os.link(outside, target)
            with self.assertRaises(safeio.UnsafePathError):
                safeio.append_text(target, '{"run_id": "x"}\n', root=root)
            self.assertEqual(outside.read_text(encoding="utf-8"), "")

    def test_f1_matrix_journal_hardlink_is_refused_before_spawn(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            tmp = Path(tmpdir)
            run_dir = tmp / "run"
            done, pending = m.make_cell("C01_q01"), m.make_cell("C01_q02")
            plan = {"cells": [done, pending], "model_sha256": {}}
            m.prepare_run(run_dir, plan, completed=[done])
            outside = tmp / "external-journal.jsonl"
            outside.write_bytes((run_dir / "runs.jsonl").read_bytes())
            before = outside.read_bytes()
            (run_dir / "runs.jsonl").unlink()
            os.link(outside, run_dir / "runs.jsonl")
            spawned: list[str] = []
            with m.Patched(lambda *a, **k: spawned.append(a[0]["id"])), \
                 contextlib.redirect_stderr(io.StringIO()) as err:
                code = matrix.run_matrix(plan, run_dir, resume=True)
            self.assertEqual(code, 2)
            self.assertIn("hard-linked", err.getvalue())
            self.assertEqual(spawned, [])
            self.assertEqual(outside.read_bytes(), before)

    def test_f2_directory_swap_writes_only_inside_the_verified_root(self) -> None:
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

            with mock.patch.object(
                safeio, "_walk_dirs", side_effect=walk_then_swap
            ):
                safeio.write_text(target, "RACE", root=root)
            self.assertEqual(list(outside.iterdir()), [])
            self.assertEqual(
                (moved / "answer.txt").read_text(encoding="utf-8"), "RACE"
            )

    def test_f4_same_second_resume_evidence_is_unique(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            run_dir = Path(tmpdir) / "run"
            value = m.make_cell()
            plan = {"cells": [value], "model_sha256": {}}
            m.prepare_run(run_dir, plan, completed=[value])
            (run_dir / "summary.json").write_text("{}", encoding="utf-8")
            with m.Patched(lambda *a, **k: self.fail("spawned")), \
                 mock.patch.object(
                     matrix, "utc_stamp", return_value="20260101T000000Z"
                 ):
                self.assertEqual(matrix.run_matrix(plan, run_dir, resume=True), 0)
                first = sorted(
                    run_dir.glob("summary_resume_20260101T000000Z_*.json")
                )
                self.assertEqual(len(first), 1)
                first[0].write_text("SENTINEL", encoding="utf-8")
                self.assertEqual(matrix.run_matrix(plan, run_dir, resume=True), 0)
                total = sorted(
                    run_dir.glob("summary_resume_20260101T000000Z_*.json")
                )
            self.assertEqual(len(total), 2)
            self.assertEqual(first[0].read_text(encoding="utf-8"), "SENTINEL")

    def test_final_component_symlink_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            tmp = Path(tmpdir)
            root = tmp / "run"
            root.mkdir()
            outside = tmp / "outside.txt"
            outside.write_text("ORIGINAL", encoding="utf-8")
            target = root / "answer.txt"
            target.symlink_to(outside)
            with self.assertRaises(safeio.UnsafePathError):
                safeio.write_text(target, "NEW", root=root)
            self.assertEqual(outside.read_text(encoding="utf-8"), "ORIGINAL")

    def test_atomic_write_over_hardlink_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            tmp = Path(tmpdir)
            root = tmp / "run"
            root.mkdir()
            outside = tmp / "outside.json"
            outside.write_text('{"original": true}', encoding="utf-8")
            target = root / "progress.json"
            os.link(outside, target)
            with self.assertRaises(safeio.UnsafePathError):
                safeio.atomic_write_json(target, {"replaced": True}, root=root)
            self.assertEqual(
                outside.read_text(encoding="utf-8"), '{"original": true}'
            )


def build_suite() -> unittest.TestSuite:
    loader = unittest.TestLoader()
    suite = unittest.TestSuite()
    for name in sorted(dir(m)):
        candidate = getattr(m, name)
        if not isinstance(candidate, type) or name == "ObservationResidualRisk":
            continue
        if not issubclass(candidate, unittest.TestCase):
            continue
        for test in loader.loadTestsFromTestCase(candidate):
            if test._testMethodName in SKIP.get(name, set()):
                continue
            suite.addTest(test)
    suite.addTest(loader.loadTestsFromTestCase(SecureResidualRisk))
    return suite


if __name__ == "__main__":
    result = unittest.TextTestRunner(verbosity=2).run(build_suite())
    raise SystemExit(0 if result.wasSuccessful() else 1)
