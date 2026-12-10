from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import config
import experiment
import memory_guard
import smoke


class FakeProc:
    pid = 123

    def __init__(self, wait_error: Exception | None = None) -> None:
        self.wait_error = wait_error
        self.returncode = 0

    def wait(self, timeout: float | None = None) -> int:
        if self.wait_error is not None:
            raise self.wait_error
        return 0


def terminated() -> memory_guard.TerminationResult:
    return memory_guard.TerminationResult(
        "terminated", 123, True, False, (), "group cleared"
    )


def empty_scan() -> memory_guard.ProcessScan:
    return memory_guard.ProcessScan(True, (), None)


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


def context():
    questions = {item["id"]: item for item in experiment.load_control_questions()}
    evidence = experiment.load_evidence(top_k=1)
    return smoke.SMOKE_RUNS[0], evidence, questions


class StopProcessTest(unittest.TestCase):
    @mock.patch.object(smoke.memory_guard, "scan_llama_processes", return_value=empty_scan())
    @mock.patch.object(
        smoke.memory_guard, "terminate_group", return_value=terminated()
    )
    def test_successful_stop(self, _terminate, _scan) -> None:
        result = smoke._stop_process(FakeProc())
        self.assertEqual(result.status, "terminated")

    @mock.patch.object(smoke.memory_guard, "scan_llama_processes", return_value=empty_scan())
    @mock.patch.object(
        smoke.memory_guard, "terminate_group", return_value=terminated()
    )
    def test_wait_timeout_is_failure(self, _terminate, _scan) -> None:
        proc = FakeProc(subprocess.TimeoutExpired("llama-cli", 30))
        result = smoke._stop_process(proc)
        self.assertEqual(result.status, "termination_failed")

    @mock.patch.object(
        smoke.memory_guard,
        "scan_llama_processes",
        return_value=memory_guard.ProcessScan(
            True, ({"pid": 999, "command": "llama-cli"},), None
        ),
    )
    @mock.patch.object(
        smoke.memory_guard, "terminate_group", return_value=terminated()
    )
    def test_remaining_process_is_failure(self, _terminate, _scan) -> None:
        result = smoke._stop_process(FakeProc())
        self.assertEqual(result.status, "termination_failed")
        self.assertIn(999, result.remaining)

    @mock.patch.object(
        smoke.memory_guard,
        "scan_llama_processes",
        return_value=memory_guard.ProcessScan(False, (), "ps failed"),
    )
    @mock.patch.object(
        smoke.memory_guard, "terminate_group", return_value=terminated()
    )
    def test_ps_error_is_failure(self, _terminate, _scan) -> None:
        result = smoke._stop_process(FakeProc())
        self.assertEqual(result.status, "termination_failed")


class RunOneFailureTest(unittest.TestCase):
    def test_pre_sample_failure_does_not_spawn(self) -> None:
        run, evidence, questions = context()
        with tempfile.TemporaryDirectory(dir=config.PROJECT_ROOT) as tmp:
            with mock.patch.object(
                smoke.memory_guard,
                "collect_memory",
                return_value=memory_guard.MemorySampleResult(
                    False, None, ("vm_stat: failed",)
                ),
            ):
                with mock.patch.object(smoke.subprocess, "Popen") as popen:
                    result = smoke.run_one(
                        run, evidence, questions, Path(tmp)
                    )
            self.assertEqual(result["status"], "failed")
            self.assertEqual(result["failure_reason"], "pre_sample_failed")
            popen.assert_not_called()
            base = Path(tmp) / run["id"]
            for name in ("metrics.json", "answer.txt", "stdout.txt", "stderr.txt"):
                self.assertTrue((base / name).is_file(), name)

    def test_spawn_failure_is_failed(self) -> None:
        run, evidence, questions = context()
        with tempfile.TemporaryDirectory(dir=config.PROJECT_ROOT) as tmp:
            with mock.patch.object(
                smoke.memory_guard,
                "collect_memory",
                return_value=memory_guard.MemorySampleResult(
                    True, healthy_sample(), ()
                ),
            ):
                with mock.patch.object(
                    smoke.memory_guard,
                    "scan_llama_processes",
                    return_value=empty_scan(),
                ):
                    with mock.patch.object(
                        smoke.subprocess, "Popen", side_effect=OSError("spawn failed")
                    ):
                        result = smoke.run_one(
                            run, evidence, questions, Path(tmp)
                        )
            self.assertEqual(result["status"], "failed")
            self.assertEqual(result["failure_reason"], "spawn_failed")


class RssTest(unittest.TestCase):
    def test_error_returns_none(self) -> None:
        failed = memory_guard.CommandResult(False, "", "", 1, False, "failed")
        with mock.patch.object(smoke.memory_guard, "_run_command", return_value=failed):
            self.assertIsNone(smoke._rss_kb())

    def test_malformed_returns_none(self) -> None:
        bad = memory_guard.CommandResult(True, "not a row\n", "", 0, False, None)
        with mock.patch.object(smoke.memory_guard, "_run_command", return_value=bad):
            self.assertIsNone(smoke._rss_kb())


if __name__ == "__main__":
    unittest.main()
