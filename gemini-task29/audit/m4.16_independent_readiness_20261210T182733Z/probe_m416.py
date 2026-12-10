"""M4.16 independent security re-audit probes.

Offline/mocked only.  No matrix --run, resume of a real run directory, smoke,
llama-cli, llama-tokenize, inference, GGUF load, E5, evaluator or aggregate is
executed.  All file fixtures live in isolated TemporaryDirectory instances
inside the project root.  All experiment spawn sites are mocked.

The suite has two kinds of tests:

* acceptance tests -- they assert the documented M4.15 security policy;
* ``ObservationResidualRisk`` tests -- characterisation tests that assert the
  *observed* behaviour for hard links and directory-swap races.  They pass while
  the known gap exists and will fail (pointing at the finding) once it is
  closed.
"""

from __future__ import annotations

import contextlib
import copy
import hashlib
import io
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

PROJECT = config.PROJECT_ROOT
M49_PLAN = PROJECT / "results" / "m4.9_plan_20261210T170825Z" / "plan.json"
M49_MANIFEST = PROJECT / "results" / "m4.9_plan_20261210T170825Z" / "manifest.json"

PROTECTED = {
    "results/m4.9_plan_20261210T170825Z/plan.json": "a69ab73faf5eaa87a54bb91f602ca256645903f8f606461395eacf901bcba651",
    "results/m4.9_plan_20261210T170825Z/manifest.json": "a38fe88e8f0aaf5ae7d10abe9c58763d51156a78de420c55bd64e5276566dc42",
    "results/m3_plan.json": "e6fd61b42f9cfdb9f6eda21578755b1dc26882498902fe3edef92e11a9b08ae8",
    "results/m3_matrix_20261210T140607Z/runs.jsonl": "e8b4a27d40ae31705a14a8ce82d5af54602e1c0a8cdf67bd5d65da6e47530bab",
    "results/m3_matrix_20261210T140607Z/progress.json": "ad973b8e4e0f2485a02ac5666806f61c52fd43b5fd3b49600f6612004c3ce584",
    "results/m3_matrix_20261210T140607Z/resume_meta.json": "50038e5ad978b4b37de4637fa38ede1dedb3d48fa4e7f9553c7aa56e80b8d926",
}

CRITICAL_RUN_FILES = (
    "runs.jsonl",
    "progress.json",
    "run_meta.json",
    "preflight.json",
    "stopped.json",
    "summary.json",
    "plan.json",
)

SMOKE_ARTIFACTS = (
    "system.txt",
    "prompt_user.txt",
    "command.txt",
    "stdout.txt",
    "stderr.txt",
    "answer.txt",
    "metrics.json",
)


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------


def sha_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def sha_file(path: Path) -> str:
    return sha_bytes(Path(path).read_bytes())


def dump(value) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def verified(spec):
    return SimpleNamespace(
        spec=spec,
        status=matrix.models.STATUS_VERIFIED,
        local_sha256=spec.expected_sha256,
        blocked_reason=None,
    )


def make_cell(run_id: str = "C01_q01", config_id: str = "C01") -> dict:
    return {
        "run_id": run_id,
        "config_id": config_id,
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


def make_row(cell: dict, plan_digest: str) -> dict:
    return {
        "run_id": cell["run_id"],
        "config_id": cell["config_id"],
        "model_key": cell["model_key"],
        "context_size": cell["context_size"],
        "prompt_id": cell["prompt_id"],
        "question_id": cell["question_id"],
        "top_k": cell["top_k"],
        "plan_sha256": plan_digest,
        "prompt_sha256": cell["prompt_sha256"],
        "status": "completed_valid",
        "exit_code": 0,
        "guard": {"stop_requested": False, "termination": None},
    }


def write_artifacts(run_dir: Path, cell: dict, answer: str = "ok") -> None:
    base = run_dir / cell["config_id"] / cell["run_id"]
    base.mkdir(parents=True, exist_ok=True)
    (base / "answer.txt").write_text(answer + "\n", encoding="utf-8")
    (base / "stdout.txt").write_text(answer + "\n", encoding="utf-8")
    (base / "stderr.txt").write_text("", encoding="utf-8")
    (base / "metrics.json").write_text(
        json.dumps(
            {
                "answer": answer,
                "answer_chars": len(answer),
                "status": "completed_valid",
            }
        ),
        encoding="utf-8",
    )


def prepare_run(
    run_dir: Path, plan: dict, completed: list[dict] | None = None
) -> str:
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
                "plan_file_sha256": sha_file(run_dir / "plan.json"),
                "source_plan_sha256": None,
                "plan_version": plan.get("plan_version"),
            }
        ),
        encoding="utf-8",
    )
    rows = []
    for cell in completed:
        cell_plan_digest = digest
        row = make_row(cell, cell_plan_digest)
        rows.append(row)
        write_artifacts(run_dir, cell)
    (run_dir / "runs.jsonl").write_text(
        "".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8"
    )
    return digest


def patched_environment(run_one):
    return (
        mock.patch.object(matrix.models, "verify_model", side_effect=verified),
        mock.patch.object(
            matrix.memory_guard,
            "preflight",
            return_value={"ok": True, "checks": [], "violations": []},
        ),
        mock.patch.object(matrix.smoke, "run_one", side_effect=run_one),
    )


class Patched:
    def __init__(self, run_one):
        self.patches = patched_environment(run_one)

    def __enter__(self):
        return [p.start() for p in self.patches]

    def __exit__(self, *exc):
        for patch in reversed(self.patches):
            patch.stop()
        return False


# --------------------------------------------------------------------------
# 1. TOCTOU and manifest binding
# --------------------------------------------------------------------------


