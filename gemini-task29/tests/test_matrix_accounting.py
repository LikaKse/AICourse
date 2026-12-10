from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path

import config
import matrix


def make_cell(run_id: str = "C01_q01", status: str = "planned") -> dict:
    return {
        "run_id": run_id,
        "config_id": "C01",
        "model_key": "model",
        "context_size": 1024,
        "prompt_id": "P1",
        "question_id": "q01",
        "top_k": 1,
        "status": status,
        "prompt_tokens_measured": 10,
        "prompt_budget": 100,
        "reason": "overflow" if status == "context_overflow" else None,
    }


def make_row(
    run_id: str = "C01_q01",
    *,
    status: str = "completed",
    exit_code: int = 0,
    guard: dict | None = None,
) -> dict:
    return {
        "run_id": run_id,
        "config_id": "C01",
        "model_key": "model",
        "context_size": 1024,
        "prompt_id": "P1",
        "question_id": "q01",
        "top_k": 1,
        "status": status,
        "exit_code": exit_code,
        "guard": guard or {"stop_reason": None},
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


def write_run_meta(run_dir: Path, plan: dict) -> dict:
    digest = matrix.plan_sha256(plan)
    payload = {
        "schema_version": matrix.RUN_META_SCHEMA,
        "created_at_utc": "2026-12-10T00:00:00Z",
        "plan_sha256": digest,
        "plan_file_sha256": hashlib.sha256(
            (run_dir / "plan.json").read_bytes()
        ).hexdigest(),
        "source_plan_sha256": None,
        "plan_version": plan.get("plan_version"),
    }
    (run_dir / "run_meta.json").write_text(
        json.dumps(payload), encoding="utf-8"
    )
    return payload


def write_artifacts(
    run_dir: Path,
    row: dict,
    *,
    answer: str = "ok",
    stderr: str = "",
    metrics: dict | None = None,
    metrics_raw: str | None = None,
) -> Path:
    base = run_dir / row["config_id"] / row["run_id"]
    base.mkdir(parents=True, exist_ok=True)
    (base / "answer.txt").write_text(answer + "\n", encoding="utf-8")
    (base / "stdout.txt").write_text("stdout\n", encoding="utf-8")
    (base / "stderr.txt").write_text(stderr, encoding="utf-8")
    if metrics_raw is None:
        payload = {
            "answer": answer,
            "answer_chars": len(answer),
            "status": "completed_valid",
        }
        if metrics:
            payload.update(metrics)
        (base / "metrics.json").write_text(
            json.dumps(payload) + "\n", encoding="utf-8"
        )
    else:
        (base / "metrics.json").write_text(metrics_raw, encoding="utf-8")
    return base


class CellStatusTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(dir=config.PROJECT_ROOT)
        self.run_dir = Path(self.tmp.name)
        self.cell = make_cell()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_completed_valid_with_empty_stderr(self) -> None:
        row = make_row()
        write_artifacts(self.run_dir, row, stderr="")
        self.assertEqual(
            matrix.cell_status(self.cell, [row], self.run_dir), "completed_valid"
        )

    def test_completed_valid_with_empty_answer(self) -> None:
        row = make_row()
        write_artifacts(self.run_dir, row, answer="")
        self.assertEqual(
            matrix.cell_status(self.cell, [row], self.run_dir), "completed_valid"
        )

    def test_missing_stderr_is_failed(self) -> None:
        row = make_row()
        base = write_artifacts(self.run_dir, row)
        (base / "stderr.txt").unlink()
        self.assertEqual(matrix.cell_status(self.cell, [row], self.run_dir), "failed")

    def test_missing_metrics_is_failed(self) -> None:
        row = make_row()
        base = write_artifacts(self.run_dir, row)
        (base / "metrics.json").unlink()
        self.assertEqual(matrix.cell_status(self.cell, [row], self.run_dir), "failed")

    def test_empty_stdout_is_allowed(self) -> None:
        row = make_row()
        base = write_artifacts(self.run_dir, row)
        (base / "stdout.txt").write_text("", encoding="utf-8")
        self.assertEqual(
            matrix.cell_status(self.cell, [row], self.run_dir), "completed_valid"
        )

    def test_invalid_metrics_is_failed(self) -> None:
        row = make_row()
        write_artifacts(self.run_dir, row, metrics_raw="{not json")
        self.assertEqual(matrix.cell_status(self.cell, [row], self.run_dir), "failed")

    def test_answer_metrics_mismatch_is_integrity(self) -> None:
        row = make_row()
        write_artifacts(self.run_dir, row, answer="ok", metrics={"answer_chars": 5})
        self.assertEqual(
            matrix.cell_status(self.cell, [row], self.run_dir),
            "data_integrity_error",
        )

    def test_guard_stop_without_valid(self) -> None:
        row = make_row(
            status="guard_interrupted",
            guard={
                "stop_reason": "pressure",
                "stop_requested": True,
                "termination": {"status": "terminated"},
            },
        )
        write_artifacts(self.run_dir, row, answer="")
        self.assertEqual(
            matrix.cell_status(self.cell, [row], self.run_dir), "guard_interrupted"
        )

    def test_completed_valid_with_stop_requested_is_integrity(self) -> None:
        row = make_row(
            status="completed_valid",
            guard={
                "stop_reason": None,
                "stop_requested": True,
                "termination": {"status": "terminated"},
            },
        )
        write_artifacts(self.run_dir, row)
        self.assertEqual(
            matrix.cell_status(self.cell, [row], self.run_dir),
            "data_integrity_error",
        )

    def test_termination_failed_without_stop_is_integrity(self) -> None:
        row = make_row(
            status="completed_valid",
            guard={
                "stop_reason": None,
                "stop_requested": False,
                "termination": {"status": "termination_failed"},
            },
        )
        write_artifacts(self.run_dir, row)
        self.assertEqual(
            matrix.cell_status(self.cell, [row], self.run_dir),
            "data_integrity_error",
        )

    def test_pre_sample_failure_is_failed(self) -> None:
        row = make_row(status="failed", guard={"stop_reason": None, "pre_sample_ok": False})
        self.assertEqual(matrix.cell_status(self.cell, [row], self.run_dir), "failed")

    def test_termination_failed_is_failed(self) -> None:
        row = make_row(
            status="failed",
            guard={
                "stop_reason": "pressure",
                "stop_requested": True,
                "termination": {"status": "termination_failed"},
            },
        )
        write_artifacts(self.run_dir, row, answer="")
        self.assertEqual(matrix.cell_status(self.cell, [row], self.run_dir), "failed")

    def test_retry_keeps_cell_valid_and_counts_attempts(self) -> None:
        bad = make_row(
            status="guard_interrupted",
            guard={
                "stop_reason": "pressure",
                "stop_requested": True,
                "termination": {"status": "terminated"},
            },
        )
        good = make_row()
        write_artifacts(self.run_dir, good)
        status = matrix.cell_status(self.cell, [bad, good], self.run_dir)
        self.assertEqual(status, "completed_valid")
        summary = matrix.attempts_summary(
            [bad, good], self.run_dir, {"cells": [self.cell]}
        )
        self.assertEqual(summary["attempts"]["completed_valid"], 1)
        self.assertEqual(summary["attempts"]["guard_interrupted"], 1)

    def test_legacy_completed_guard_row_is_guard_interrupted(self) -> None:
        row = make_row(
            status="completed",
            guard={"stop_reason": "low_free_pages"},
        )
        write_artifacts(self.run_dir, row, answer="")
        self.assertEqual(
            matrix.cell_status(self.cell, [row], self.run_dir), "guard_interrupted"
        )

    def test_duplicate_valid_rows_count_one_cell(self) -> None:
        first = make_row()
        second = make_row()
        write_artifacts(self.run_dir, second)
        summary = matrix.attempts_summary(
            [first, second], self.run_dir, {"cells": [self.cell]}
        )
        self.assertEqual(summary["cells"]["completed_valid"], 1)
        self.assertEqual(summary["attempts"]["completed_valid"], 2)

    def test_overflow_cell(self) -> None:
        overflow = make_cell(status="context_overflow")
        self.assertEqual(
            matrix.cell_status(overflow, [], self.run_dir), "context_overflow"
        )

    def test_overflow_with_artifact_is_integrity(self) -> None:
        overflow = make_cell(status="context_overflow")
        row = make_row()
        write_artifacts(self.run_dir, row)
        self.assertEqual(
            matrix.cell_status(overflow, [row], self.run_dir),
            "data_integrity_error",
        )

    def test_partial_dir_is_interrupted(self) -> None:
        base = self.run_dir / "C01" / "C01_q01"
        base.mkdir(parents=True)
        (base / "command.txt").write_text("x", encoding="utf-8")
        self.assertEqual(
            matrix.cell_status(self.cell, [], self.run_dir), "interrupted"
        )

    def test_not_started(self) -> None:
        self.assertEqual(
            matrix.cell_status(self.cell, [], self.run_dir), "not_started"
        )


class IdentityTest(unittest.TestCase):
    def test_complete_identity(self) -> None:
        cell = make_cell()
        row = make_row()
        self.assertIsNone(matrix.identity_problem(row, cell))

    def test_each_missing_identity_field(self) -> None:
        cell = make_cell()
        for key in matrix.IDENTITY_KEYS:
            row = make_row()
            del row[key]
            problem = matrix.identity_problem(row, cell)
            self.assertIsNotNone(problem, key)
            self.assertIn(key, problem or "")

    def test_mismatched_identity(self) -> None:
        cell = make_cell()
        row = make_row()
        row["context_size"] = 2048
        self.assertIn("context_size", matrix.identity_problem(row, cell) or "")


class RunMatrixStatusTest(unittest.TestCase):
    def _run(self, row: dict) -> tuple[int, dict, dict]:
        from types import SimpleNamespace
        from unittest import mock

        with tempfile.TemporaryDirectory(dir=config.PROJECT_ROOT) as tmp:
            run_dir = Path(tmp) / "run"
            cell = make_cell()
            plan = {"cells": [cell], "model_sha256": {}}
            verifications = [
                SimpleNamespace(
                    spec=spec,
                    status=matrix.models.STATUS_VERIFIED,
                    local_sha256=spec.expected_sha256,
                    blocked_reason=None,
                )
                for spec in config.MODEL_SPECS
            ]

            def fake_run(*args, **kwargs):
                if row.get("status") in {"completed", "completed_valid"}:
                    write_artifacts(Path(args[3]).parent, row)
                return dict(row)

            with mock.patch.object(matrix.models, "verify_model", side_effect=verifications):
                with mock.patch.object(
                    matrix.memory_guard,
                    "preflight",
                    return_value={"ok": True, "checks": [], "violations": []},
                ):
                    with mock.patch.object(
                        matrix.smoke, "run_one", side_effect=fake_run
                    ):
                        code = matrix.run_matrix(plan, run_dir)
            rows = [
                json.loads(line)
                for line in (run_dir / "runs.jsonl").read_text().splitlines()
                if line
            ]
            summary = json.loads((run_dir / "summary.json").read_text())
            return code, rows[0], summary

    def test_completed_valid(self) -> None:
        row = make_row()
        code, written, summary = self._run(row)
        self.assertEqual(code, 0)
        self.assertEqual(written["status"], "completed_valid")
        self.assertEqual(summary["completed_valid"], 1)

    def test_guard_interrupted(self) -> None:
        row = make_row(
            status="guard_interrupted",
            guard={
                "stop_reason": "pressure",
                "stop_requested": True,
                "termination": {"status": "terminated"},
            },
        )
        code, written, summary = self._run(row)
        self.assertEqual(code, 1)
        self.assertEqual(written["status"], "guard_interrupted")
        self.assertEqual(summary["guard_interrupted"], 1)
        self.assertEqual(summary["completed_valid"], 0)

    def test_timeout(self) -> None:
        row = make_row(status="timeout")
        row["timed_out"] = True
        row["guard"] = {
            "stop_reason": None,
            "stop_requested": True,
            "termination": {"status": "terminated"},
        }
        code, written, summary = self._run(row)
        self.assertEqual(code, 1)
        self.assertEqual(written["status"], "timeout")
        self.assertEqual(summary["timeout"], 1)

    def test_failed(self) -> None:
        row = make_row(status="failed", exit_code=1)
        row["failure_reason"] = "nonzero_exit"
        code, written, summary = self._run(row)
        self.assertEqual(code, 1)
        self.assertEqual(written["status"], "failed")
        self.assertEqual(summary["failed"], 1)

    def test_termination_failed(self) -> None:
        row = make_row(
            status="failed",
            guard={
                "stop_reason": "pressure",
                "stop_requested": True,
                "termination": {"status": "termination_failed"},
            },
        )
        row["failure_reason"] = "termination_failed"
        code, written, summary = self._run(row)
        self.assertEqual(code, 1)
        self.assertEqual(written["status"], "failed")
        self.assertEqual(summary["failed"], 1)
        self.assertEqual(summary["termination_failed_attempts"], 1)

    def test_data_integrity_error(self) -> None:
        row = make_row(
            status="completed_valid",
            guard={
                "stop_reason": None,
                "stop_requested": True,
                "termination": {"status": "terminated"},
            },
        )
        code, _written, summary = self._run(row)
        self.assertEqual(code, 1)
        self.assertEqual(summary["data_integrity_error"], 1)


class AggregateQualityTest(unittest.TestCase):
    def _run(self, *, usable: bool | None, factual: bool = True, eval_version: str = "v1", prompt_sha: str = "p1") -> dict:
        quality = {
            "eval_version": eval_version,
            "factual_correctness": factual,
            "is_correct": factual,
            "quality_usable": usable,
            "quality_complete": bool(usable),
            "abstention_correct": False,
            "evidence_copy_suspected": False,
            "truncation": False,
            "citation_compliance": True,
            "needs_manual_review": False,
        }
        if usable is None:
            quality.pop("quality_usable")
            quality.pop("quality_complete")
        return {
            "config_id": "C01",
            "model_key": "model",
            "context_size": 1024,
            "prompt_id": "P1",
            "rubric_sha256": "r1",
            "prompt_sha256": prompt_sha,
            "quality": quality,
            "ttft_ms": 10.0,
            "generation_tokens_per_s": 1.0,
            "peak_rss_kb": 1000,
            "prompt_tokens": 5,
        }

    def test_accuracy_uses_quality_usable(self) -> None:
        metrics = matrix.aggregate([self._run(usable=True), self._run(usable=False)])
        self.assertEqual(metrics["quality_usable"], 1)
        self.assertEqual(metrics["accuracy"], 0.5)
        self.assertEqual(metrics["factual_correct"], 2)

    def test_legacy_missing_quality_is_not_substituted(self) -> None:
        metrics = matrix.aggregate([self._run(usable=None)])
        self.assertIsNone(metrics["accuracy"])
        self.assertEqual(metrics["quality_not_computed"], 1)
        self.assertEqual(metrics["factual_correct"], 1)

    def test_incompatible_versions_are_rejected(self) -> None:
        with self.assertRaises(ValueError):
            matrix.aggregate(
                [
                    self._run(usable=True, eval_version="v1"),
                    self._run(usable=True, eval_version="v2"),
                ]
            )

    def test_incompatible_prompt_hash_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            matrix.aggregate(
                [
                    self._run(usable=True, prompt_sha="p1"),
                    self._run(usable=True, prompt_sha="p2"),
                ]
            )


class ResumeHelpersTest(unittest.TestCase):
    def test_plan_hash_changes(self) -> None:
        first = {"cells": []}
        second = {"cells": [1]}
        self.assertNotEqual(matrix.plan_sha256(first), matrix.plan_sha256(second))

    def test_read_jsonl_strict_rejects_broken_line(self) -> None:
        with tempfile.TemporaryDirectory(dir=config.PROJECT_ROOT) as tmp:
            path = Path(tmp) / "runs.jsonl"
            path.write_text('{"run_id": "a"}\n{broken\n', encoding="utf-8")
            with self.assertRaises(ValueError):
                matrix._read_jsonl_strict(path)

    def test_progress_is_atomic(self) -> None:
        with tempfile.TemporaryDirectory(dir=config.PROJECT_ROOT) as tmp:
            run_dir = Path(tmp)
            plan = {"cells": [make_cell()]}
            row = make_row()
            write_artifacts(run_dir, row)
            matrix.write_progress(run_dir, plan, [row], row["run_id"])
            payload = json.loads((run_dir / "progress.json").read_text())
            self.assertEqual(payload["schema_version"], "day29-m3-progress")
            self.assertFalse((run_dir / "progress.json.tmp").exists())

    def test_120_cell_counts(self) -> None:
        cells = []
        for index in range(120):
            status = "context_overflow" if index < 5 else "planned"
            cell = make_cell(run_id=f"R{index:03d}", status=status)
            cells.append(cell)
        with tempfile.TemporaryDirectory(dir=config.PROJECT_ROOT) as tmp:
            summary = matrix.attempts_summary([], Path(tmp), {"cells": cells})
        self.assertEqual(summary["cells"]["context_overflow"], 5)
        self.assertEqual(summary["cells"]["not_started"], 115)
        self.assertEqual(summary["cells"]["completed_valid"], 0)
        self.assertEqual(summary["attempts"]["total"], 0)

    def test_c04_resume_does_not_add_missing_overflow_row(self) -> None:
        from types import SimpleNamespace
        from unittest import mock

        with tempfile.TemporaryDirectory(dir=config.PROJECT_ROOT) as tmp:
            run_dir = Path(tmp) / "run"
            run_dir.mkdir()
            cell = make_cell(run_id="C04_q02_tool_routing", status="context_overflow")
            plan = {"cells": [cell], "model_sha256": {}}
            (run_dir / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
            write_run_meta(run_dir, plan)
            (run_dir / "runs.jsonl").write_text("", encoding="utf-8")
            (run_dir / "summary.json").write_text(
                '{"historical": true}\n', encoding="utf-8"
            )
            (run_dir / "stopped.json").write_text(
                '{"historical": true}\n', encoding="utf-8"
            )
            verifications = [
                SimpleNamespace(
                    spec=spec,
                    status=matrix.models.STATUS_VERIFIED,
                    local_sha256=spec.expected_sha256,
                    blocked_reason=None,
                )
                for spec in config.MODEL_SPECS
            ]
            with mock.patch.object(matrix.models, "verify_model", side_effect=verifications):
                with mock.patch.object(
                    matrix.memory_guard,
                    "preflight",
                    return_value={"ok": True, "checks": [], "violations": []},
                ):
                    code = matrix.run_matrix(plan, run_dir, resume=True)
            self.assertEqual(code, 0)
            self.assertEqual((run_dir / "runs.jsonl").read_text(), "")
            self.assertEqual(
                (run_dir / "summary.json").read_text(), '{"historical": true}\n'
            )
            self.assertEqual(
                (run_dir / "stopped.json").read_text(), '{"historical": true}\n'
            )
            self.assertTrue(list(run_dir.glob("summary_resume_*.json")))
            self.assertTrue(list(run_dir.glob("stopped_resume_*.json")))
            sidecar = json.loads(
                next(run_dir.glob("summary_resume_*.json")).read_text()
            )
            self.assertEqual(sidecar["context_overflow"], 1)
            self.assertEqual(sidecar["not_started"], 0)

    def test_resume_appends_without_rewriting_existing_row(self) -> None:
        from types import SimpleNamespace
        from unittest import mock

        with tempfile.TemporaryDirectory(dir=config.PROJECT_ROOT) as tmp:
            run_dir = Path(tmp) / "run"
            run_dir.mkdir()
            first_cell = make_cell(run_id="C01_q01")
            second_cell = make_cell(run_id="C01_q02")
            plan = {"cells": [first_cell, second_cell], "model_sha256": {}}
            (run_dir / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
            write_run_meta(run_dir, plan)
            first = make_row(run_id="C01_q01")
            first["plan_sha256"] = matrix.plan_sha256(plan)
            write_artifacts(run_dir, first)
            first_line = json.dumps(first, ensure_ascii=False) + "\n"
            (run_dir / "runs.jsonl").write_text(first_line, encoding="utf-8")
            second = make_row(run_id="C01_q02")
            verifications = [
                SimpleNamespace(
                    spec=spec,
                    status=matrix.models.STATUS_VERIFIED,
                    local_sha256=spec.expected_sha256,
                    blocked_reason=None,
                )
                for spec in config.MODEL_SPECS
            ]

            def fake_run(*args, **kwargs):
                write_artifacts(Path(args[3]).parent, second)
                return dict(second)

            with mock.patch.object(matrix.models, "verify_model", side_effect=verifications):
                with mock.patch.object(
                    matrix.memory_guard,
                    "preflight",
                    return_value={"ok": True, "checks": [], "violations": []},
                ):
                    with mock.patch.object(
                        matrix.smoke, "run_one", side_effect=fake_run
                    ):
                        code = matrix.run_matrix(plan, run_dir, resume=True)
            self.assertEqual(code, 0)
            lines = (run_dir / "runs.jsonl").read_text().splitlines()
            self.assertEqual(len(lines), 2)
            self.assertEqual(lines[0] + "\n", first_line)
            summary = json.loads((run_dir / "summary.json").read_text())
            self.assertEqual(summary["completed_valid"], 2)
            self.assertEqual(summary["attempts"]["total"], 2)

    def test_successful_run_matrix_with_mocked_model(self) -> None:
        from types import SimpleNamespace
        from unittest import mock

        with tempfile.TemporaryDirectory(dir=config.PROJECT_ROOT) as tmp:
            run_dir = Path(tmp) / "run"
            cell = make_cell()
            plan = {"cells": [cell], "model_sha256": {}}
            verifications = [
                SimpleNamespace(
                    spec=spec,
                    status=matrix.models.STATUS_VERIFIED,
                    local_sha256=spec.expected_sha256,
                    blocked_reason=None,
                )
                for spec in config.MODEL_SPECS
            ]
            fake = make_row()
            fake["config_id"] = "C01"

            def fake_run(*args, **kwargs):
                write_artifacts(Path(args[3]).parent, fake)
                return dict(fake)

            with mock.patch.object(matrix.models, "verify_model", side_effect=verifications):
                with mock.patch.object(
                    matrix.memory_guard,
                    "preflight",
                    return_value={"ok": True, "checks": [], "violations": []},
                ):
                    with mock.patch.object(
                        matrix.smoke, "run_one", side_effect=fake_run
                    ):
                        code = matrix.run_matrix(plan, run_dir)
            self.assertEqual(code, 0)
            rows = [
                json.loads(line)
                for line in (run_dir / "runs.jsonl").read_text().splitlines()
                if line
            ]
            self.assertEqual(len(rows), 1)
            summary = json.loads((run_dir / "summary.json").read_text())
            self.assertEqual(summary["completed_valid"], 1)
            self.assertEqual(summary["cells"][0]["status"], "completed_valid")

    def test_external_stop_writes_stopped_without_summary(self) -> None:
        import threading
        from types import SimpleNamespace
        from unittest import mock

        with tempfile.TemporaryDirectory(dir=config.PROJECT_ROOT) as tmp:
            run_dir = Path(tmp) / "run"
            plan = {"cells": [make_cell()], "model_sha256": {}}
            stop_event = threading.Event()
            stop_event.set()
            verifications = [
                SimpleNamespace(
                    spec=spec,
                    status=matrix.models.STATUS_VERIFIED,
                    local_sha256=spec.expected_sha256,
                    blocked_reason=None,
                )
                for spec in config.MODEL_SPECS
            ]
            with mock.patch.object(matrix.models, "verify_model", side_effect=verifications):
                with mock.patch.object(
                    matrix.memory_guard,
                    "preflight",
                    return_value={"ok": True, "checks": [], "violations": []},
                ):
                    code = matrix.run_matrix(
                        plan, run_dir, stop_event=stop_event
                    )
            self.assertEqual(code, 130)
            stopped = json.loads((run_dir / "stopped.json").read_text())
            self.assertEqual(stopped["stage"], "external_signal")
            self.assertFalse((run_dir / "summary.json").exists())


if __name__ == "__main__":
    unittest.main()
