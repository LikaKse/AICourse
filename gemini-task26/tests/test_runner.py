import argparse
import io
import json
import os
import signal
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from run_experiment import (  # noqa: E402
    CONFIG_PATH,
    DEFAULT_DEPENDENCIES,
    FileIdentity,
    LLAMA_ENV,
    MONITOR_ENV,
    MONITOR_SCRIPT,
    TIME_BIN,
    TRUSTED_MONITOR_SCRIPT_SHA256,
    TRUSTED_RUNTIME_BINARY_SHA256,
    ModelFiles,
    MonitorController,
    PreflightError,
    RunDependencies,
    SwapReading,
    _run_command,
    _seal_and_publish_result,
    _run_experiment,
    _write_result_safely,
    artifact_identity_errors,
    build_parser,
    cleanup_is_confirmed,
    drain_monitor_lines,
    file_identity,
    load_config,
    make_not_run_result,
    monitor_blocks_success,
    monitor_violation,
    parse_llama_cli_metrics,
    parse_monitor_sample,
    process_group_members,
    process_identity,
    read_boot_id,
    read_swap,
    read_thermal_state,
    read_time_l_peak_rss,
    main,
    result_requires_state_block,
    safe_call,
    stop_process,
    verify_model_files,
    verify_monitor_script,
    verify_production_dependencies,
    verify_runtime_binary,
    verify_time_bin,
    write_block_state_safely,
    write_emergency_result,
)
from day26_core import (  # noqa: E402
    A_RSS_LIMIT_BYTES,
    EXPECTED_MODEL_FILE_SPECS,
    validate_result_row,
)
from day26_state import (  # noqa: E402
    init_state,
    paths as state_paths,
    write_block_state,
    write_run_in_progress,
)
from day26_tokenizer import sha256_file  # noqa: E402


def completed(stdout: str, returncode: int = 0) -> subprocess.CompletedProcess:
    return subprocess.CompletedProcess(["cmd"], returncode, stdout, "")


class FakeProcess:
    def __init__(self, exit_on=None):
        self.exit_on = exit_on
        self.exited = False
        self.received = []

    def poll(self):
        return 0 if self.exited else None

    def wait(self, timeout):
        if self.exited:
            return 0
        raise subprocess.TimeoutExpired("fake", timeout)


def monitor_line(
    *,
    rss: str = "1000",
    rss_bytes: str = "1024000",
    used: str = "10.0",
    free: str = "900.0",
    pressure: str = "normal",
    timestamp: str | None = None,
    pid: int = 123,
) -> str:
    ts = timestamp or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return f"{ts},{pid},{rss},{rss_bytes},{used},{free},{pressure}"


