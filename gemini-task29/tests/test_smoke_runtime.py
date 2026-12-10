from __future__ import annotations

import io
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import config
import evaluation
import experiment
import memory_guard
import smoke


def healthy_sample() -> memory_guard.MemorySample:
    return memory_guard.MemorySample(
        page_size=4096,
        free_pages=200_000,
        inactive_pages=500_000,
        speculative_pages=5_000,
        compressed_pages=10_000,
        file_backed_pages=300_000,
        swap_used_mb=100.0,
        swap_free_mb=900.0,
        pressure_level=1,
        free_percent=70,
    )


def low_sample() -> memory_guard.MemorySample:
    return memory_guard.MemorySample(
        page_size=4096,
        free_pages=1,
        inactive_pages=1,
        speculative_pages=1,
        compressed_pages=10_000,
        file_backed_pages=300_000,
        swap_used_mb=100.0,
        swap_free_mb=900.0,
        pressure_level=1,
        free_percent=70,
    )


def healthy_result() -> memory_guard.MemorySampleResult:
    return memory_guard.MemorySampleResult(True, healthy_sample(), ())


def empty_scan() -> memory_guard.ProcessScan:
    return memory_guard.ProcessScan(True, (), None)


def terminated() -> memory_guard.TerminationResult:
    return memory_guard.TerminationResult(
        "terminated", 123, True, False, (), "group cleared"
    )


class FakePopen:
    def __init__(self, polls: list[int], returncode: int = 0) -> None:
        self.pid = 123
        self.returncode = returncode
        self.stderr = io.BytesIO(b"")
        self._polls = list(polls)

    def poll(self) -> int | None:
        if self._polls:
            return self._polls.pop(0)
        return self.returncode

    def wait(self, timeout: float | None = None) -> int:
        return self.returncode


class RuntimePathTest(unittest.TestCase):
    def _context(self):
        questions = {item["id"]: item for item in experiment.load_control_questions()}
        evidence = experiment.load_evidence(top_k=1)
        return smoke.SMOKE_RUNS[0], evidence, questions

    def _openpty(self):
        return os.pipe()

    def _run(self, *, polls, stop_event=None, collects=None):
        run, evidence, questions = self._context()
        tmp = tempfile.TemporaryDirectory(dir=config.PROJECT_ROOT)
        self.addCleanup(tmp.cleanup)
        fake = FakePopen(polls)
        collect_side_effect = collects or [healthy_result()] * 4
        with mock.patch.object(
            smoke.memory_guard, "collect_memory", side_effect=collect_side_effect
        ):
            with mock.patch.object(
                smoke.memory_guard,
                "scan_llama_processes",
                return_value=empty_scan(),
            ):
                with mock.patch.object(
                    smoke.memory_guard,
                    "terminate_group",
                    return_value=terminated(),
                ):
                    with mock.patch.object(
                        smoke.pty, "openpty", side_effect=self._openpty
                    ):
                        with mock.patch.object(smoke.fcntl, "ioctl"):
                            with mock.patch.object(
                                smoke.subprocess, "Popen", return_value=fake
                            ):
                                with mock.patch.object(smoke, "_rss_kb", return_value=None):
                                    with mock.patch.object(smoke.time, "sleep"):
                                        result = smoke.run_one(
                                            run,
                                            evidence,
                                            questions,
                                            Path(tmp.name),
                                            stop_event=stop_event,
                                        )
        return result, Path(tmp.name) / run["id"]

    def test_successful_runtime_path(self) -> None:
        result, base = self._run(polls=[None, 0])
        self.assertEqual(result["status"], "completed_valid")
        self.assertIsNone(result["guard"]["termination"])
        self.assertEqual(result["eval_version"], evaluation.EVAL_VERSION)
        self.assertEqual(result["rubric_sha256"], evaluation.rubric_sha256())
        self.assertEqual(len(result["prompt_sha256"]), 64)
        for name in ("metrics.json", "answer.txt", "stdout.txt", "stderr.txt"):
            self.assertTrue((base / name).is_file(), name)

    def test_stop_event_is_not_completed_valid(self) -> None:
        event = threading.Event()
        event.set()
        result, base = self._run(polls=[None], stop_event=event)
        self.assertEqual(result["status"], "interrupted")
        self.assertIsNotNone(result["guard"]["termination"])
        self.assertTrue(result["guard"]["stop_requested"])
        self.assertEqual(
            (result["guard"]["termination"] or {}).get("status"), "terminated"
        )
        self.assertTrue((base / "metrics.json").is_file())

    def test_runtime_guard_violation(self) -> None:
        result, base = self._run(
            polls=[None],
            collects=[
                healthy_result(),
                memory_guard.MemorySampleResult(True, low_sample(), ()),
                healthy_result(),
            ],
        )
        self.assertEqual(result["status"], "guard_interrupted")
        self.assertEqual(result["guard"]["stop_reason"], "available_mib")
        self.assertTrue(result["guard"]["stop_requested"])
        self.assertTrue((base / "metrics.json").is_file())


if __name__ == "__main__":
    unittest.main()
