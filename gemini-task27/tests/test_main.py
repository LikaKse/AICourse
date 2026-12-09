from __future__ import annotations

import argparse
import contextlib
import io
import tempfile
import threading
import time
import unittest
from pathlib import Path

from errors import (
    BusyError,
    ConfigError,
    NonZeroExitError,
    ProcessCancelledError,
    ProcessError,
    ProcessTimeoutError,
)
from local_llm import GenerationResult, PerfMetrics
from main import (
    GenerationSession,
    build_parser,
    format_metrics,
    make_sigterm_handler,
    read_prompt,
    run_cli,
    stderr_diagnostics,
)
from preflight import PreflightReport

OK_REPORT = PreflightReport(checks=(), errors=())
FAIL_REPORT = PreflightReport(checks=(), errors=("model missing",))


def make_result(
    answer: str = "answer",
    *,
    perf: PerfMetrics | None = None,
    stderr: str = "",
) -> GenerationResult:
    return GenerationResult(
        answer=answer,
        returncode=0,
        wall_s=0.1,
        stdout=answer,
        stderr=stderr,
        parser_name="Fake",
        perf=perf,
    )


class FakeLLM:
    def __init__(self, *, report=OK_REPORT, behavior=None) -> None:
        self.report = report
        self.behavior = behavior
        self.requests = []
        self.cancelled = False
        self.require_tokenizer = None

    def preflight(self, *, require_tokenizer=False):
        self.require_tokenizer = require_tokenizer
        return self.report

    def generate(self, request, *, on_text=None, on_status=None):
        self.requests.append(request)
        if on_status is not None:
            on_status("Loading model...")
        if self.behavior is not None:
            return self.behavior(request, on_text)
        if on_text is not None:
            on_text("fake answer")
        return GenerationResult(
            answer="fake answer",
            returncode=0,
            wall_s=0.1,
            stdout="fake answer",
            stderr="",
            parser_name="Fake",
        )

    def cancel(self) -> None:
        self.cancelled = True


