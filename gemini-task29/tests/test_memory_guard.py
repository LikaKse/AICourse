from __future__ import annotations

import subprocess
import unittest
from unittest import mock

import config
import memory_guard


def sample(**overrides) -> memory_guard.MemorySample:
    values = dict(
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
    values.update(overrides)
    return memory_guard.MemorySample(**values)


def ok_sample() -> memory_guard.MemorySampleResult:
    return memory_guard.MemorySampleResult(True, sample(), ())


def ok_scan() -> memory_guard.ProcessScan:
    return memory_guard.ProcessScan(True, (), None)


def command(ok: bool = True, stdout: str = "", stderr: str = "") -> memory_guard.CommandResult:
    return memory_guard.CommandResult(
        ok, stdout, stderr, 0 if ok else 1, False, None if ok else "failed"
    )


VM_TEXT = """Mach Virtual Memory Statistics: (page size of 4096 bytes)
Pages free: 100.
Pages active: 500.
Pages inactive: 200.
Pages speculative: 50.
Pages wired down: 10.
Pages purgeable: 5.
File-backed pages: 20.
Pages occupied by compressor: 10.
"""

SWAP_TEXT = "total = 3072,00M  used = 100,00M  free = 900,00M  (encrypted)"
PERCENT_TEXT = "System-wide memory free percentage: 60%"


class ViolationTest(unittest.TestCase):
    def test_ok(self) -> None:
        self.assertIsNone(memory_guard.violation_reason(sample(), sample()))

    def test_low_available_mib(self) -> None:
        self.assertEqual(
            memory_guard.violation_reason(
                sample(),
                sample(free_pages=100, inactive_pages=0, speculative_pages=0),
            ),
            "available_mib",
        )

    def test_raw_free_is_not_the_signal(self) -> None:
        self.assertIsNone(
            memory_guard.violation_reason(
                sample(), sample(free_pages=1_000, inactive_pages=500_000)
            )
        )

    def test_swap_growth(self) -> None:
        self.assertEqual(
            memory_guard.violation_reason(
                sample(swap_used_mb=100.0), sample(swap_used_mb=700.0)
            ),
            "swap_growth",
        )

    def test_swap_exhausted(self) -> None:
        self.assertEqual(
            memory_guard.violation_reason(
                sample(swap_free_mb=900.0), sample(swap_free_mb=10.0)
            ),
            "swap_free",
        )

    def test_pressure(self) -> None:
        self.assertEqual(
            memory_guard.violation_reason(sample(), sample(pressure_level=2)),
            "pressure",
        )

    def test_unknown_metric_is_not_safe(self) -> None:
        self.assertEqual(
            memory_guard.violation_reason(sample(), sample(pressure_level=None)),
            "observability",
        )


class CommandTest(unittest.TestCase):
    def test_timeout_is_failure(self) -> None:
        with mock.patch(
            "subprocess.run",
            side_effect=subprocess.TimeoutExpired("vm_stat", 10),
        ):
            result = memory_guard._run_command(["vm_stat"])
        self.assertFalse(result.ok)
        self.assertTrue(result.timed_out)

    def test_oserror_is_failure(self) -> None:
        with mock.patch("subprocess.run", side_effect=OSError("not found")):
            result = memory_guard._run_command(["vm_stat"])
        self.assertFalse(result.ok)
        self.assertFalse(result.timed_out)


class CollectMemoryTest(unittest.TestCase):
    def test_collects_all_metrics(self) -> None:
        results = [
            command(stdout=VM_TEXT),
            command(stdout=SWAP_TEXT),
            command(stdout="1\n"),
            command(stdout=PERCENT_TEXT),
        ]
        with mock.patch.object(memory_guard, "_run_command", side_effect=results):
            result = memory_guard.collect_memory()
        self.assertTrue(result.ok, result.errors)
        assert result.sample is not None
        self.assertEqual(result.sample.page_size, 4096)
        self.assertAlmostEqual(
            result.sample.available_mib() or 0, 350 * 4096 / 1048576, places=3
        )
        self.assertEqual(result.sample.free_percent, 60)

    def test_vm_stat_error_is_fail_closed(self) -> None:
        results = [
            command(False),
            command(stdout=SWAP_TEXT),
            command(stdout="1"),
            command(stdout=PERCENT_TEXT),
        ]
        with mock.patch.object(memory_guard, "_run_command", side_effect=results):
            result = memory_guard.collect_memory()
        self.assertFalse(result.ok)

    def test_missing_speculative_fails(self) -> None:
        vm = VM_TEXT.replace("Pages speculative: 50.\n", "")
        results = [
            command(stdout=vm),
            command(stdout=SWAP_TEXT),
            command(stdout="1"),
            command(stdout=PERCENT_TEXT),
        ]
        with mock.patch.object(memory_guard, "_run_command", side_effect=results):
            result = memory_guard.collect_memory()
        self.assertFalse(result.ok)
        self.assertIn("missing or malformed speculative_pages", result.errors)

    def test_missing_page_size_fails(self) -> None:
        vm = VM_TEXT.replace("page size of 4096 bytes", "unknown page size")
        results = [
            command(stdout=vm),
            command(stdout=SWAP_TEXT),
            command(stdout="1"),
            command(stdout=PERCENT_TEXT),
        ]
        with mock.patch.object(memory_guard, "_run_command", side_effect=results):
            result = memory_guard.collect_memory()
        self.assertFalse(result.ok)

    def test_memory_pressure_error_is_diagnostic_only(self) -> None:
        results = [
            command(stdout=VM_TEXT),
            command(stdout=SWAP_TEXT),
            command(stdout="1"),
            command(False),
        ]
        with mock.patch.object(memory_guard, "_run_command", side_effect=results):
            result = memory_guard.collect_memory()
        self.assertTrue(result.ok, result.errors)
        self.assertIsNone(result.sample.free_percent)
        self.assertTrue(any("memory_pressure" in item for item in result.warnings))

    def test_missing_free_percent_is_diagnostic_only(self) -> None:
        results = [
            command(stdout=VM_TEXT),
            command(stdout=SWAP_TEXT),
            command(stdout="1"),
            command(stdout="no percentage here"),
        ]
        with mock.patch.object(memory_guard, "_run_command", side_effect=results):
            result = memory_guard.collect_memory()
        self.assertTrue(result.ok, result.errors)
        self.assertIsNone(result.sample.free_percent)


class ScanTest(unittest.TestCase):
    def test_empty_output_ok(self) -> None:
        with mock.patch.object(memory_guard, "_run_command", return_value=command()):
            scan = memory_guard.scan_llama_processes()
        self.assertTrue(scan.ok)
        self.assertEqual(scan.processes, ())

    def test_finds_process(self) -> None:
        text = "123 S /tmp/llama-cli\n"
        with mock.patch.object(
            memory_guard, "_run_command", return_value=command(stdout=text)
        ):
            scan = memory_guard.scan_llama_processes()
        self.assertTrue(scan.ok)
        self.assertEqual(scan.processes[0]["pid"], 123)
        self.assertEqual(scan.zombies, ())

    def test_zombie_is_not_active(self) -> None:
        text = "123 Z /tmp/llama-cli\n"
        with mock.patch.object(
            memory_guard, "_run_command", return_value=command(stdout=text)
        ):
            scan = memory_guard.scan_llama_processes()
        self.assertTrue(scan.ok)
        self.assertEqual(scan.processes, ())
        self.assertEqual(scan.zombies[0]["pid"], 123)

    def test_ps_error_is_not_empty(self) -> None:
        with mock.patch.object(
            memory_guard, "_run_command", return_value=command(False)
        ):
            scan = memory_guard.scan_llama_processes()
        self.assertFalse(scan.ok)

    def test_malformed_output_fails(self) -> None:
        with mock.patch.object(
            memory_guard, "_run_command", return_value=command(stdout="not a pid\n")
        ):
            scan = memory_guard.scan_llama_processes()
        self.assertFalse(scan.ok)


class EvaluateTest(unittest.TestCase):
    def test_start_ok(self) -> None:
        evaluation = memory_guard.evaluate(
            ok_sample(),
            phase="start",
            process_scan=ok_scan(),
            disk_free=config.REQUIRED_DISK_BYTES + 1,
        )
        self.assertTrue(evaluation.ok, evaluation.violations)

    def test_start_requires_processes_and_disk(self) -> None:
        evaluation = memory_guard.evaluate(
            ok_sample(),
            phase="start",
            process_scan=memory_guard.ProcessScan(False, (), "ps failed"),
            disk_free=None,
        )
        self.assertFalse(evaluation.ok)
        self.assertIn("process_scan_failed", evaluation.violations)
        self.assertIn("disk_free", evaluation.violations)

    def test_runtime_thresholds(self) -> None:
        low = memory_guard.MemorySampleResult(
            True, sample(free_pages=1, inactive_pages=1, speculative_pages=1), ()
        )
        evaluation = memory_guard.evaluate(low, phase="runtime", baseline=sample())
        self.assertIn("available_mib", evaluation.violations)

    def test_runtime_unknown_swap_fails(self) -> None:
        result = memory_guard.MemorySampleResult(
            True, sample(swap_used_mb=None), ()
        )
        evaluation = memory_guard.evaluate(
            result, phase="runtime", baseline=sample()
        )
        self.assertFalse(evaluation.ok)

    def test_missing_free_percent_does_not_fail(self) -> None:
        evaluation = memory_guard.evaluate(
            memory_guard.MemorySampleResult(True, sample(free_percent=None), ()),
            phase="start",
            process_scan=ok_scan(),
            disk_free=config.REQUIRED_DISK_BYTES + 1,
        )
        self.assertTrue(evaluation.ok, evaluation.violations)


class PreflightTest(unittest.TestCase):
    def _preflight(self, **kwargs) -> dict:
        defaults = dict(
            sample_result=ok_sample(),
            process_scan=ok_scan(),
            disk_free=config.REQUIRED_DISK_BYTES + 1,
        )
        defaults.update(kwargs)
        return memory_guard.preflight(**defaults)

    def test_ok(self) -> None:
        report = self._preflight()
        self.assertTrue(report["ok"], report["checks"])

    def test_low_available(self) -> None:
        report = self._preflight(
            sample_result=memory_guard.MemorySampleResult(
                True, sample(free_pages=1, inactive_pages=0, speculative_pages=0), ()
            )
        )
        self.assertFalse(report["ok"])

    def test_low_swap_free(self) -> None:
        report = self._preflight(
            sample_result=memory_guard.MemorySampleResult(
                True, sample(swap_free_mb=1.0), ()
            )
        )
        self.assertFalse(report["ok"])

    def test_critical_pressure(self) -> None:
        report = self._preflight(
            sample_result=memory_guard.MemorySampleResult(
                True, sample(pressure_level=2), ()
            )
        )
        self.assertFalse(report["ok"])

    def test_active_llama_process(self) -> None:
        report = self._preflight(
            process_scan=memory_guard.ProcessScan(
                True, ({"pid": 1, "command": "llama-cli"},), None
            )
        )
        self.assertFalse(report["ok"])

    def test_unknown_metric_fails(self) -> None:
        report = self._preflight(
            sample_result=memory_guard.MemorySampleResult(
                True, sample(pressure_level=None), ()
            )
        )
        self.assertFalse(report["ok"])

    def test_low_disk(self) -> None:
        report = self._preflight(disk_free=0)
        self.assertFalse(report["ok"])

    def test_disk_usage_error_fails(self) -> None:
        with mock.patch.object(
            memory_guard.shutil, "disk_usage", side_effect=OSError("denied")
        ):
            report = memory_guard.preflight(
                sample_result=ok_sample(), process_scan=ok_scan()
            )
        self.assertFalse(report["ok"])
        self.assertIn("disk_free", report["violations"])

    def test_thresholds_are_mib(self) -> None:
        report = self._preflight()
        self.assertEqual(
            report["thresholds"]["start_reserve_mib"],
            config.GUARD_START_RESERVE_MIB,
        )
        self.assertEqual(
            report["thresholds"]["runtime_floor_mib"],
            config.GUARD_RUNTIME_FLOOR_MIB,
        )
        self.assertEqual(
            report["thresholds"]["min_swap_free_start_mb"],
            config.GUARD_MIN_SWAP_FREE_START_MB,
        )
        self.assertEqual(
            report["thresholds"]["min_swap_free_runtime_mb"],
            config.GUARD_MIN_SWAP_FREE_RUNTIME_MB,
        )


if __name__ == "__main__":
    unittest.main()