class RunnerHelpersTest(unittest.TestCase):
    def test_read_time_l_peak_rss(self):
        text = (
            "        1.23 real         0.10 user         0.05 sys\n"
            "  123456789  maximum resident set size\n"
            "         0  average shared memory size\n"
        )
        self.assertEqual(read_time_l_peak_rss(text), 123456789)
        self.assertIsNone(read_time_l_peak_rss("no metrics"))

    def test_parse_monitor_sample_and_empty_rss(self):
        header = "timestamp,pid,rss_kb,rss_bytes,swap_used_mb,swap_free_mb,memory_pressure"
        self.assertIsNone(parse_monitor_sample(header))
        self.assertIsNone(parse_monitor_sample(""))
        self.assertIsNone(parse_monitor_sample("   \n"))
        sample = parse_monitor_sample(
            "2026-12-07T00:00:00Z,123,,,10.5,900.0,normal",
            expected_pid=123,
        )
        self.assertIsNotNone(sample)
        self.assertIsNone(sample.rss_bytes)
        self.assertEqual(sample.swap_used_mb, 10.5)
        with self.assertRaises(ValueError):
            parse_monitor_sample("2026-12-07T00:00:00Z,0,1,1024,10,900,normal")
        with self.assertRaises(ValueError):
            parse_monitor_sample("2026-12-07T00:00:00Z,123,1,not-a-number,10,900,normal")
        with self.assertRaises(ValueError):
            parse_monitor_sample("2026-12-07T00:00:00Z,123,1,1024,10")
        with self.assertRaises(ValueError):
            parse_monitor_sample(
                "2026-12-07T00:00:00Z,123,1,1024,10,900,normal",
                expected_pid=999,
            )

    def test_monitor_violation_thresholds(self):
        sample = parse_monitor_sample(monitor_line())
        self.assertIsNone(
            monitor_violation(
                sample, rss_limit_bytes=4 * 1024**3, b2_swap_used_mb=50.0
            )
        )
        self.assertEqual(
            monitor_violation(sample, rss_limit_bytes=1000000, b2_swap_used_mb=50.0),
            "rss_limit_exceeded",
        )
        high_growth = parse_monitor_sample(monitor_line(used="600.0", free="800.0"))
        self.assertEqual(
            monitor_violation(
                high_growth, rss_limit_bytes=4 * 1024**3, b2_swap_used_mb=50.0
            ),
            "swap_growth_exceeded",
        )
        low_free = parse_monitor_sample(monitor_line(used="10.0", free="100.0"))
        self.assertEqual(
            monitor_violation(
                low_free, rss_limit_bytes=4 * 1024**3, b2_swap_used_mb=10.0
            ),
            "swap_free_low",
        )
        critical = parse_monitor_sample(monitor_line(pressure="critical"))
        self.assertEqual(
            monitor_violation(
                critical, rss_limit_bytes=4 * 1024**3, b2_swap_used_mb=10.0
            ),
            "memory_pressure_critical",
        )

    def test_monitor_grace_and_freshness(self):
        now = datetime.now(timezone.utc)
        controller = MonitorController(
            rss_limit_bytes=4 * 1024**3,
            b2_swap_used_mb=10.0,
            interval_seconds=0.5,
            expected_pid=123,
            grace_seconds=5.0,
        )
        missing = monitor_line(rss="", rss_bytes="", timestamp=now.strftime("%Y-%m-%dT%H:%M:%SZ"))
        self.assertIsNone(
            controller.feed(missing, now_monotonic=1.0, now_utc=now)
        )
        complete = monitor_line(timestamp=now.strftime("%Y-%m-%dT%H:%M:%SZ"))
        self.assertIsNone(
            controller.feed(complete, now_monotonic=2.0, now_utc=now)
        )
        self.assertIsNone(controller.freshness_violation(3.0))
        self.assertEqual(controller.freshness_violation(20.0), "monitor_stale")

        controller = MonitorController(
            rss_limit_bytes=4 * 1024**3,
            b2_swap_used_mb=10.0,
            interval_seconds=0.5,
            expected_pid=123,
            grace_seconds=5.0,
        )
        self.assertIsNone(
            controller.feed(missing, now_monotonic=1.0, now_utc=now)
        )
        self.assertEqual(
            controller.feed(missing, now_monotonic=7.0, now_utc=now),
            "monitor_metrics_unavailable",
        )

        controller = MonitorController(
            rss_limit_bytes=4 * 1024**3,
            b2_swap_used_mb=10.0,
            interval_seconds=0.5,
            expected_pid=123,
        )
        self.assertEqual(
            controller.feed(
                monitor_line(rss_bytes=str(4 * 1024**3)),
                now_monotonic=1.0,
                now_utc=now,
            ),
            "rss_limit_exceeded",
        )

    def test_monitor_finalize_requires_complete_latest_sample(self):
        now = datetime.now(timezone.utc)
        controller = MonitorController(
            rss_limit_bytes=4 * 1024**3,
            b2_swap_used_mb=10.0,
            interval_seconds=0.5,
            expected_pid=123,
        )
        issues = controller.finalize(returncode=0, partial_buffer="", now_monotonic=1.0)
        self.assertIn("monitor_no_samples", issues)
        issues = controller.finalize(returncode=1, partial_buffer="x", now_monotonic=1.0)
        self.assertIn("monitor_failed", issues)
        self.assertIn("monitor_partial_row", issues)
        controller.feed(
            monitor_line(timestamp=now.strftime("%Y-%m-%dT%H:%M:%SZ")),
            now_monotonic=1.0,
            now_utc=now,
        )
        controller.feed(
            monitor_line(rss="", rss_bytes="", timestamp=now.strftime("%Y-%m-%dT%H:%M:%SZ")),
            now_monotonic=2.0,
            now_utc=now,
        )
        issues = controller.finalize(returncode=0, partial_buffer="", now_monotonic=3.0)
        self.assertIn("monitor_last_sample_incomplete", issues)

    def test_stop_process_escalation(self):
        def make_process(exit_on):
            proc = FakeProcess(exit_on=exit_on)

            def signal_group(sig):
                proc.received.append(sig)
                if sig == exit_on:
                    proc.exited = True

            return proc, signal_group

        proc, signal_group = make_process(signal.SIGKILL)
        outcome = stop_process(
            proc, signal_group=signal_group, remaining_counter=lambda: 0
        )
        self.assertEqual(proc.received, [signal.SIGINT, signal.SIGTERM, signal.SIGKILL])
        self.assertTrue(outcome["exited"])

        proc, signal_group = make_process(signal.SIGINT)
        outcome = stop_process(
            proc, signal_group=signal_group, remaining_counter=lambda: 0
        )
        self.assertEqual(proc.received, [signal.SIGINT])
        self.assertFalse(outcome["sigterm_sent"])
        self.assertTrue(outcome["exited"])

        proc = FakeProcess()
        proc.exited = True
        outcome = stop_process(
            proc, signal_group=lambda sig: None, remaining_counter=lambda: 0
        )
        self.assertEqual(proc.received, [])
        self.assertTrue(outcome["exited"])

    def test_model_file_verification(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            model_file = root / "model.gguf"
            model_file.write_bytes(b"model-data")
            digest = sha256_file(model_file)
            cfg = {
                "files": [
                    {
                        "name": "model.gguf",
                        "size_bytes": model_file.stat().st_size,
                        "sha256": digest,
                    }
                ]
            }
            files = verify_model_files(cfg, root)
            self.assertEqual(files.sha256_joined, digest)
            with self.assertRaises(PreflightError):
                verify_model_files(
                    dict(cfg, files=[dict(cfg["files"][0], size_bytes=1)]), root
                )
            with self.assertRaises(PreflightError):
                verify_model_files(
                    dict(cfg, files=[dict(cfg["files"][0], sha256="0" * 64)]), root
                )

    def test_runtime_hash_and_architecture(self):
        def fake_runner(_cmd, **_kwargs):
            return completed("Mach-O 64-bit executable x86_64")

        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp) / "llama-cli"
            binary.write_bytes(b"fake")
            binary.chmod(0o755)
            digest = sha256_file(binary)
            description = verify_runtime_binary(
                binary, expected_sha256=digest, runner=fake_runner
            )
            self.assertIn("x86_64", description)
            with self.assertRaises(PreflightError):
                verify_runtime_binary(
                    binary, expected_sha256="0" * 64, runner=fake_runner
                )
            with self.assertRaises(PreflightError):
                verify_runtime_binary(binary, expected_sha256=None, runner=fake_runner)
            with self.assertRaises(PreflightError):
                verify_runtime_binary(Path("/bin/echo"), expected_sha256="0" * 64)

    def test_invalid_utf8_config_is_controlled_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "models.json"
            path.write_bytes(b"\xff\xfe")
            with self.assertRaises(PreflightError):
                load_config(path)

    def test_trusted_paths_and_config(self):
        self.assertTrue(load_config(CONFIG_PATH)["verified_locally"] is False)
        monitor_hash = sha256_file(MONITOR_SCRIPT)
        self.assertEqual(
            verify_monitor_script(
                MONITOR_SCRIPT, expected_sha256=monitor_hash
            ).resolve(),
            MONITOR_SCRIPT.resolve(),
        )
        self.assertEqual(verify_time_bin(TIME_BIN).resolve(), TIME_BIN.resolve())
        for func, bad in (
            (verify_monitor_script, Path("/bin/echo")),
            (verify_time_bin, Path("/bin/echo")),
        ):
            with self.assertRaises(PreflightError):
                if func is verify_monitor_script:
                    func(bad, expected_sha256="0" * 64)
                else:
                    func(bad)
        parser = build_parser()
        with redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                parser.parse_args(["--llama-cli", "/bin/echo"])
            with self.assertRaises(SystemExit):
                parser.parse_args(["--monitor-script", "/tmp/x"])
            with self.assertRaises(SystemExit):
                parser.parse_args(["--time-bin", "/tmp/x"])
            with self.assertRaises(SystemExit):
                parser.parse_args(["--config", "/tmp/x"])
        for deps in (
            RunDependencies(monitor_script=Path("/bin/echo")),
            RunDependencies(time_bin=Path("/bin/echo")),
            RunDependencies(config_path=Path("/tmp/x")),
            RunDependencies(runtime_binary=Path("/bin/echo")),
            RunDependencies(state_dir=Path("/tmp/x")),
        ):
            with self.assertRaises(PreflightError):
                verify_production_dependencies(deps)
        with self.assertRaises(PreflightError):
            verify_production_dependencies(DEFAULT_DEPENDENCIES)
        self.assertIsNone(TRUSTED_RUNTIME_BINARY_SHA256)
        self.assertIsNone(TRUSTED_MONITOR_SCRIPT_SHA256)

    def test_monitor_hash_and_process_identity(self):
        monitor_hash = sha256_file(MONITOR_SCRIPT)
        self.assertEqual(
            verify_monitor_script(
                MONITOR_SCRIPT,
                expected_sha256=monitor_hash,
            ).resolve(),
            MONITOR_SCRIPT.resolve(),
        )
        with self.assertRaises(PreflightError):
            verify_monitor_script(
                MONITOR_SCRIPT,
                expected_sha256="0" * 64,
            )
        identity = process_identity(
            123,
            runner=lambda *_a, **_k: completed(
                "Mon Dec  8 10:00:00 2026 user /path/to/llama-cli --arg\n"
            ),
        )
        self.assertEqual(
            identity,
            "Mon Dec 8 10:00:00 2026 user /path/to/llama-cli --arg",
        )
        with self.assertRaises(PreflightError):
            process_identity(123, runner=lambda *_a, **_k: completed("", 1))

    def test_artifact_identity_detects_change(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "artifact"
            path.write_bytes(b"one")
            before = {str(path): file_identity(path)}
            self.assertEqual(
                artifact_identity_errors(before, paths_to_check=[path]),
                [],
            )
            path.write_bytes(b"two")
            errors = artifact_identity_errors(before, paths_to_check=[path])
            self.assertTrue(any(item.startswith("artifact_changed") for item in errors))

    def test_llama_and_monitor_environments_are_minimal(self):
        for env in (LLAMA_ENV, MONITOR_ENV):
            self.assertEqual(env["PATH"], "/usr/bin:/bin:/usr/sbin:/sbin")
            self.assertNotIn("DYLD_INSERT_LIBRARIES", env)
            self.assertFalse(any(key.startswith("LLAMA_") for key in env))
            self.assertFalse(any(key.startswith("GGML_") for key in env))

    def test_boot_swap_and_thermal_readers(self):
        boot = read_boot_id(
            runner=lambda *_a, **_k: completed("{ sec = 1750000000, usec = 0 }")
        )
        self.assertEqual(boot, "boot-1750000000")
        with self.assertRaises(PreflightError):
            read_boot_id(runner=lambda *_a, **_k: completed("garbage"))

        swap = read_swap(
            runner=lambda *_a, **_k: completed(
                "vm.swapusage: total = 2048.00M  used = 10.00M  free = 2038.00M  (encrypted)"
            )
        )
        self.assertEqual(swap.used_mb, 10.0)
        self.assertEqual(swap.free_mb, 2038.0)
        comma_swap = read_swap(
            runner=lambda *_a, **_k: completed(
                "total = 10240,00M  used = 8938,50M  free = 1301,50M  (encrypted)"
            )
        )
        self.assertEqual(comma_swap.used_mb, 8938.5)
        self.assertEqual(comma_swap.free_mb, 1301.5)

        state, throttled = read_thermal_state(
            runner=lambda *_a, **_k: completed(
                "CPU_Scheduler_Limit = 100\nCPU_Speed_Limit = 100"
            )
        )
        self.assertEqual((state, throttled), ("normal", False))
        state, throttled = read_thermal_state(
            runner=lambda *_a, **_k: completed("CPU_Speed_Limit = 80")
        )
        self.assertEqual((state, throttled), ("throttled", True))
        self.assertEqual(
            read_thermal_state(runner=lambda *_a, **_k: completed("", 1)),
            ("unavailable", None),
        )

    def test_parse_llama_cli_metrics_does_not_mix_prompt_and_eval(self):
        text = """
llama_print_timings:        load time =     100.00 ms
llama_print_timings:      prompt eval time =     200.00 ms /    10 tokens
llama_print_timings:        eval time =     1000.00 ms /    50 runs
llama_print_timings:       total time =     1300.00 ms
"""
        metrics = parse_llama_cli_metrics(text)
        self.assertEqual(metrics["cli_prompt_eval_ms"], 200.0)
        self.assertEqual(metrics["generation_time_s"], 1.0)
        self.assertEqual(metrics["output_tokens_actual"], 50)
        self.assertEqual(metrics["total_time_s"], 1.3)

    def test_not_run_result_is_schema_valid(self):
        result = make_not_run_result(
            run_id="a_ctx_512",
            experiment_type="cli",
            stop_reason="tokenizer_unavailable",
            context_size=512,
            output_tokens_target=64,
            reserve_tokens=32,
        )
        self.assertEqual(validate_result_row(result), [])
        self.assertIsNone(result["b2_id"])
        self.assertIsNone(result["b3_id"])

    def test_safe_call_and_emergency_result(self):
        diagnostics = []
        self.assertEqual(
            safe_call("boom", lambda: (_ for _ in ()).throw(RuntimeError("x")), default=7, diagnostics=diagnostics),
            7,
        )
        self.assertTrue(diagnostics)
        with tempfile.TemporaryDirectory() as tmp:
            path = write_emergency_result(
                out_dir=tmp,
                run_id="a_ctx_512",
                payload={"reason": "finalization_error"},
            )
            self.assertTrue(path.is_file())
            self.assertIn("finalization_error", path.read_text(encoding="utf-8"))

    def test_missing_state_is_not_run_and_result_is_written(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "out"
            args = argparse.Namespace(
                run_id="a_ctx_512",
                run_kind="context",
                prompt_id="context_sweep",
                context_size=512,
                output_tokens=64,
                reserve_tokens=32,
                out_dir=str(out_dir),
            )
            deps = RunDependencies(state_dir=Path(tmp) / "state")
            result = _run_experiment(args, deps=deps)
            self.assertEqual(result["status"], "NOT RUN")
            self.assertIn("state", result["stop_reason"])
            self.assertTrue((out_dir / "a_ctx_512" / "result.json").is_file())

    def test_unfinished_run_marker_blocks_preflight(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp) / "state"
            init_state(state_dir)
            write_run_in_progress(
                state_dir,
                run_id="crashed",
                boot_id="boot-old",
                supervisor_pid=12345,
                child_pid=12346,
                child_pgid=12346,
            )
            prompt = ROOT / "benchmarks" / "prompts" / "medium.txt"
            out_dir = Path(tmp) / "out"
            args = argparse.Namespace(
                run_id="a_ctx_512",
                run_kind="context",
                prompt_id="context_sweep",
                context_size=512,
                output_tokens=64,
                reserve_tokens=32,
                out_dir=str(out_dir),
                role="A",
                prompt=str(prompt),
                model_dir=str(Path(tmp) / "models"),
                tokenizer=str(Path(tmp) / "tokenizer"),
                tokenizer_manifest=str(Path(tmp) / "manifest.json"),
                b1=str(Path(tmp) / "b1.json"),
            )
            deps = RunDependencies(state_dir=state_dir)
            with mock.patch(
                "run_experiment.verify_production_dependencies",
                return_value=None,
            ):
                result = _run_experiment(args, deps=deps)
            self.assertEqual(result["status"], "NOT RUN")
            self.assertIn("run_in_progress", result["stop_reason"])
            self.assertTrue((out_dir / "a_ctx_512" / "result.json").is_file())

    def test_active_block_cannot_be_bypassed_by_different_out_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp) / "state"
            init_state(state_dir)
            write_block_state(
                state_dir,
                boot_id="boot-1",
                run_id="previous",
                reason="thermal_state_unavailable",
            )
            prompt = ROOT / "benchmarks" / "prompts" / "medium.txt"
            for name in ("out-one", "out-two"):
                out_dir = Path(tmp) / name
                args = argparse.Namespace(
                    run_id="a_ctx_512",
                    run_kind="context",
                    prompt_id="context_sweep",
                    context_size=512,
                    output_tokens=64,
                    reserve_tokens=32,
                    out_dir=str(out_dir),
                    role="A",
                    prompt=str(prompt),
                    model_dir=str(Path(tmp) / "models"),
                    tokenizer=str(Path(tmp) / "tokenizer"),
                    tokenizer_manifest=str(Path(tmp) / "manifest.json"),
                    b1=str(Path(tmp) / "b1.json"),
                )
                deps = RunDependencies(state_dir=state_dir)
                with mock.patch(
                    "run_experiment.verify_production_dependencies",
                    return_value=None,
                ), mock.patch(
                    "run_experiment.read_boot_id",
                    return_value="boot-1",
                ):
                    result = _run_experiment(args, deps=deps)
                self.assertEqual(result["status"], "NOT RUN")
                self.assertIn("block", result["stop_reason"])
                self.assertTrue((out_dir / "a_ctx_512" / "result.json").is_file())

    def test_all_helper_commands_get_explicit_clean_environment(self):
        seen = []

        def fake_runner(command, **kwargs):
            seen.append((command, kwargs.get("env")))
            return completed("sec = 1\nused = 1M free = 2M total = 3M\nCPU_Scheduler_Limit = 100\n123 456\n")

        with mock.patch.dict(os.environ, {"DYLD_INSERT_LIBRARIES": "bad"}):
            read_boot_id(runner=fake_runner)
            read_swap(runner=fake_runner)
            read_thermal_state(runner=fake_runner)
            with mock.patch.object(
                subprocess, "run", side_effect=fake_runner
            ):
                process_group_members(123)
        self.assertTrue(seen)
        for command, env in seen:
            self.assertIsNotNone(env, command)
            self.assertEqual(env["PATH"], "/usr/bin:/bin:/usr/sbin:/sbin")
            self.assertNotIn("DYLD_INSERT_LIBRARIES", env)

    def test_run_command_rejects_missing_environment(self):
        with self.assertRaises(PreflightError):
            _run_command(["/bin/echo"], env=None, runner=lambda *a, **k: completed(""))

    def test_invalid_utf8_monitor_csv_is_diagnosed_and_blocked(self):
        class FakeProc:
            pid = os.getpid()
            returncode = 0

            def poll(self):
                return 0

            def wait(self, timeout=None):
                return 0

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state_dir = root / "state"
            init_state(state_dir)
            prompt = ROOT / "benchmarks" / "prompts" / "medium.txt"
            model_file = root / "qwen2.5-1.5b-instruct-q4_k_m.gguf"
            model_file.write_bytes(b"model")
            runtime = root / "llama-cli"
            runtime.write_bytes(b"runtime")
            runtime.chmod(0o755)
            tokenizer = root / "tokenizer"
            tokenizer.write_text("#!/bin/sh\nexit 0\n")
            tokenizer.chmod(0o755)
            manifest = root / "manifest.json"
            manifest.write_text("{}")
            b1 = root / "b1.json"
            b1.write_text("{}")
            out = root / "out"
            run_id = "a_ctx_512"
            model = {
                "model_id": "qwen2.5-1.5b-q4_k_m",
                "revision": "dd26da440ef0330c47919d1ecae0966d24022222",
                "quantization": "Q4_K_M",
            }
            expected_file = EXPECTED_MODEL_FILE_SPECS["A"][0]
            files = ModelFiles(
                model=model,
                paths=(model_file,),
                sizes=(expected_file["size_bytes"],),
                hashes=(expected_file["sha256"],),
            )
            args = argparse.Namespace(
                run_id=run_id,
                run_kind="context",
                prompt_id="context_sweep",
                context_size=512,
                output_tokens=64,
                reserve_tokens=32,
                out_dir=str(out),
                role="A",
                prompt=str(prompt),
                model_dir=str(root),
                tokenizer=str(tokenizer),
                tokenizer_manifest=str(manifest),
                b1=str(b1),
                threads=4,
                batch_size=512,
                seed=42,
                temperature=0.0,
                top_p=1.0,
                monitor_interval=0.5,
                recovery_wait=1.0,
                unresponsive_seconds=120.0,
            )
            deps = RunDependencies(
                state_dir=state_dir,
                runtime_binary=runtime,
                monitor_script=MONITOR_SCRIPT,
            )

            def popen(_command, **_kwargs):
                (out / run_id).mkdir(parents=True, exist_ok=True)
                (out / run_id / "monitor.csv").write_bytes(b"\xff\xfe bad")
                return FakeProc()

            patches = [
                mock.patch(
                    "run_experiment.verify_production_dependencies",
                    return_value=None,
                ),
                mock.patch("run_experiment.read_boot_id", return_value="boot-1"),
                mock.patch(
                    "run_experiment.block_state_error", return_value=None
                ),
                mock.patch(
                    "run_experiment.verify_model_files", return_value=files
                ),
                mock.patch(
                    "run_experiment.verify_runtime_binary",
                    return_value="Mach-O 64-bit x86_64",
                ),
                mock.patch(
                    "run_experiment.load_b1_snapshot",
                    return_value={
                        "snapshot_id": "b1_demo",
                        "boot_id": "boot-1",
                        "timestamp": "2026-12-07T00:00:00Z",
                        "swap_used_mb": 10.0,
                        "memory_pressure": "normal",
                    },
                ),
                mock.patch(
                    "run_experiment.read_swap",
                    return_value=SwapReading(10.0, 900.0, 1000.0),
                ),
                mock.patch(
                    "run_experiment.read_memory_pressure", return_value="normal"
                ),
                mock.patch(
                    "run_experiment.verify_manifest", return_value={}
                ),
                mock.patch(
                    "run_experiment.count_prompt_tokens", return_value=10
                ),
                mock.patch(
                    "run_experiment.check_context",
                    return_value={"fits": True},
                ),
                mock.patch("run_experiment.read_jsonl_rows", return_value=[]),
                mock.patch(
                    "run_experiment._context_prerequisite_error",
                    return_value=None,
                ),
                mock.patch(
                    "run_experiment.file_identity",
                    return_value=FileIdentity(1, 1, 1, 1),
                ),
                mock.patch(
                    "run_experiment.artifact_identity_errors",
                    return_value=[],
                ),
                mock.patch(
                    "run_experiment.process_identity", return_value="id"
                ),
                mock.patch(
                    "run_experiment.group_member_count", return_value=0
                ),
                mock.patch(
                    "run_experiment.stop_process",
                    return_value={"exited": True, "remaining": 0},
                ),
                mock.patch(
                    "run_experiment.read_time_l_peak_rss", return_value=1024
                ),
                mock.patch.object(
                    subprocess, "Popen", side_effect=popen
                ),
            ]
            for patch in patches:
                patch.start()
            try:
                result = _run_experiment(args, deps=deps)
            finally:
                for patch in reversed(patches):
                    patch.stop()
            self.assertEqual(result["status"], "aborted")
            self.assertIn("monitor_invalid_utf8", result["notes"])
            self.assertTrue((out / run_id / "result.json").is_file())
            self.assertTrue(state_paths(state_dir)["block"].is_file())
            self.assertFalse(state_paths(state_dir)["progress"].is_file())

    def test_seal_happens_before_publication_and_failure_publishes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state_dir = root / "state"
            init_state(state_dir)
            args = argparse.Namespace(
                out_dir=str(root / "out"), run_id="a_ctx_512"
            )
            result = make_not_run_result(
                run_id="a_ctx_512",
                experiment_type="cli",
                stop_reason="not_run",
            )
            deps = RunDependencies(state_dir=state_dir)
            order = []

            def seal_ok(*_a, **_k):
                order.append("seal")

            def write_ok(**_k):
                order.append("write")
                return True

            with mock.patch(
                "run_experiment.seal_run", side_effect=seal_ok
            ), mock.patch(
                "run_experiment._write_result_safely",
                side_effect=write_ok,
            ):
                sealed, written = _seal_and_publish_result(
                    args=args,
                    result=result,
                    deps=deps,
                    boot_id="boot-1",
                    diagnostics=[],
                )
            self.assertTrue(sealed)
            self.assertTrue(written)
            self.assertEqual(order, ["seal", "write"])

            with mock.patch(
                "run_experiment.seal_run",
                side_effect=OSError("seal failed"),
            ), mock.patch(
                "run_experiment._write_result_safely"
            ) as write:
                sealed, written = _seal_and_publish_result(
                    args=args,
                    result=result,
                    deps=deps,
                    boot_id="boot-1",
                    diagnostics=[],
                )
            self.assertFalse(sealed)
            self.assertFalse(written)
            write.assert_not_called()
            self.assertFalse((root / "out" / "a_ctx_512" / "result.json").exists())

            with mock.patch(
                "run_experiment.seal_run", side_effect=seal_ok
            ), mock.patch(
                "run_experiment._write_result_safely", return_value=False
            ):
                sealed, written = _seal_and_publish_result(
                    args=args,
                    result=result,
                    deps=deps,
                    boot_id="boot-1",
                    diagnostics=[],
                )
            self.assertTrue(sealed)
            self.assertFalse(written)
            self.assertFalse((root / "out" / "a_ctx_512" / "result.json").exists())

    def test_direct_runner_cli_is_fail_closed(self):
        argv = [
            "--allow-model-run",
            "--role", "A",
            "--tokenizer", "/tmp/tokenizer",
            "--tokenizer-manifest", "/tmp/manifest.json",
            "--model-dir", "/tmp/models",
            "--prompt", "/tmp/prompt.txt",
            "--run-id", "a_ctx_512",
            "--context-size", "512",
            "--output-tokens", "64",
            "--reserve-tokens", "32",
            "--b1", "/tmp/b1.json",
            "--out-dir", "/tmp/out",
        ]
        out = io.StringIO()
        with redirect_stdout(out):
            code = main(argv)
        self.assertEqual(code, 4)
        self.assertIn("must use run_llama.sh", out.getvalue())

    def test_next_runs_blocked_reason_requires_state_block(self):
        self.assertTrue(
            result_requires_state_block(
                {"next_runs_blocked_reason": "thermal_state_unavailable"}
            )
        )
        self.assertTrue(
            result_requires_state_block(
                {"next_runs_blocked_reason": "metrics_incomplete"}
            )
        )
        self.assertFalse(
            result_requires_state_block(
                {"next_runs_blocked_reason": None, "requires_reboot": False}
            )
        )

    def test_test_injection_is_not_a_production_argument(self):
        self.assertFalse(hasattr(RunDependencies(), "allow_test_paths"))
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp) / "state"
            init_state(state_dir)
            prompt = ROOT / "benchmarks" / "prompts" / "medium.txt"
            args = argparse.Namespace(
                run_id="a_ctx_512",
                run_kind="context",
                prompt_id="context_sweep",
                context_size=512,
                output_tokens=64,
                reserve_tokens=32,
                out_dir=str(Path(tmp) / "out"),
                role="A",
                prompt=str(prompt),
                model_dir=str(Path(tmp) / "models"),
                tokenizer=str(Path(tmp) / "tokenizer"),
                tokenizer_manifest=str(Path(tmp) / "manifest.json"),
                b1=str(Path(tmp) / "b1.json"),
            )
            deps = RunDependencies(state_dir=state_dir)
            result = _run_experiment(args, deps=deps)
            self.assertEqual(result["status"], "NOT RUN")
            self.assertIn("untrusted_dependency", result["stop_reason"])

    def test_final_monitor_drain_handles_malformed_rows(self):
        class RaisingController:
            def __init__(self, exc):
                self.exc = exc

            def feed(self, line):
                raise self.exc

        for exc in (ValueError("bad row"), OSError("read failed")):
            reasons, error, detail = drain_monitor_lines(
                ["bad"], RaisingController(exc)
            )
            self.assertEqual(reasons, [])
            self.assertEqual(error, "monitor_final_drain_failed")
            self.assertIn(type(exc).__name__, detail)

    def test_wrong_prompt_id_stops_before_subprocess(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state_dir = root / "state"
            init_state(state_dir)
            prompt = root / "prompt.txt"
            prompt.write_text("hello", encoding="utf-8")
            tokenizer = root / "tokenizer"
            tokenizer.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            manifest = root / "manifest.json"
            manifest.write_text("{}", encoding="utf-8")
            b1 = root / "b1.json"
            b1.write_text("{}", encoding="utf-8")
            model_file = root / "qwen2.5-1.5b-instruct-q4_k_m.gguf"
            model_file.write_bytes(b"model")
            runtime = root / "llama-cli"
            runtime.write_bytes(b"runtime")
            runtime.chmod(0o755)
            model = {"model_id": "qwen2.5-1.5b-q4_k_m", "revision": "rev", "quantization": "Q4_K_M"}
            files = ModelFiles(
                model=model,
                paths=(model_file,),
                sizes=(model_file.stat().st_size,),
                hashes=("a" * 64,),
            )
            args = argparse.Namespace(
                run_id="a_ctx_512",
                run_kind="context",
                prompt_id="manual",
                context_size=512,
                output_tokens=64,
                reserve_tokens=32,
                out_dir=str(root / "out"),
                role="A",
                prompt=str(prompt),
                model_dir=str(root),
                tokenizer=str(tokenizer),
                tokenizer_manifest=str(manifest),
                b1=str(b1),
            )
            deps = RunDependencies(
                state_dir=state_dir,
                runtime_binary=runtime,
                monitor_script=MONITOR_SCRIPT,
            )
            with mock.patch("run_experiment.verify_production_dependencies", return_value=None),                  mock.patch("run_experiment.load_config", return_value={}),                  mock.patch("run_experiment.find_model", return_value=model),                  mock.patch("run_experiment.read_boot_id", return_value="boot-1"),                  mock.patch("run_experiment.block_state_error", return_value=None),                  mock.patch("run_experiment.verify_model_files", return_value=files),                  mock.patch("run_experiment.verify_runtime_binary", return_value="Mach-O x86_64"),                  mock.patch("run_experiment.load_b1_snapshot", return_value={
                     "snapshot_id": "b1", "boot_id": "boot-1", "timestamp": "2026-12-07T00:00:00Z",
                     "swap_used_mb": 10.0, "memory_pressure": "normal"
                 }),                  mock.patch("run_experiment.read_swap", return_value=type("S", (), {"used_mb": 10.0, "free_mb": 900.0, "total_mb": 1000.0})()),                  mock.patch("run_experiment.verify_manifest", return_value={}),                  mock.patch("run_experiment.count_prompt_tokens", return_value=10),                  mock.patch("run_experiment.check_context", return_value={"fits": True}),                  mock.patch("run_experiment.read_jsonl_rows", return_value=[]),                  mock.patch("run_experiment.subprocess.Popen", side_effect=AssertionError("Popen must not run")):
                result = _run_experiment(args, deps=deps)
            self.assertEqual(result["status"], "NOT RUN")
            self.assertEqual(result["stop_reason"], "prompt_id_mismatch")

    def test_monitor_blocks_success_scenarios(self):
        self.assertFalse(monitor_blocks_success([], []))
        self.assertTrue(monitor_blocks_success([], ["rss_limit_exceeded"]))
        self.assertTrue(monitor_blocks_success(["monitor_failed"], []))
        self.assertTrue(monitor_blocks_success(["monitor_no_samples"], []))
        self.assertTrue(monitor_blocks_success(["monitor_last_sample_incomplete"], []))

    def test_monitor_exit_race_is_never_success(self):
        now = datetime.now(timezone.utc)
        # llama-cli exits after a monitor violation was already written.
        controller = MonitorController(
            rss_limit_bytes=4 * 1024**3,
            b2_swap_used_mb=10.0,
            interval_seconds=0.5,
            expected_pid=123,
        )
        reason = controller.feed(
            monitor_line(rss_bytes=str(4 * 1024**3)),
            now_monotonic=1.0,
            now_utc=now,
        )
        self.assertEqual(reason, "rss_limit_exceeded")
        self.assertTrue(monitor_blocks_success([], [reason]))

        # Monitor exits with an error before/just as llama-cli exits.
        controller = MonitorController(
            rss_limit_bytes=4 * 1024**3,
            b2_swap_used_mb=10.0,
            interval_seconds=0.5,
            expected_pid=123,
        )
        controller.feed(
            monitor_line(timestamp=now.strftime("%Y-%m-%dT%H:%M:%SZ")),
            now_monotonic=1.0,
            now_utc=now,
        )
        issues = controller.finalize(returncode=2, partial_buffer="", now_monotonic=2.0)
        self.assertIn("monitor_failed", issues)
        self.assertTrue(monitor_blocks_success(issues, []))

        # Monitor exits 0 but no final sample exists.
        controller = MonitorController(
            rss_limit_bytes=4 * 1024**3,
            b2_swap_used_mb=10.0,
            interval_seconds=0.5,
            expected_pid=123,
        )
        issues = controller.finalize(returncode=0, partial_buffer="", now_monotonic=2.0)
        self.assertIn("monitor_no_samples", issues)
        self.assertTrue(monitor_blocks_success(issues, []))

    def test_cleanup_confirmation_requires_all_processes(self):
        good = {"exited": True, "remaining": 0}
        bad_exit = {"exited": False, "remaining": 0}
        bad_remaining = {"exited": True, "remaining": 1}
        unknown = {"exited": True, "remaining": None}
        self.assertTrue(cleanup_is_confirmed(good, good))
        self.assertFalse(cleanup_is_confirmed(bad_exit, good))
        self.assertFalse(cleanup_is_confirmed(good, bad_remaining))
        self.assertFalse(cleanup_is_confirmed(good, unknown))
        self.assertFalse(cleanup_is_confirmed(None, good))

    def test_write_block_state_failure_creates_emergency(self):
        with tempfile.TemporaryDirectory() as tmp:
            init_state(tmp)
            diagnostics = []
            with mock.patch(
                "run_experiment.write_block_state",
                side_effect=OSError("disk full"),
            ):
                write_block_state_safely(
                    tmp,
                    boot_id="boot-1",
                    run_id="r",
                    reason="b3_not_restored",
                    diagnostics=diagnostics,
                )
            self.assertTrue(state_paths(tmp)["emergency"].is_file())
            self.assertTrue(any("write_block_state" in item for item in diagnostics))

    def test_write_result_failure_creates_emergency_result(self):
        with tempfile.TemporaryDirectory() as tmp:
            args = argparse.Namespace(out_dir=tmp, run_id="a_ctx_512")
            result = make_not_run_result(
                run_id="a_ctx_512",
                experiment_type="cli",
                stop_reason="tokenizer_unavailable",
            )
            diagnostics = []
            with mock.patch(
                "run_experiment.write_result",
                side_effect=OSError("disk full"),
            ):
                _write_result_safely(
                    args=args,
                    result=result,
                    diagnostics=diagnostics,
                )
            emergency = Path(tmp) / "a_ctx_512" / "EMERGENCY.json"
            self.assertTrue(emergency.is_file())
            self.assertTrue(any("write_result" in item for item in diagnostics))

    def test_post_run_safe_call_operations(self):
        for label, default in (
            ("read_thermal_state", ("unavailable", None)),
            ("read_time_output", ""),
            ("read_cli_log", ""),
            ("read_swap_after_stop", None),
            ("read_b3_swap", None),
            ("read_b3_pressure", "unavailable"),
        ):
            diagnostics = []
            value = safe_call(
                label,
                lambda: (_ for _ in ()).throw(OSError("boom")),
                default=default,
                diagnostics=diagnostics,
            )
            self.assertEqual(value, default)
            self.assertTrue(diagnostics)


if __name__ == "__main__":
    unittest.main()