class PlanSnapshot(unittest.TestCase):
    def _fixture(self, tmp: Path) -> tuple[Path, dict, bytes]:
        original = json.loads(M49_PLAN.read_text(encoding="utf-8"))
        target = tmp / "plan.json"
        raw = dump(original)
        target.write_bytes(raw)
        (tmp / "manifest.json").write_text(
            json.dumps({"plan_path": str(target), "plan_sha256": sha_bytes(raw)}),
            encoding="utf-8",
        )
        return target, original, raw

    @staticmethod
    def _altered(original: dict) -> bytes:
        value = copy.deepcopy(original)
        overflow = next(
            cell for cell in value["cells"] if cell["status"] == "context_overflow"
        )
        overflow["status"] = "planned"
        overflow["prompt_tokens"] = 10
        overflow["prompt_tokens_measured"] = 10
        overflow["total_required"] = 202
        overflow["reason"] = None
        value["counts"]["planned"] += 1
        value["counts"]["context_overflow"] -= 1
        return dump(value)

    def test_hash_and_parse_consume_the_same_snapshot(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            tmp = Path(tmpdir)
            target, original, raw = self._fixture(tmp)
            altered = self._altered(original)
            seen: list[bytes] = []
            real_loads = json.loads

            def spy(payload, *args, **kwargs):
                # ``load_verified_plan`` decodes the hashed byte snapshot to
                # text and parses exactly that text; re-encode to compare.
                if payload == raw.decode("utf-8"):
                    seen.append(payload.encode("utf-8"))
                    # The file is swapped after the snapshot was taken but
                    # before/while the snapshot is parsed.
                    target.write_bytes(altered)
                return real_loads(payload, *args, **kwargs)

            with mock.patch.object(matrix.json, "loads", side_effect=spy):
                plan, digest = matrix.load_verified_plan(target)

            self.assertEqual(seen, [raw], "parser did not receive the hashed bytes")
            self.assertEqual(digest, sha_bytes(raw))
            self.assertEqual(plan["counts"], original["counts"])
            self.assertEqual(sha_file(target), sha_bytes(altered))

    def test_swap_before_read_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            tmp = Path(tmpdir)
            target, original, _raw = self._fixture(tmp)
            target.write_bytes(self._altered(original))
            before = sha_file(target)
            with self.assertRaises(matrix.PlanValidationError):
                matrix.load_verified_plan(target)
            self.assertEqual(sha_file(target), before)

    def test_swap_during_read_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            tmp = Path(tmpdir)
            target, original, _raw = self._fixture(tmp)
            altered = self._altered(original)
            real_read = safeio.read_bytes
            calls = {"plan": 0}

            def mixed(path, root):
                if Path(path) == target.resolve():
                    calls["plan"] += 1
                    return altered
                return real_read(path, root)

            with mock.patch.object(safeio, "read_bytes", side_effect=mixed):
                with self.assertRaises(matrix.PlanValidationError) as ctx:
                    matrix.load_verified_plan(target)
            self.assertIn("SHA-256 mismatch", str(ctx.exception))
            self.assertEqual(calls["plan"], 1)

    def test_truncated_snapshot_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            tmp = Path(tmpdir)
            target, _original, raw = self._fixture(tmp)
            real_read = safeio.read_bytes

            def truncated(path, root):
                if Path(path) == target.resolve():
                    return raw[: len(raw) // 2]
                return real_read(path, root)

            with mock.patch.object(safeio, "read_bytes", side_effect=truncated):
                with self.assertRaises(matrix.PlanValidationError):
                    matrix.load_verified_plan(target)

    def test_swap_immediately_after_read_preserves_loaded_plan(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            tmp = Path(tmpdir)
            target, original, _raw = self._fixture(tmp)
            altered = self._altered(original)
            real_read = safeio.read_bytes

            def read_then_swap(path, root):
                value = real_read(path, root)
                if Path(path) == target.resolve():
                    target.write_bytes(altered)
                return value

            with mock.patch.object(safeio, "read_bytes", side_effect=read_then_swap):
                plan, digest = matrix.load_verified_plan(target)
            self.assertEqual(digest, sha_bytes(dump(original)))
            self.assertEqual(plan["counts"], original["counts"])

    def test_manifest_target_mismatch_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            tmp = Path(tmpdir)
            target, _original, raw = self._fixture(tmp)
            (tmp / "manifest.json").write_text(
                json.dumps(
                    {
                        "plan_path": str(tmp / "another-plan.json"),
                        "plan_sha256": sha_bytes(raw),
                    }
                ),
                encoding="utf-8",
            )
            with self.assertRaises(matrix.PlanValidationError) as ctx:
                matrix.load_verified_plan(target)
            self.assertIn("plan_path does not match", str(ctx.exception))

    def test_missing_manifest_is_rejected_even_with_explicit_sha(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            tmp = Path(tmpdir)
            target, _original, raw = self._fixture(tmp)
            (tmp / "manifest.json").unlink()
            with self.assertRaises(matrix.PlanValidationError) as ctx:
                matrix.load_verified_plan(target, sha_bytes(raw))
            self.assertIn("manifest.json is required", str(ctx.exception))

    def test_explicit_sha_conflict_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            target, _original, _raw = self._fixture(Path(tmpdir))
            with self.assertRaises(matrix.PlanValidationError) as ctx:
                matrix.load_verified_plan(target, "0" * 64)
            self.assertIn("conflicts", str(ctx.exception))

    def test_wrong_manifest_sha_is_rejected_without_side_effects(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            tmp = Path(tmpdir)
            target, _original, _raw = self._fixture(tmp)
            before = sha_file(target)
            entries = sorted(p.name for p in tmp.iterdir())
            (tmp / "manifest.json").write_text(
                json.dumps({"plan_path": str(target), "plan_sha256": "1" * 64}),
                encoding="utf-8",
            )
            with self.assertRaises(matrix.PlanValidationError):
                matrix.load_verified_plan(target)
            self.assertEqual(sha_file(target), before)
            self.assertEqual(sorted(p.name for p in tmp.iterdir()), entries)

    def test_symlinked_manifest_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            tmp = Path(tmpdir)
            target, _original, _raw = self._fixture(tmp)
            outside = tmp / "outside-manifest.json"
            outside.write_text("{}", encoding="utf-8")
            (tmp / "manifest.json").unlink()
            (tmp / "manifest.json").symlink_to(outside)
            with self.assertRaises(matrix.PlanValidationError) as ctx:
                matrix.load_verified_plan(target)
            self.assertIn("manifest", str(ctx.exception))
            self.assertEqual(outside.read_text(encoding="utf-8"), "{}")

    def test_plan_symlink_escaping_project_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            tmp = Path(tmpdir)
            target, _original, raw = self._fixture(tmp)
            (tmp / "manifest.json").unlink()
            outside = Path(tempfile.mkdtemp()) / "outside-plan.json"
            outside.write_bytes(raw)
            link = tmp / "plan-link.json"
            link.symlink_to(outside)
            (tmp / "manifest.json").write_text(
                json.dumps({"plan_path": str(link), "plan_sha256": sha_bytes(raw)}),
                encoding="utf-8",
            )
            try:
                with self.assertRaises(matrix.PlanValidationError):
                    matrix.load_verified_plan(link)
            finally:
                shutil.rmtree(outside.parent)

    def test_historical_plan_is_rejected(self) -> None:
        with self.assertRaises(matrix.PlanValidationError) as ctx:
            matrix.load_verified_plan(PROJECT / "results" / "m3_plan.json")
        self.assertIn("historical", str(ctx.exception))

    def test_refusal_never_reaches_run_matrix_or_spawn(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            tmp = Path(tmpdir)
            target, original, _raw = self._fixture(tmp)
            target.write_bytes(self._altered(original))
            with mock.patch.object(matrix, "run_matrix") as run_matrix, \
                 mock.patch.object(matrix.smoke, "run_one") as run_one, \
                 contextlib.redirect_stderr(io.StringIO()):
                code = matrix.main(
                    ["--run", "--approved", "--plan-path", str(target)]
                )
            self.assertEqual(code, 2)
            run_matrix.assert_not_called()
            run_one.assert_not_called()


class PlanValidation(unittest.TestCase):
    def _original(self) -> dict:
        return json.loads(M49_PLAN.read_text(encoding="utf-8"))

    def _load(self, tmp: Path, plan: dict):
        target = tmp / "plan.json"
        raw = dump(plan)
        target.write_bytes(raw)
        (tmp / "manifest.json").write_text(
            json.dumps({"plan_path": str(target), "plan_sha256": sha_bytes(raw)}),
            encoding="utf-8",
        )
        return matrix.load_verified_plan(target)

    def _expect(self, mutate) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            plan = self._original()
            mutate(plan)
            with self.assertRaises(matrix.PlanValidationError):
                self._load(Path(tmpdir), plan)

    def test_schema_version(self) -> None:
        self._expect(lambda p: p.__setitem__("schema_version", "other"))

    def test_plan_version(self) -> None:
        self._expect(lambda p: p.__setitem__("plan_version", "other"))

    def test_counts(self) -> None:
        self._expect(lambda p: p["counts"].__setitem__("planned", 0))

    def test_duplicate_run_id(self) -> None:
        def mutate(plan):
            plan["cells"][1]["run_id"] = plan["cells"][0]["run_id"]

        self._expect(mutate)

    def test_missing_cell(self) -> None:
        self._expect(lambda p: p["cells"].pop())

    def test_extra_cell(self) -> None:
        def mutate(plan):
            extra = copy.deepcopy(plan["cells"][0])
            extra["run_id"] = "C99_q99"
            plan["cells"].append(extra)

        self._expect(mutate)

    def test_status_overflow_mismatch(self) -> None:
        def mutate(plan):
            cell = plan["cells"][0]
            cell["status"] = "context_overflow"
            cell["reason"] = "x"
            plan["counts"]["planned"] -= 1
            plan["counts"]["context_overflow"] += 1

        self._expect(mutate)

    def test_top_k_mismatch(self) -> None:
        self._expect(lambda p: p["cells"][0].__setitem__("top_k", 99))

    def test_prompt_tokens_measured_mismatch(self) -> None:
        self._expect(
            lambda p: p["cells"][0].__setitem__("prompt_tokens_measured", 11)
        )

    def test_model_sha_mismatch(self) -> None:
        def mutate(plan):
            key = next(iter(plan["model_sha256"]))
            plan["model_sha256"][key] = "0" * 64

        self._expect(mutate)

    def test_tokenizer_build_mismatch(self) -> None:
        self._expect(lambda p: p["tokenizer"].__setitem__("build", "other"))

    def test_prompt_budget_mismatch(self) -> None:
        self._expect(lambda p: p["cells"][0].__setitem__("prompt_budget", 999))

    def test_plan_counts_are_frozen(self) -> None:
        plan, digest = matrix.load_verified_plan(M49_PLAN)
        self.assertEqual(plan["counts"], {"cells": 120, "planned": 94, "context_overflow": 26})
        self.assertEqual(digest, PROTECTED["results/m4.9_plan_20261210T170825Z/plan.json"])


# --------------------------------------------------------------------------
# 2. RunLock and concurrency
# --------------------------------------------------------------------------


class LockSemantics(unittest.TestCase):
    def tearDown(self) -> None:
        mock.patch.stopall()

    def test_second_resume_refused_before_journal_read(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            tmp = Path(tmpdir)
            run_dir = tmp / "run"
            c1 = make_cell()
            plan = {"cells": [c1], "model_sha256": {}}
            prepare_run(run_dir, plan)
            (run_dir / "runs.jsonl").write_text("not-json\n", encoding="utf-8")
            before = (run_dir / "runs.jsonl").read_bytes()
            holder = matrix.RunLock(run_dir, PROJECT)
            self.assertTrue(holder.acquire())
            spawns = []
            try:
                with Patched(lambda *a, **k: spawns.append(a[0]["id"])), \
                     contextlib.redirect_stderr(io.StringIO()) as err:
                    code = matrix.run_matrix(plan, run_dir, resume=True)
            finally:
                holder.release()
            self.assertEqual(code, 2)
            self.assertIn("locked", err.getvalue())
            self.assertNotIn("invalid JSON", err.getvalue())
            self.assertEqual((run_dir / "runs.jsonl").read_bytes(), before)
            self.assertEqual(spawns, [])

    def test_two_resumes_single_owner_and_single_journal_row(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            tmp = Path(tmpdir)
            run_dir = tmp / "run"
            c1, c2 = make_cell("C01_q01"), make_cell("C01_q02")
            plan = {"cells": [c1, c2], "model_sha256": {}}
            digest = prepare_run(run_dir, plan, completed=[c1])
            entered = threading.Event()
            release = threading.Event()
            spawned: list[str] = []
            results: list[tuple] = []

            def fake(*args, **kwargs):
                entered.set()
                release.wait(timeout=5)
                cell = next(x for x in plan["cells"] if x["run_id"] == args[0]["id"])
                row = make_row(cell, digest)
                write_artifacts(run_dir, cell)
                spawned.append(cell["run_id"])
                return row

            def work(tag):
                try:
                    results.append((tag, matrix.run_matrix(plan, run_dir, resume=True)))
                except BaseException as exc:  # pragma: no cover - diagnostic
                    results.append((tag, type(exc).__name__))

            # One shared patch context: nested per-thread patches restore in
            # arbitrary order and can leak a mock into later tests.
            with Patched(fake):
                first = threading.Thread(target=work, args=("first",))
                first.start()
                self.assertTrue(entered.wait(timeout=5))
                second = threading.Thread(target=work, args=("second",))
                second.start()
                second.join(timeout=5)
                release.set()
                first.join(timeout=10)
            self.assertIn(("second", 2), results)
            self.assertIn(("first", 0), results)
            self.assertEqual(spawned, ["C01_q02"])
            rows = [
                json.loads(line)
                for line in (run_dir / "runs.jsonl").read_text(encoding="utf-8").splitlines()
            ]
            self.assertEqual(sum(1 for row in rows if row["run_id"] == "C01_q02"), 1)

    def test_two_fresh_runs_single_owner(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            tmp = Path(tmpdir)
            run_dir = tmp / "run"
            c1 = make_cell()
            plan = {"cells": [c1], "model_sha256": {}}
            digest = matrix.plan_sha256(plan)
            results: list[int] = []
            spawned: list[str] = []
            barrier = threading.Barrier(2, timeout=10)

            def fake(*args, **kwargs):
                spawned.append(args[0]["id"])
                row = make_row(c1, digest)
                write_artifacts(run_dir, c1)
                return row

            def work():
                try:
                    barrier.wait()
                    results.append(matrix.run_matrix(plan, run_dir))
                except BaseException as exc:  # pragma: no cover
                    results.append(type(exc).__name__)

            with Patched(fake):
                threads = [threading.Thread(target=work) for _ in range(2)]
                for thread in threads:
                    thread.start()
                for thread in threads:
                    thread.join(timeout=15)
            self.assertIn(0, results)
            self.assertIn(2, results)
            self.assertEqual(spawned, ["C01_q01"])
            self.assertEqual(
                len((run_dir / "runs.jsonl").read_text(encoding="utf-8").splitlines()), 1
            )

    def test_resume_blocks_fresh_run_in_same_directory(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            tmp = Path(tmpdir)
            run_dir = tmp / "run"
            c1 = make_cell()
            plan = {"cells": [c1], "model_sha256": {}}
            digest = prepare_run(run_dir, plan)
            before = (run_dir / "runs.jsonl").read_bytes()
            entered = threading.Event()
            release = threading.Event()
            spawned: list[str] = []

            def fake(*args, **kwargs):
                entered.set()
                release.wait(timeout=5)
                row = make_row(c1, digest)
                write_artifacts(run_dir, c1)
                spawned.append(args[0]["id"])
                return row

            def resume_work():
                matrix.run_matrix(plan, run_dir, resume=True)

            with Patched(fake):
                thread = threading.Thread(target=resume_work)
                thread.start()
                self.assertTrue(entered.wait(timeout=5))
                with contextlib.redirect_stderr(io.StringIO()):
                    code = matrix.run_matrix(plan, run_dir)
                # The resume owner is still blocked inside the mocked spawn, so
                # the refused fresh attempt must not have touched the journal.
                self.assertEqual((run_dir / "runs.jsonl").read_bytes(), before)
                release.set()
                thread.join(timeout=10)
            self.assertEqual(code, 2)
            self.assertEqual(spawned, ["C01_q01"])

    def test_lock_released_after_normal_completion(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            run_dir = Path(tmpdir) / "run"
            c1 = make_cell()
            plan = {"cells": [c1], "model_sha256": {}}
            digest = matrix.plan_sha256(plan)

            def fake(*args, **kwargs):
                write_artifacts(run_dir, c1)
                return make_row(c1, digest)

            with Patched(fake):
                self.assertEqual(matrix.run_matrix(plan, run_dir), 0)
            probe = matrix.RunLock(run_dir, PROJECT)
            self.assertTrue(probe.acquire())
            probe.release()

    def test_lock_released_on_exception(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            run_dir = Path(tmpdir) / "run"
            c1 = make_cell()
            plan = {"cells": [c1], "model_sha256": {}}

            def explode(*args, **kwargs):
                raise RuntimeError("boom")

            with Patched(explode):
                with self.assertRaises(RuntimeError):
                    matrix.run_matrix(plan, run_dir)
            probe = matrix.RunLock(run_dir, PROJECT)
            self.assertTrue(probe.acquire())
            probe.release()

    def test_lock_released_on_guard_failure(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            run_dir = Path(tmpdir) / "run"
            c1 = make_cell()
            plan = {"cells": [c1], "model_sha256": {}}
            bad = {"ok": False, "checks": [], "violations": ["swap_free"]}
            with mock.patch.object(matrix.models, "verify_model", side_effect=verified), \
                 mock.patch.object(matrix.memory_guard, "preflight", return_value=bad), \
                 mock.patch.object(matrix.smoke, "run_one") as run_one, \
                 contextlib.redirect_stdout(io.StringIO()), \
                 contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(matrix.run_matrix(plan, run_dir), 4)
            run_one.assert_not_called()
            probe = matrix.RunLock(run_dir, PROJECT)
            self.assertTrue(probe.acquire())
            probe.release()

    def test_lock_released_on_keyboard_interrupt(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            run_dir = Path(tmpdir) / "run"
            c1 = make_cell()
            plan = {"cells": [c1], "model_sha256": {}}

            def interrupt(*args, **kwargs):
                raise KeyboardInterrupt

            with Patched(interrupt):
                with self.assertRaises(KeyboardInterrupt):
                    matrix.run_matrix(plan, run_dir)
            probe = matrix.RunLock(run_dir, PROJECT)
            self.assertTrue(probe.acquire())
            probe.release()
            stopped = json.loads((run_dir / "stopped.json").read_text(encoding="utf-8"))
            self.assertEqual(stopped["stage"], "sigint")

    def test_simulated_process_death_releases_lock(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            run_dir = Path(tmpdir) / "run"
            run_dir.mkdir()
            first = matrix.RunLock(run_dir, PROJECT)
            self.assertTrue(first.acquire())
            # Process death closes every fd: the kernel drops the flock.
            os.close(first.fd)
            first.fd = None
            second = matrix.RunLock(run_dir, PROJECT)
            self.assertTrue(second.acquire())
            second.release()
            self.assertTrue((run_dir / ".m4.lock").exists())

    def test_lock_file_is_regular_and_not_unlinked(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            run_dir = Path(tmpdir) / "run"
            run_dir.mkdir()
            lock = matrix.RunLock(run_dir, PROJECT)
            self.assertTrue(lock.acquire())
            lock.release()
            self.assertTrue((run_dir / ".m4.lock").is_file())
            self.assertFalse((run_dir / ".m4.lock").is_symlink())

    def test_symlinked_lock_file_refuses_resume_without_spawn(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            tmp = Path(tmpdir)
            run_dir = tmp / "run"
            c1 = make_cell()
            plan = {"cells": [c1], "model_sha256": {}}
            prepare_run(run_dir, plan)
            outside = tmp / "outside-lock"
            outside.write_text("sentinel", encoding="utf-8")
            (run_dir / ".m4.lock").symlink_to(outside)
            with Patched(lambda *a, **k: self.fail("spawned")), \
                 contextlib.redirect_stderr(io.StringIO()) as err:
                code = matrix.run_matrix(plan, run_dir, resume=True)
            self.assertEqual(code, 2)
            self.assertIn("locked", err.getvalue())
            self.assertEqual(outside.read_text(encoding="utf-8"), "sentinel")

    def test_timestamp_collision_refused_without_changes(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            run_dir = Path(tmpdir) / "run"
            run_dir.mkdir()
            (run_dir / "sentinel.txt").write_text("keep", encoding="utf-8")
            c1 = make_cell()
            plan = {"cells": [c1], "model_sha256": {}}
            with Patched(lambda *a, **k: self.fail("spawned")), \
                 contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(matrix.run_matrix(plan, run_dir), 2)
            self.assertEqual((run_dir / "sentinel.txt").read_text(encoding="utf-8"), "keep")
            self.assertEqual(sorted(p.name for p in run_dir.iterdir()), ["sentinel.txt"])

    def test_concurrent_atomic_writes_use_unique_temp_files(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            run_dir = Path(tmpdir) / "run"
            run_dir.mkdir()
            target = run_dir / "progress.json"
            errors: list[BaseException] = []

            def write(index: int):
                try:
                    safeio.atomic_write_json(target, {"index": index}, root=run_dir)
                except BaseException as exc:  # pragma: no cover
                    errors.append(exc)

            threads = [threading.Thread(target=write, args=(i,)) for i in range(24)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=10)
            self.assertEqual(errors, [])
            self.assertIsInstance(json.loads(target.read_text(encoding="utf-8")), dict)
            leftovers = [p.name for p in run_dir.iterdir() if p.name.endswith(".tmp")]
            self.assertEqual(leftovers, [])


# --------------------------------------------------------------------------
# 3. safeio coverage for every critical file and artifact
# --------------------------------------------------------------------------


class SafeioCoverage(unittest.TestCase):
    def _root(self, tmp: Path) -> Path:
        root = tmp / "run"
        root.mkdir()
        return root

    def test_symlink_to_outside_file_rejected_for_all_critical_names(self) -> None:
        writers = {
            "write": lambda target, root: safeio.write_text(target, "new", root=root),
            "append": lambda target, root: safeio.append_text(target, "new", root=root),
            "atomic": lambda target, root: safeio.atomic_write_json(target, {"x": 1}, root=root),
        }
        for name in CRITICAL_RUN_FILES:
            for writer_name, writer in writers.items():
                with self.subTest(name=name, writer=writer_name), \
                     tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
                    tmp = Path(tmpdir)
                    root = self._root(tmp)
                    outside = tmp / f"outside-{name}"
                    outside.write_text("sentinel", encoding="utf-8")
                    target = root / name
                    target.symlink_to(outside)
                    with self.assertRaises(safeio.UnsafePathError):
                        writer(target, root)
                    self.assertEqual(outside.read_text(encoding="utf-8"), "sentinel")

    def test_symlink_to_outside_directory_rejected(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            tmp = Path(tmpdir)
            root = self._root(tmp)
            outside = tmp / "outside-dir"
            outside.mkdir()
            (root / "C01").symlink_to(outside, target_is_directory=True)
            with self.assertRaises(safeio.UnsafePathError):
                safeio.write_text(root / "C01" / "answer.txt", "new", root=root)
            self.assertEqual(list(outside.iterdir()), [])

    def test_nested_symlink_component_rejected(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            tmp = Path(tmpdir)
            root = self._root(tmp)
            outside = tmp / "outside"
            outside.mkdir()
            (root / "a").symlink_to(outside, target_is_directory=True)
            with self.assertRaises(safeio.UnsafePathError):
                safeio.write_text(root / "a" / "b" / "answer.txt", "x", root=root)
            self.assertEqual(list(outside.iterdir()), [])

    def test_traversal_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            tmp = Path(tmpdir)
            root = self._root(tmp)
            outside = tmp / "outside.txt"
            outside.write_text("sentinel", encoding="utf-8")
            for candidate in (
                root / ".." / "outside.txt",
                root / "sub" / ".." / ".." / "outside.txt",
            ):
                with self.subTest(candidate=candidate), \
                     self.assertRaises(safeio.UnsafePathError):
                    safeio.write_text(candidate, "x", root=root)
            self.assertEqual(outside.read_text(encoding="utf-8"), "sentinel")

    def test_non_regular_targets_are_rejected(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            tmp = Path(tmpdir)
            root = self._root(tmp)
            directory = root / "summary.json"
            directory.mkdir()
            with self.assertRaises(safeio.UnsafePathError):
                safeio.write_text(directory, "x", root=root)
            fifo = root / "stopped.json"
            os.mkfifo(fifo)
            with self.assertRaises(safeio.UnsafePathError):
                safeio.atomic_write_json(fifo, {"x": 1}, root=root)

    def test_final_component_swap_to_symlink_is_blocked(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            tmp = Path(tmpdir)
            root = self._root(tmp)
            outside = tmp / "outside.txt"
            outside.write_text("sentinel", encoding="utf-8")
            target = root / "answer.txt"
            real_open = os.open
            state = {"armed": True}

            def swap_then_open(path, flags, *args, **kwargs):
                if str(path) == str(target) and state["armed"] and flags & os.O_NOFOLLOW:
                    state["armed"] = False
                    target.unlink(missing_ok=True)
                    target.symlink_to(outside)
                return real_open(path, flags, *args, **kwargs)

            with mock.patch.object(safeio.os, "open", side_effect=swap_then_open):
                with self.assertRaises((safeio.UnsafePathError, OSError)):
                    safeio.write_text(target, "new", root=root)
            self.assertEqual(outside.read_text(encoding="utf-8"), "sentinel")

    def test_atomic_replace_and_append_round_trip(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            tmp = Path(tmpdir)
            root = self._root(tmp)
            target = root / "progress.json"
            safeio.atomic_write_json(target, {"a": 1}, root=root)
            safeio.atomic_write_json(target, {"a": 2}, root=root)
            self.assertEqual(json.loads(target.read_text(encoding="utf-8")), {"a": 2})
            journal = root / "runs.jsonl"
            safeio.append_text(journal, '{"run_id": "one"}\n', root=root)
            safeio.append_text(journal, '{"run_id": "two"}\n', root=root)
            self.assertEqual(
                journal.read_text(encoding="utf-8"),
                '{"run_id": "one"}\n{"run_id": "two"}\n',
            )

    def test_outside_root_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            tmp = Path(tmpdir)
            root = self._root(tmp)
            other = tmp / "other"
            other.mkdir()
            with self.assertRaises(safeio.UnsafePathError):
                safeio.write_text(other / "answer.txt", "x", root=root)

    def test_atomic_write_over_hardlink_does_not_modify_external_inode(self) -> None:
        # os.replace() swaps the directory entry, so the external inode keeps
        # its bytes.  Only append_text/write_text are exposed to hard links.
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            tmp = Path(tmpdir)
            root = self._root(tmp)
            outside = tmp / "outside.json"
            outside.write_text('{"original": true}', encoding="utf-8")
            target = root / "progress.json"
            os.link(outside, target)
            safeio.atomic_write_json(target, {"replaced": True}, root=root)
            self.assertEqual(
                outside.read_text(encoding="utf-8"), '{"original": true}'
            )
            self.assertEqual(
                json.loads(target.read_text(encoding="utf-8")), {"replaced": True}
            )

    def test_refusal_preserves_every_external_sentinel(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            tmp = Path(tmpdir)
            root = self._root(tmp)
            sentinels = {}
            for name in CRITICAL_RUN_FILES + SMOKE_ARTIFACTS:
                sentinel = tmp / f"sentinel-{name}"
                sentinel.write_text(f"SENTINEL-{name}", encoding="utf-8")
                sentinels[name] = sentinel
                (root / name).symlink_to(sentinel)
            for name, sentinel in sentinels.items():
                with self.subTest(name=name), \
                     self.assertRaises(safeio.UnsafePathError):
                    safeio.write_text(root / name, "OVERRIDE", root=root)
                self.assertEqual(
                    sentinel.read_text(encoding="utf-8"), f"SENTINEL-{name}"
                )
            for name, sentinel in sentinels.items():
                with self.subTest(name=f"atomic-{name}"), \
                     self.assertRaises(safeio.UnsafePathError):
                    safeio.atomic_write_json(root / name, {"x": 1}, root=root)
                self.assertEqual(
                    sentinel.read_text(encoding="utf-8"), f"SENTINEL-{name}"
                )


class ObservationResidualRisk(unittest.TestCase):
    """Characterisation of confirmed gaps; see findings F1, F2 and F4.

    These tests PASS while the gap exists.  A failure here means the gap was
    closed and the finding can be re-graded.
    """

    def test_f1_hardlink_write_escapes_the_run_root(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            tmp = Path(tmpdir)
            root = tmp / "run"
            root.mkdir()
            outside = tmp / "outside.txt"
            outside.write_text("ORIGINAL", encoding="utf-8")
            target = root / "answer.txt"
            os.link(outside, target)
            self.assertEqual(target.stat().st_nlink, 2)
            safeio.write_text(target, "HARD-LINK", root=root)
            self.assertEqual(outside.read_text(encoding="utf-8"), "HARD-LINK")

    def test_f1_hardlink_append_escapes_the_run_root(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            tmp = Path(tmpdir)
            root = tmp / "run"
            root.mkdir()
            outside = tmp / "outside.jsonl"
            outside.write_text("", encoding="utf-8")
            target = root / "runs.jsonl"
            os.link(outside, target)
            safeio.append_text(target, '{"run_id": "x"}\n', root=root)
            self.assertIn('"run_id"', outside.read_text(encoding="utf-8"))

    def test_f1_matrix_journal_append_escapes_run_root(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            tmp = Path(tmpdir)
            run_dir = tmp / "run"
            c1, c2 = make_cell("C01_q01"), make_cell("C01_q02")
            plan = {"cells": [c1, c2], "model_sha256": {}}
            digest = prepare_run(run_dir, plan, completed=[c1])
            outside = tmp / "external-journal.jsonl"
            outside.write_bytes((run_dir / "runs.jsonl").read_bytes())
            (run_dir / "runs.jsonl").unlink()
            os.link(outside, run_dir / "runs.jsonl")
            before = outside.read_bytes()

            def fake(*args, **kwargs):
                write_artifacts(run_dir, c2)
                return make_row(c2, digest)

            with Patched(fake):
                code = matrix.run_matrix(plan, run_dir, resume=True)
            self.assertEqual(code, 0)
            after = outside.read_bytes()
            self.assertEqual(after[: len(before)], before)
            self.assertGreater(len(after), len(before))
            self.assertIn(b"C01_q02", after)

    def test_f2_directory_swap_before_open_writes_outside(self) -> None:
        for writer in ("write", "append", "atomic"):
            with self.subTest(writer=writer), \
                 tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
                tmp = Path(tmpdir)
                root = tmp / "run"
                cell = root / "C01" / "C01_q01"
                cell.mkdir(parents=True)
                outside = tmp / "outside-dir"
                outside.mkdir()
                target = cell / "answer.txt"
                real_ensure = safeio.ensure_dir
                armed = {"value": True}

                def ensure_then_swap(path, root_arg, *args, **kwargs):
                    result = real_ensure(path, root_arg, *args, **kwargs)
                    if armed["value"] and Path(path) == cell:
                        armed["value"] = False
                        shutil.rmtree(cell)
                        cell.symlink_to(outside, target_is_directory=True)
                    return result

                with mock.patch.object(safeio, "ensure_dir", side_effect=ensure_then_swap):
                    if writer == "write":
                        safeio.write_text(target, "RACE", root=root)
                    elif writer == "append":
                        safeio.append_text(target, "RACE", root=root)
                    else:
                        safeio.atomic_write_json(target, {"race": True}, root=root)

                leaked = outside / "answer.txt"
                self.assertTrue(leaked.exists(), "gap did not reproduce")
                if writer != "atomic":
                    self.assertEqual(leaked.read_text(encoding="utf-8"), "RACE")
                else:
                    self.assertEqual(json.loads(leaked.read_text(encoding="utf-8")), {"race": True})

    def test_f4_same_second_resume_summary_is_overwritten(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            run_dir = Path(tmpdir) / "run"
            c1 = make_cell()
            plan = {"cells": [c1], "model_sha256": {}}
            prepare_run(run_dir, plan, completed=[c1])
            (run_dir / "summary.json").write_text("{}", encoding="utf-8")
            with Patched(lambda *a, **k: self.fail("spawned")), \
                 mock.patch.object(
                     matrix, "utc_stamp", return_value="20260101T000000Z"
                 ):
                self.assertEqual(matrix.run_matrix(plan, run_dir, resume=True), 0)
                target = run_dir / "summary_resume_20260101T000000Z.json"
                self.assertTrue(target.is_file())
                target.write_text("SENTINEL", encoding="utf-8")
                self.assertEqual(matrix.run_matrix(plan, run_dir, resume=True), 0)
            self.assertNotEqual(target.read_text(encoding="utf-8"), "SENTINEL")
            self.assertIsInstance(
                json.loads(target.read_text(encoding="utf-8")), dict
            )


# --------------------------------------------------------------------------
# 4. smoke.py integration with safeio
# --------------------------------------------------------------------------


class SmokeSafeio(unittest.TestCase):
    def test_every_artifact_symlink_is_rejected(self) -> None:
        for name in SMOKE_ARTIFACTS:
            with self.subTest(name=name), \
                 tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
                tmp = Path(tmpdir)
                run_dir = tmp / "run"
                run_dir.mkdir()
                outside = tmp / f"outside-{name}"
                outside.write_text("sentinel", encoding="utf-8")
                (run_dir / name).symlink_to(outside)
                with self.assertRaises(safeio.UnsafePathError):
                    smoke.RunArtifacts(run_dir, root=run_dir).write_text(name, "new")
                self.assertEqual(outside.read_text(encoding="utf-8"), "sentinel")

    def test_artifact_parent_symlink_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            tmp = Path(tmpdir)
            run_dir = tmp / "run"
            run_dir.mkdir()
            outside = tmp / "outside"
            outside.mkdir()
            (run_dir / "C01").symlink_to(outside, target_is_directory=True)
            with self.assertRaises(safeio.UnsafePathError):
                smoke.RunArtifacts(run_dir / "C01" / "C01_q01", root=run_dir)
            self.assertEqual(list(outside.iterdir()), [])

    def test_artifact_escape_outside_root_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            tmp = Path(tmpdir)
            run_dir = tmp / "run"
            run_dir.mkdir()
            other = tmp / "other"
            other.mkdir()
            with self.assertRaises(safeio.UnsafePathError):
                smoke.RunArtifacts(other, root=run_dir)

    def test_existing_regular_artifact_is_replaced_only_on_explicit_write(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            run_dir = Path(tmpdir) / "run"
            run_dir.mkdir()
            artifacts = smoke.RunArtifacts(run_dir, root=run_dir)
            artifacts.write_text("answer.txt", "first")
            artifacts.write_text("answer.txt", "second")
            self.assertEqual((run_dir / "answer.txt").read_text(encoding="utf-8"), "second")

    def test_run_one_does_not_spawn_when_artifact_path_is_unsafe(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            tmp = Path(tmpdir)
            run_dir = tmp / "run"
            run_dir.mkdir()
            outside = tmp / "outside"
            outside.mkdir()
            (run_dir / "C01").symlink_to(outside, target_is_directory=True)
            run = {
                "id": "C01_q01",
                "model_key": config.MODEL_SPECS[0].key,
                "context_size": 1024,
                "prompt_id": "P1",
                "question_id": "q01",
                "top_k": 1,
            }
            with mock.patch.object(smoke.subprocess, "Popen") as popen, \
                 self.assertRaises((safeio.UnsafePathError, OSError, ValueError)):
                smoke.run_one(run, {}, {}, run_dir / "C01", root=run_dir)
            popen.assert_not_called()
            self.assertEqual(list(outside.iterdir()), [])


# --------------------------------------------------------------------------
# 5. plan/resume invariants (mandatory manifest, duplicates, guard, SIGINT)
# --------------------------------------------------------------------------


class ResumeInvariants(unittest.TestCase):
    def test_duplicate_journal_run_id_refused_before_spawn(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            run_dir = Path(tmpdir) / "run"
            c1 = make_cell()
            plan = {"cells": [c1], "model_sha256": {}}
            digest = prepare_run(run_dir, plan)
            row = make_row(c1, digest)
            (run_dir / "runs.jsonl").write_text(
                json.dumps(row) + "\n" + json.dumps(row) + "\n", encoding="utf-8"
            )
            before = (run_dir / "runs.jsonl").read_bytes()
            with Patched(lambda *a, **k: self.fail("spawned")), \
                 contextlib.redirect_stderr(io.StringIO()) as err:
                code = matrix.run_matrix(plan, run_dir, resume=True)
            self.assertEqual(code, 2)
            self.assertIn("duplicate run_id", err.getvalue())
            self.assertEqual((run_dir / "runs.jsonl").read_bytes(), before)

    def test_unbound_artifact_refused_before_spawn(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            run_dir = Path(tmpdir) / "run"
            c1 = make_cell()
            plan = {"cells": [c1], "model_sha256": {}}
            prepare_run(run_dir, plan)
            write_artifacts(run_dir, c1)
            with Patched(lambda *a, **k: self.fail("spawned")), \
                 contextlib.redirect_stderr(io.StringIO()) as err:
                code = matrix.run_matrix(plan, run_dir, resume=True)
            self.assertEqual(code, 2)
            self.assertIn("artifacts without journal row", err.getvalue())

    def test_per_cell_guard_is_called_and_stops_before_second_spawn(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            run_dir = Path(tmpdir) / "run"
            c1, c2 = make_cell("C01_q01"), make_cell("C01_q02")
            plan = {"cells": [c1, c2], "model_sha256": {}}
            digest = matrix.plan_sha256(plan)
            calls = {"n": 0}
            spawned: list[str] = []

            def preflight():
                calls["n"] += 1
                ok = calls["n"] <= 2  # initial + first cell
                return {"ok": ok, "checks": [], "violations": [] if ok else ["pressure"]}

            def fake(*args, **kwargs):
                cell = next(x for x in plan["cells"] if x["run_id"] == args[0]["id"])
                write_artifacts(run_dir, cell)
                spawned.append(cell["run_id"])
                return make_row(cell, digest)

            with mock.patch.object(matrix.models, "verify_model", side_effect=verified), \
                 mock.patch.object(matrix.memory_guard, "preflight", side_effect=preflight), \
                 mock.patch.object(matrix.smoke, "run_one", side_effect=fake), \
                 contextlib.redirect_stderr(io.StringIO()):
                code = matrix.run_matrix(plan, run_dir)
            self.assertEqual(code, 1)
            self.assertEqual(spawned, ["C01_q01"])
            self.assertEqual(calls["n"], 3)
            stopped = json.loads((run_dir / "stopped.json").read_text(encoding="utf-8"))
            self.assertEqual(stopped["stage"], "preflight")

    def test_sigint_stop_event_records_stopped_and_never_spawns(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            run_dir = Path(tmpdir) / "run"
            c1 = make_cell()
            plan = {"cells": [c1], "model_sha256": {}}
            stop = threading.Event()
            stop.set()
            with Patched(lambda *a, **k: self.fail("spawned")) as _patches:
                code = matrix.run_matrix(plan, run_dir, stop_event=stop)
            self.assertEqual(code, 130)
            stopped = json.loads((run_dir / "stopped.json").read_text(encoding="utf-8"))
            self.assertEqual(stopped["stage"], "external_signal")
            self.assertFalse((run_dir / "summary.json").exists())

    def test_corrupt_progress_is_derived_not_trusted(self) -> None:
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            run_dir = Path(tmpdir) / "run"
            c1 = make_cell()
            plan = {"cells": [c1], "model_sha256": {}}
            digest = prepare_run(run_dir, plan)
            (run_dir / "progress.json").write_text("{not json", encoding="utf-8")

            def fake(*args, **kwargs):
                write_artifacts(run_dir, c1)
                return make_row(c1, digest)

            with Patched(fake):
                self.assertEqual(matrix.run_matrix(plan, run_dir, resume=True), 0)
            progress = json.loads((run_dir / "progress.json").read_text(encoding="utf-8"))
            self.assertIn("cells", progress)

    def test_full_plan_94_spawns_and_26_overflow_rows(self) -> None:
        plan, _digest = matrix.load_verified_plan(M49_PLAN)
        with tempfile.TemporaryDirectory(dir=PROJECT) as tmpdir:
            run_dir = Path(tmpdir) / "m3_matrix_synthetic"
            spawned: list[str] = []
            digest = matrix.plan_sha256(plan)

            def fake(run, *args, **kwargs):
                cell = next(c for c in plan["cells"] if c["run_id"] == run["id"])
                write_artifacts(run_dir, cell)
                spawned.append(run["id"])
                return make_row(cell, digest)

            with Patched(fake):
                code = matrix.run_matrix(plan, run_dir)
            self.assertEqual(code, 0)
            self.assertEqual(len(spawned), 94)
            rows = [
                json.loads(line)
                for line in (run_dir / "runs.jsonl").read_text(encoding="utf-8").splitlines()
            ]
            self.assertEqual(len(rows), 120)
            self.assertEqual(
                sum(1 for row in rows if row.get("status") == "context_overflow"), 26
            )
            summary = json.loads((run_dir / "summary.json").read_text(encoding="utf-8"))
            self.assertEqual(summary["completed_valid"], 94)
            self.assertEqual(summary["context_overflow"], 26)
            touched = {
                row["run_id"]
                for row in rows
                if row.get("status") == "context_overflow"
            }
            self.assertFalse(touched & set(spawned))


# --------------------------------------------------------------------------
# 6. preservation
# --------------------------------------------------------------------------


class Preservation(unittest.TestCase):
    def test_protected_hashes(self) -> None:
        for relative, expected in PROTECTED.items():
            self.assertEqual(sha_file(PROJECT / relative), expected, relative)

    def test_plan_has_no_duplicate_run_ids(self) -> None:
        plan = json.loads(M49_PLAN.read_text(encoding="utf-8"))
        ids = [cell["run_id"] for cell in plan["cells"]]
        self.assertEqual(len(ids), len(set(ids)))


if __name__ == "__main__":
    unittest.main(verbosity=2)
