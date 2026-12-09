from __future__ import annotations

import tempfile
import threading
import unittest
from pathlib import Path

from config import DEFAULT_PATHS
from errors import BusyError, ConfigError, PreflightError, ProcessTimeoutError
from local_llm import (
    GenerationRequest,
    LocalLLM,
    TemporaryCLIOutputFilter,
    build_llama_command,
    parse_llama_perf,
    validate_request,
)
from preflight import PreflightReport
from process_manager import ProcessResult


class FakeManager:
    def __init__(
        self,
        *,
        stdout_chunks=(),
        stderr: str = "",
        error: BaseException | None = None,
        block: bool = False,
    ) -> None:
        self.stdout_chunks = list(stdout_chunks)
        self.stderr = stderr
        self.error = error
        self.block = block
        self.is_busy = False
        self.cancelled = False
        self.argv: list[str] | None = None
        self.timeout: float | None = None
        self.prompt_text: str | None = None
        self.started = threading.Event()
        self.release = threading.Event()

    def run(self, argv, *, timeout, on_stdout=None, on_stderr=None):
        self.argv = list(argv)
        self.timeout = timeout
        prompt_path = Path(argv[argv.index("-f") + 1])
        self.prompt_text = prompt_path.read_text(encoding="utf-8")
        self.is_busy = True
        self.started.set()
        try:
            if self.block:
                self.release.wait(timeout=5.0)
            if self.error is not None:
                raise self.error
            full = ""
            for chunk in self.stdout_chunks:
                full += chunk
                if on_stdout is not None:
                    on_stdout(chunk)
            if on_stderr is not None and self.stderr:
                on_stderr(self.stderr)
            return ProcessResult(
                returncode=0,
                stdout=full,
                stderr=self.stderr,
                wall_s=0.1,
            )
        finally:
            self.is_busy = False

    def cancel(self) -> None:
        self.cancelled = True
        self.release.set()


OK_REPORT = PreflightReport(checks=(), errors=())


class LocalLLMTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.prompt_dir = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_build_command_contract(self) -> None:
        request = GenerationRequest(prompt="hello")
        prompt_file = Path("/tmp/prompt.txt")
        command = build_llama_command(DEFAULT_PATHS, request, prompt_file)
        self.assertEqual(command[0], str(DEFAULT_PATHS.llama_cli))
        self.assertIn("-m", command)
        self.assertIn(str(DEFAULT_PATHS.model), command)
        self.assertIn("-f", command)
        self.assertIn(str(prompt_file), command)
        self.assertIn("-n", command)
        self.assertIn("--single-turn", command)
        self.assertIn("--no-display-prompt", command)
        self.assertIn("-ngl", command)
        self.assertEqual(command[command.index("-ngl") + 1], "0")
        self.assertEqual(command[command.index("--log-verbosity") + 1], "4")
        self.assertIn("--perf", command)
        self.assertIn("--show-timings", command)
        self.assertNotIn("-no-cnv", command)
        self.assertNotIn("--no-cnv", command)

    def test_parse_llama_perf_reads_counts_and_rates(self) -> None:
        text = (
            "0.00.000.123 I cmn  llama_perf_context_print: "
            "       load time =   795.07 ms\n"
            "0.00.000.456 I cmn  llama_perf_context_print: "
            "prompt eval time =   120.00 ms /    26 tokens "
            "(    4.62 ms per token,   216.67 tokens per second)\n"
            "0.00.001.789 I cmn  llama_perf_context_print: "
            "       eval time =   800.00 ms /    47 runs   "
            "(   17.02 ms per token,    58.75 tokens per second)\n"
            "0.00.001.790 I cmn  llama_perf_context_print: "
            "      total time =  1720.00 ms /    73 tokens\n"
        )
        perf = parse_llama_perf(text)
        self.assertIsNotNone(perf)
        assert perf is not None
        self.assertEqual(perf.load_ms, 795.07)
        self.assertEqual(perf.prompt_tokens, 26)
        self.assertEqual(perf.prompt_tokens_per_s, 216.67)
        self.assertEqual(perf.eval_runs, 47)
        self.assertEqual(perf.generated_tokens, 48)
        self.assertEqual(perf.eval_unit, "runs")
        self.assertEqual(perf.generation_tokens_per_s, 58.75)

    def test_parse_llama_perf_reads_server_style_timing(self) -> None:
        text = (
            "0.12.672.030 I slot print_timing: id  0 | task 0 | "
            "prompt eval time =     299.45 ms /    41 tokens "
            "(    7.30 ms per token,   136.92 tokens per second)\n"
            "0.12.672.034 I slot print_timing: id  0 | task 0 | "
            "       eval time =     553.45 ms /    32 tokens "
            "(   17.85 ms per token,    56.01 tokens per second)\n"
            "0.12.672.035 I slot print_timing: id  0 | task 0 | "
            "      total time =     852.90 ms /    73 tokens\n"
        )
        perf = parse_llama_perf(text)
        self.assertIsNotNone(perf)
        assert perf is not None
        self.assertEqual(perf.prompt_tokens, 41)
        self.assertEqual(perf.eval_runs, 32)
        self.assertEqual(perf.generated_tokens, 32)
        self.assertEqual(perf.eval_unit, "tokens")
        self.assertAlmostEqual(perf.generation_tokens_per_s, 56.01)
        self.assertIsNone(perf.load_ms)

    def test_parse_llama_perf_returns_none_without_perf_lines(self) -> None:
        self.assertIsNone(parse_llama_perf("plain diagnostic\n"))
        self.assertIsNone(parse_llama_perf(""))

    def test_validate_request_rejects_limits(self) -> None:
        cases = [
            dict(prompt=""),
            dict(prompt="x", context_size=4096),
            dict(prompt="x", max_tokens=0),
            dict(prompt="x", max_tokens=321),
            dict(prompt="x", temperature=1.5),
            dict(prompt="x", top_p=-0.1),
            dict(prompt="x", threads=5),
            dict(prompt="x", batch_size=0),
            dict(prompt="x", timeout=0),
            dict(prompt="x", timeout=181),
        ]
        for case in cases:
            with self.subTest(case=case):
                with self.assertRaises(ConfigError):
                    validate_request(GenerationRequest(**case))

    def test_temporary_filter_drops_banner_and_prompt_echo(self) -> None:
        parser = TemporaryCLIOutputFilter()
        text = (
            "\nLoading model...\n"
            "▄▄ ▄▄\n"
            "build      : b13044\n"
            "model      : qwen\n"
            "available commands:\n"
            "  /exit or Ctrl+C     stop or exit\n"
            "> What is a local model?\n"
            "A local model runs on your computer.\n"
            "It can work offline.\n"
            "\n[ Prompt: 80.0 t/s | Generation: 30.0 t/s ]\n"
            "Exiting...\n"
        )
        out = parser.feed(text) + parser.finish()
        self.assertIn("A local model runs on your computer.", out)
        self.assertIn("It can work offline.", out)
        self.assertNotIn("Loading model", out)
        self.assertNotIn("build", out)
        self.assertNotIn("> What", out)
        self.assertNotIn("Prompt:", out)
        self.assertNotIn("Exiting", out)

    def test_generate_streams_answer_and_cleans_prompt(self) -> None:
        manager = FakeManager(
            stdout_chunks=[
                "\nLoading model...\n",
                "build: b13044\n",
                "> Hello\n",
                "Answer line 1\n",
                "Answer line 2\n",
                "\n[ Prompt: 10 t/s | Generation: 20 t/s ]\n",
                "Exiting...\n",
            ]
        )
        llm = LocalLLM(
            process_manager=manager,
            preflight_report=OK_REPORT,
            prompt_dir=self.prompt_dir,
        )
        chunks: list[str] = []
        statuses: list[str] = []
        result = llm.generate(
            GenerationRequest(prompt="Hello"),
            on_text=chunks.append,
            on_status=statuses.append,
        )
        self.assertEqual(result.answer, "Answer line 1\nAnswer line 2")
        self.assertIn("Loading model...", statuses)
        self.assertIn("Streaming output...", statuses)
        self.assertIn("Answer line 1", "".join(chunks))
        self.assertEqual(manager.prompt_text, "Hello")
        self.assertEqual(manager.argv[manager.argv.index("-n") + 1], "128")
        self.assertFalse(any(self.prompt_dir.iterdir()))

    def test_generate_exposes_perf_metrics(self) -> None:
        perf_log = (
            "llama_perf_context_print:        load time =   700.00 ms\n"
            "llama_perf_context_print: prompt eval time =   100.00 ms /    12 tokens "
            "(    8.33 ms per token,   120.00 tokens per second)\n"
            "llama_perf_context_print:        eval time =   400.00 ms /    31 runs   "
            "(   12.90 ms per token,    77.50 tokens per second)\n"
            "llama_perf_context_print:       total time =   500.00 ms /    43 tokens\n"
        )
        manager = FakeManager(
            stdout_chunks=[
                "> Hello\n",
                "Short answer\n",
                "\n[ Prompt: 120.0 t/s | Generation: 77.5 t/s ]\n",
                "Exiting...\n",
            ],
            stderr=perf_log,
        )
        llm = LocalLLM(
            process_manager=manager,
            preflight_report=OK_REPORT,
            prompt_dir=self.prompt_dir,
        )
        result = llm.generate(GenerationRequest(prompt="Hello"))
        self.assertEqual(result.answer, "Short answer")
        assert result.perf is not None
        self.assertEqual(result.perf.prompt_tokens, 12)
        self.assertEqual(result.perf.generated_tokens, 32)
        self.assertAlmostEqual(result.perf.generation_tokens_per_s, 77.5)

    def test_generate_requires_preflight(self) -> None:
        llm = LocalLLM(
            process_manager=FakeManager(),
            preflight_report=None,
            prompt_dir=self.prompt_dir,
        )
        with self.assertRaises(PreflightError):
            llm.generate(GenerationRequest(prompt="hello"))

    def test_generate_cleans_prompt_on_error(self) -> None:
        manager = FakeManager(error=ProcessTimeoutError("timeout"))
        llm = LocalLLM(
            process_manager=manager,
            preflight_report=OK_REPORT,
            prompt_dir=self.prompt_dir,
        )
        with self.assertRaises(ProcessTimeoutError):
            llm.generate(GenerationRequest(prompt="hello"))
        self.assertFalse(any(self.prompt_dir.iterdir()))

    def test_second_generation_is_busy(self) -> None:
        manager = FakeManager(block=True, stdout_chunks=["ok\n"])
        llm = LocalLLM(
            process_manager=manager,
            preflight_report=OK_REPORT,
            prompt_dir=self.prompt_dir,
        )
        caught: list[BaseException] = []

        def target() -> None:
            try:
                llm.generate(GenerationRequest(prompt="first"))
            except BaseException as exc:  # noqa: BLE001
                caught.append(exc)

        thread = threading.Thread(target=target)
        thread.start()
        self.assertTrue(manager.started.wait(timeout=2.0))
        with self.assertRaises(BusyError) as busy:
            llm.generate(GenerationRequest(prompt="second"))
        self.assertEqual(str(busy.exception), "Model is busy")
        manager.release.set()
        thread.join(timeout=2.0)
        self.assertFalse(thread.is_alive())
        self.assertEqual(caught, [])


if __name__ == "__main__":
    unittest.main()