class MainTest(unittest.TestCase):
    def test_parser_defaults(self) -> None:
        args = build_parser().parse_args([])
        self.assertEqual(args.context_size, 2048)
        self.assertEqual(args.max_tokens, 128)
        self.assertEqual(args.threads, 4)
        self.assertFalse(args.allow_model_run)

    def test_parser_rejects_unsupported_context(self) -> None:
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                build_parser().parse_args(["--context-size", "4096"])

    def test_read_prompt_from_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "prompt.txt"
            path.write_text("hello", encoding="utf-8")
            args = argparse.Namespace(prompt=None, prompt_file=str(path))
            self.assertEqual(read_prompt(args), "hello")

    def test_read_prompt_rejects_both_sources(self) -> None:
        args = argparse.Namespace(prompt="a", prompt_file="b")
        with self.assertRaises(ConfigError):
            read_prompt(args)

    def test_read_prompt_rejects_invalid_utf8(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "prompt.txt"
            path.write_bytes(b"\xff")
            args = argparse.Namespace(prompt=None, prompt_file=str(path))
            with self.assertRaises(ConfigError):
                read_prompt(args)

    def test_dry_run_does_not_generate(self) -> None:
        fake = FakeLLM()
        out = io.StringIO()
        err = io.StringIO()
        code = run_cli([], llm_factory=lambda: fake, output=out, error_output=err)
        self.assertEqual(code, 0)
        self.assertEqual(fake.requests, [])
        self.assertIn("Dry run", out.getvalue())

    def test_preflight_only_does_not_generate(self) -> None:
        fake = FakeLLM()
        out = io.StringIO()
        err = io.StringIO()
        code = run_cli(
            ["--preflight-only"],
            llm_factory=lambda: fake,
            output=out,
            error_output=err,
        )
        self.assertEqual(code, 0)
        self.assertEqual(fake.requests, [])

    def test_preflight_failure_blocks(self) -> None:
        fake = FakeLLM(report=FAIL_REPORT)
        out = io.StringIO()
        err = io.StringIO()
        code = run_cli(
            ["--allow-model-run", "hello"],
            llm_factory=lambda: fake,
            output=out,
            error_output=err,
        )
        self.assertEqual(code, 3)
        self.assertEqual(fake.requests, [])

    def test_one_shot_generation(self) -> None:
        fake = FakeLLM()
        out = io.StringIO()
        err = io.StringIO()
        code = run_cli(
            ["--allow-model-run", "hello"],
            llm_factory=lambda: fake,
            output=out,
            error_output=err,
        )
        self.assertEqual(code, 0)
        self.assertEqual(len(fake.requests), 1)
        self.assertEqual(fake.requests[0].prompt, "hello")
        self.assertIn("fake answer", out.getvalue())
        self.assertIn("[model] Loading model...", out.getvalue())

    def test_metrics_line_is_printed(self) -> None:
        perf = PerfMetrics(
            load_ms=700.0,
            prompt_tokens=12,
            prompt_tokens_per_s=120.0,
            eval_runs=31,
            generation_tokens_per_s=77.5,
        )

        def behavior(_request, _on_text):
            return make_result("answer", perf=perf)

        fake = FakeLLM(behavior=behavior)
        out = io.StringIO()
        code = run_cli(
            ["--allow-model-run", "hello"],
            llm_factory=lambda: fake,
            output=out,
            error_output=io.StringIO(),
        )
        self.assertEqual(code, 0)
        self.assertIn(
            "[metrics] prompt_tokens=12 generated_tokens=32 "
            "prompt=120.0 t/s generation=77.5 t/s load=0.70s",
            out.getvalue(),
        )

    def test_only_warning_and_error_stderr_lines_are_shown(self) -> None:
        def behavior(_request, _on_text):
            return make_result(
                "answer",
                stderr=(
                    "0.00.001.000 I cmn noisy info line\n"
                    "0.00.002.000 W load: useful warning\n"
                    "0.00.003.000 E srv: useful error\n"
                ),
            )

        fake = FakeLLM(behavior=behavior)
        out = io.StringIO()
        err = io.StringIO()
        code = run_cli(
            ["--allow-model-run", "hello"],
            llm_factory=lambda: fake,
            output=out,
            error_output=err,
        )
        self.assertEqual(code, 0)
        self.assertNotIn("noisy info line", err.getvalue())
        self.assertIn("useful warning", err.getvalue())
        self.assertIn("useful error", err.getvalue())

    def test_format_metrics_skips_missing_values(self) -> None:
        self.assertEqual(format_metrics(PerfMetrics()), "")
        self.assertEqual(
            format_metrics(PerfMetrics(prompt_tokens=3)),
            "prompt_tokens=3",
        )

    def test_stderr_diagnostics_is_bounded(self) -> None:
        stderr = "\n".join(f"0.00.000.00{i} W warning {i}" for i in range(10))
        lines = stderr_diagnostics(stderr)
        self.assertEqual(lines, [f"0.00.000.00{i} W warning {i}" for i in range(5, 10)])

    def test_busy_is_reported(self) -> None:
        def behavior(_request, _on_text):
            raise BusyError()

        fake = FakeLLM(behavior=behavior)
        out = io.StringIO()
        err = io.StringIO()
        code = run_cli(
            ["--allow-model-run", "hello"],
            llm_factory=lambda: fake,
            output=out,
            error_output=err,
        )
        self.assertEqual(code, 7)
        self.assertIn("Model is busy", err.getvalue())

    def test_timeout_is_reported(self) -> None:
        def behavior(_request, _on_text):
            raise ProcessTimeoutError("too slow")

        fake = FakeLLM(behavior=behavior)
        out = io.StringIO()
        err = io.StringIO()
        code = run_cli(
            ["--allow-model-run", "hello"],
            llm_factory=lambda: fake,
            output=out,
            error_output=err,
        )
        self.assertEqual(code, 5)
        self.assertIn("too slow", err.getvalue())

    def test_nonzero_exit_is_reported(self) -> None:
        def behavior(_request, _on_text):
            raise NonZeroExitError(7, "bad")

        fake = FakeLLM(behavior=behavior)
        out = io.StringIO()
        err = io.StringIO()
        code = run_cli(
            ["--allow-model-run", "hello"],
            llm_factory=lambda: fake,
            output=out,
            error_output=err,
        )
        self.assertEqual(code, 4)
        self.assertIn("bad", err.getvalue())

    def test_process_error_is_reported(self) -> None:
        def behavior(_request, _on_text):
            raise ProcessError("server broke")

        fake = FakeLLM(behavior=behavior)
        out = io.StringIO()
        err = io.StringIO()
        code = run_cli(
            ["--allow-model-run", "hello"],
            llm_factory=lambda: fake,
            output=out,
            error_output=err,
        )
        self.assertEqual(code, 4)
        self.assertIn("[process-error] server broke", err.getvalue())

    def test_one_shot_streams_chunks_in_order(self) -> None:
        def behavior(_request, on_text):
            on_text("first ")
            on_text("second")
            return make_result("first second")

        fake = FakeLLM(behavior=behavior)
        out = io.StringIO()
        code = run_cli(
            ["--allow-model-run", "hello"],
            llm_factory=lambda: fake,
            output=out,
            error_output=io.StringIO(),
        )
        self.assertEqual(code, 0)
        self.assertIn("first second", out.getvalue())

    def test_require_tokenizer_flag_is_forwarded(self) -> None:
        fake = FakeLLM()
        code = run_cli(
            ["--preflight-only", "--require-tokenizer"],
            llm_factory=lambda: fake,
            output=io.StringIO(),
            error_output=io.StringIO(),
        )
        self.assertEqual(code, 0)
        self.assertTrue(fake.require_tokenizer)

        fake_default = FakeLLM()
        code = run_cli(
            ["--preflight-only"],
            llm_factory=lambda: fake_default,
            output=io.StringIO(),
            error_output=io.StringIO(),
        )
        self.assertEqual(code, 0)
        self.assertFalse(fake_default.require_tokenizer)

    def test_interactive_busy_then_completion_accepts_next(self) -> None:
        started = threading.Event()
        release = threading.Event()
        finished = threading.Event()
        calls: list[str] = []

        def behavior(request, on_text):
            calls.append(request.prompt)
            if request.prompt == "first":
                started.set()
                release.wait(2.0)
                if on_text is not None:
                    on_text("first answer")
                finished.set()
                return make_result("first answer")
            if on_text is not None:
                on_text("second answer")
            return make_result("second answer")

        fake = FakeLLM(behavior=behavior)
        out = io.StringIO()
        err = io.StringIO()
        values = iter(["first", "second", "third", "/exit"])

        def input_fn(_prompt):
            value = next(values)
            if value == "second":
                self.assertTrue(started.wait(2.0))
            elif value == "third":
                release.set()
                self.assertTrue(finished.wait(2.0))
                time.sleep(0.2)
            return value

        code = run_cli(
            ["--allow-model-run"],
            llm_factory=lambda: fake,
            output=out,
            error_output=err,
            input_fn=input_fn,
        )
        self.assertEqual(code, 0)
        self.assertEqual(calls, ["first", "third"])
        self.assertIn("first answer", out.getvalue())
        self.assertIn("second answer", out.getvalue())
        self.assertIn("Model is busy", err.getvalue())

    def test_interactive_cancel_then_accepts_next(self) -> None:
        started = threading.Event()
        release = threading.Event()
        cancelled = threading.Event()
        calls: list[str] = []

        def behavior(request, on_text):
            calls.append(request.prompt)
            if request.prompt == "first":
                started.set()
                release.wait(2.0)
                if cancelled.is_set():
                    raise ProcessCancelledError("cancelled")
                if on_text is not None:
                    on_text("first answer")
                return make_result("first answer")
            if on_text is not None:
                on_text("second answer")
            return make_result("second answer")

        fake = FakeLLM(behavior=behavior)

        def cancel() -> None:
            fake.cancelled = True
            cancelled.set()
            release.set()

        fake.cancel = cancel  # type: ignore[method-assign]
        out = io.StringIO()
        err = io.StringIO()
        state = {"n": 0}

        def input_fn(_prompt):
            state["n"] += 1
            if state["n"] == 1:
                return "first"
            if state["n"] == 2:
                self.assertTrue(started.wait(2.0))
                raise KeyboardInterrupt
            if state["n"] == 3:
                return "second"
            return "/exit"

        code = run_cli(
            ["--allow-model-run"],
            llm_factory=lambda: fake,
            output=out,
            error_output=err,
            input_fn=input_fn,
        )
        self.assertEqual(code, 0)
        self.assertTrue(fake.cancelled)
        self.assertEqual(calls, ["first", "second"])
        self.assertEqual(err.getvalue().count("[cancelled]"), 1)
        self.assertIn("second answer", out.getvalue())

    def test_interactive_eof_exits_cleanly(self) -> None:
        def input_fn(_prompt):
            raise EOFError

        out = io.StringIO()
        code = run_cli(
            ["--allow-model-run"],
            llm_factory=lambda: FakeLLM(),
            output=out,
            error_output=io.StringIO(),
            input_fn=input_fn,
        )
        self.assertEqual(code, 0)
        self.assertIn("Interactive mode.", out.getvalue())

    def test_worker_crash_does_not_deadlock(self) -> None:
        crashed = threading.Event()
        calls: list[str] = []

        def behavior(request, on_text):
            calls.append(request.prompt)
            if request.prompt == "crash":
                crashed.set()
                raise RuntimeError("boom")
            if on_text is not None:
                on_text("second answer")
            return make_result("second answer")

        fake = FakeLLM(behavior=behavior)
        out = io.StringIO()
        err = io.StringIO()
        values = iter(["crash", "second", "/exit"])

        def input_fn(_prompt):
            value = next(values)
            if value == "second":
                self.assertTrue(crashed.wait(2.0))
                time.sleep(0.2)
            return value

        code = run_cli(
            ["--allow-model-run"],
            llm_factory=lambda: fake,
            output=out,
            error_output=err,
            input_fn=input_fn,
        )
        self.assertEqual(code, 0)
        self.assertEqual(calls, ["crash", "second"])
        self.assertIn("[worker-error] RuntimeError: boom", err.getvalue())
        self.assertIn("second answer", out.getvalue())

    def test_sigterm_handler_cancels_active_worker(self) -> None:
        started = threading.Event()
        release = threading.Event()

        def behavior(_request, _on_text):
            started.set()
            release.wait(2.0)
            return make_result("done")

        fake = FakeLLM(behavior=behavior)
        fake.cancel = lambda: (setattr(fake, "cancelled", True), release.set())  # type: ignore[method-assign]
        args = build_parser().parse_args(["--allow-model-run"])
        session = GenerationSession(
            fake,
            args,
            output=io.StringIO(),
            error_output=io.StringIO(),
        )
        self.assertTrue(session.submit("first"))
        self.assertTrue(started.wait(2.0))
        handler = make_sigterm_handler(fake)
        with self.assertRaises(SystemExit) as caught:
            handler(15, None)
        self.assertEqual(caught.exception.code, 143)
        self.assertTrue(fake.cancelled)
        session.cancel_and_wait()
        self.assertFalse(session.is_busy)

    def test_sigterm_handler_cancels_and_exits(self) -> None:
        fake = FakeLLM()
        handler = make_sigterm_handler(fake)
        with self.assertRaises(SystemExit) as caught:
            handler(15, None)
        self.assertEqual(caught.exception.code, 143)
        self.assertTrue(fake.cancelled)


if __name__ == "__main__":
    unittest.main()
