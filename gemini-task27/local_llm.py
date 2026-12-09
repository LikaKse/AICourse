"""Local LLM orchestration: command building, prompt files, streaming parser."""

from __future__ import annotations

import re
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Protocol

from config import (
    ALLOWED_CONTEXT_SIZES,
    DEFAULT_BATCH_SIZE,
    DEFAULT_CONTEXT_SIZE,
    DEFAULT_MAX_TOKENS,
    DEFAULT_PATHS,
    DEFAULT_SEED,
    DEFAULT_TEMPERATURE,
    DEFAULT_THREADS,
    DEFAULT_TIMEOUT,
    DEFAULT_TOP_P,
    MAX_BATCH_SIZE,
    MAX_OUTPUT_TOKENS,
    MAX_PROMPT_BYTES,
    MAX_THREADS,
    MAX_TIMEOUT,
    AppPaths,
)
from errors import BusyError, ConfigError, PreflightError
from preflight import PreflightReport, run_preflight
from process_manager import ProcessManager, ProcessResult


@dataclass(frozen=True)
class GenerationRequest:
    prompt: str
    context_size: int = DEFAULT_CONTEXT_SIZE
    max_tokens: int = DEFAULT_MAX_TOKENS
    temperature: float = DEFAULT_TEMPERATURE
    top_p: float = DEFAULT_TOP_P
    seed: int = DEFAULT_SEED
    threads: int = DEFAULT_THREADS
    batch_size: int = DEFAULT_BATCH_SIZE
    timeout: float = DEFAULT_TIMEOUT


@dataclass(frozen=True)
class PerfMetrics:
    """Measured llama-cli numbers from ``llama_perf_context_print`` logs.

    llama-cli b13044 reports INFO-level perf lines only when the verbosity
    threshold is raised; the command builder therefore passes
    ``--log-verbosity 4`` (INFO maps to trace level in this build).
    """

    load_ms: float | None = None
    prompt_tokens: int | None = None
    prompt_eval_ms: float | None = None
    prompt_tokens_per_s: float | None = None
    eval_runs: int | None = None
    eval_ms: float | None = None
    generation_tokens_per_s: float | None = None
    eval_unit: str | None = None

    @property
    def generated_tokens(self) -> int | None:
        if self.eval_runs is None:
            return None
        # Standalone ``llama_perf_context_print`` reports single-token decode
        # "runs": the first token is sampled during prompt evaluation, so one
        # further token has not been decoded yet.  The in-process server used
        # by b13044's CLI reports final generated "tokens" directly.
        if self.eval_unit is not None and self.eval_unit.startswith("token"):
            return self.eval_runs
        return self.eval_runs + 1


@dataclass(frozen=True)
class GenerationResult:
    answer: str
    returncode: int
    wall_s: float
    stdout: str
    stderr: str
    parser_name: str
    timed_out: bool = False
    cancelled: bool = False
    perf: PerfMetrics | None = None


class StreamParser(Protocol):
    """Interface for a future llama-cli output parser (M2)."""

    def feed(self, text: str) -> str:
        ...

    def finish(self) -> str:
        ...


class TemporaryCLIOutputFilter:
    """Temporary M1 line filter.

    This is intentionally heuristic and will be replaced in M2 after a
    controlled experiment with llama-cli output modes.  It suppresses the
    known banner/service lines and starts streaming after the ``> prompt``
    echo.  It is not a final parser.
    """

    _SERVICE_PREFIXES = (
        "loading model",
        "build",
        "model ",
        "ftype",
        "modalities",
        "available commands",
        "[ prompt:",
        "exiting...",
    )
    _BANNER_CHARS = set("▄█▀▀")

    def __init__(self) -> None:
        self._buffer = ""
        self._prompt_seen = False
        self._answer_started = False
        self._finished = False

    def _is_service(self, line: str) -> bool:
        stripped = line.strip()
        if not stripped:
            return False
        lower = stripped.lower()
        if lower.startswith("[ prompt:") or lower == "exiting...":
            return True
        for prefix in self._SERVICE_PREFIXES:
            if lower.startswith(prefix):
                return True
        if stripped.startswith("/") and len(stripped) > 1:
            return True
        if any(char in self._BANNER_CHARS for char in stripped):
            return True
        return False

    def _process_line(self, line: str) -> str | None:
        if self._finished:
            return None
        stripped = line.strip()
        if not self._prompt_seen:
            if line.startswith("> ") or line.lstrip().startswith("> "):
                self._prompt_seen = True
            return None
        if not self._answer_started:
            if not stripped:
                return None
            if self._is_service(line):
                return None
            self._answer_started = True
            return line
        if stripped.startswith("[ Prompt:") or stripped == "Exiting...":
            self._finished = True
            return None
        return line

    def feed(self, text: str) -> str:
        self._buffer += text
        output: list[str] = []
        while "\n" in self._buffer:
            line, self._buffer = self._buffer.split("\n", 1)
            parsed = self._process_line(line)
            if parsed is not None:
                output.append(parsed)
        return "\n".join(output) + ("\n" if output else "")

    def finish(self) -> str:
        if self._buffer:
            parsed = self._process_line(self._buffer)
            self._buffer = ""
            if parsed is not None:
                return parsed
        return ""


def validate_request(request: GenerationRequest) -> None:
    if not isinstance(request.prompt, str) or not request.prompt.strip():
        raise ConfigError("prompt must be a non-empty string")
    if len(request.prompt.encode("utf-8")) > MAX_PROMPT_BYTES:
        raise ConfigError(f"prompt exceeds {MAX_PROMPT_BYTES} bytes")
    if request.context_size not in ALLOWED_CONTEXT_SIZES:
        raise ConfigError(
            "context-size must be one of "
            + ", ".join(str(size) for size in ALLOWED_CONTEXT_SIZES)
        )
    if not 1 <= request.max_tokens <= MAX_OUTPUT_TOKENS:
        raise ConfigError(f"max-tokens must be between 1 and {MAX_OUTPUT_TOKENS}")
    if not 0.0 <= request.temperature <= 1.0:
        raise ConfigError("temperature must be between 0.0 and 1.0")
    if not 0.0 <= request.top_p <= 1.0:
        raise ConfigError("top-p must be between 0.0 and 1.0")
    if not isinstance(request.seed, int):
        raise ConfigError("seed must be an integer")
    if not 1 <= request.threads <= MAX_THREADS:
        raise ConfigError(f"threads must be between 1 and {MAX_THREADS}")
    if not 1 <= request.batch_size <= MAX_BATCH_SIZE:
        raise ConfigError(f"batch-size must be between 1 and {MAX_BATCH_SIZE}")
    if not 1.0 <= request.timeout <= MAX_TIMEOUT:
        raise ConfigError(f"timeout must be between 1 and {MAX_TIMEOUT}")


_LOAD_RE = re.compile(r"load time\s*=\s*([0-9.]+)\s*ms")
_PROMPT_RE = re.compile(
    r"prompt eval time\s*=\s*([0-9.]+)\s*ms\s*/\s*(\d+)\s*tokens"
    r"(?:\s*\(\s*([0-9.]+)\s*ms per token,\s*([0-9.]+)\s*tokens per second\s*\))?"
)
_EVAL_RE = re.compile(
    r"(?<!prompt )eval time\s*=\s*([0-9.]+)\s*ms\s*/\s*(\d+)\s*(runs?|tokens?)"
    r"(?:\s*\(\s*([0-9.]+)\s*ms per token,\s*([0-9.]+)\s*tokens per second\s*\))?"
)
_PERF_MARKERS = ("llama_perf_context_print", "print_timing")


def parse_llama_perf(text: str) -> PerfMetrics | None:
    """Parse llama-cli timing lines from captured stderr.

    b13044's ``llama-cli`` runs an in-process ``llama-server`` and logs
    ``slot print_timing`` lines; older/standalone builds log
    ``llama_perf_context_print``.  Both carry the same prompt/eval numbers.
    Returns ``None`` when the log contains no timing summary.
    """

    lines = [
        line
        for line in text.splitlines()
        if any(marker in line for marker in _PERF_MARKERS)
    ]
    if not lines:
        return None
    blob = "\n".join(lines)
    load = _LOAD_RE.search(blob)
    prompt = _PROMPT_RE.search(blob)
    evaluation = _EVAL_RE.search(blob)
    if not (load or prompt or evaluation):
        return None
    return PerfMetrics(
        load_ms=float(load.group(1)) if load else None,
        prompt_tokens=int(prompt.group(2)) if prompt else None,
        prompt_eval_ms=float(prompt.group(1)) if prompt else None,
        prompt_tokens_per_s=(
            float(prompt.group(4)) if prompt and prompt.group(4) else None
        ),
        eval_runs=int(evaluation.group(2)) if evaluation else None,
        eval_ms=float(evaluation.group(1)) if evaluation else None,
        generation_tokens_per_s=(
            float(evaluation.group(5))
            if evaluation and evaluation.group(5)
            else None
        ),
        eval_unit=evaluation.group(3) if evaluation else None,
    )


def build_llama_command(
    paths: AppPaths,
    request: GenerationRequest,
    prompt_file: str | Path,
) -> list[str]:
    return [
        str(paths.llama_cli),
        "-m",
        str(paths.model),
        "-f",
        str(prompt_file),
        "-n",
        str(request.max_tokens),
        "-c",
        str(request.context_size),
        "-t",
        str(request.threads),
        "-b",
        str(request.batch_size),
        "--seed",
        str(request.seed),
        "--temp",
        str(request.temperature),
        "--top-p",
        str(request.top_p),
        # llama-cli b13044 defaults to error-level logs, which hides the
        # INFO-level llama_perf_context_print summary.  In this build INFO
        # maps to verbosity 4 (trace); debug (5) stays disabled.
        "--log-verbosity",
        "4",
        "--no-display-prompt",
        "--single-turn",
        "--perf",
        "--show-timings",
        "-ngl",
        "0",
    ]


class LocalLLM:
    def __init__(
        self,
        *,
        paths: AppPaths = DEFAULT_PATHS,
        process_manager: ProcessManager | None = None,
        preflight_report: PreflightReport | None = None,
        prompt_dir: str | Path | None = None,
        parser_factory: Callable[[], StreamParser] = TemporaryCLIOutputFilter,
    ) -> None:
        self.paths = paths
        self.process_manager = process_manager or ProcessManager()
        self._preflight_report = preflight_report
        self.prompt_dir = (
            Path(prompt_dir)
            if prompt_dir is not None
            else Path(__file__).resolve().parent / "tmp"
        )
        self.parser_factory = parser_factory
        self._run_lock = threading.Lock()

    @property
    def is_busy(self) -> bool:
        return self._run_lock.locked() or self.process_manager.is_busy

    def preflight(self, *, require_tokenizer: bool = False) -> PreflightReport:
        report = run_preflight(
            self.paths, require_tokenizer=require_tokenizer
        )
        self._preflight_report = report
        return report

    def require_preflight(self) -> None:
        if self._preflight_report is None:
            raise PreflightError("preflight has not been run")
        if not self._preflight_report.ok:
            raise PreflightError("; ".join(self._preflight_report.errors))

    def cancel(self) -> None:
        self.process_manager.cancel()

    def _write_prompt(self, prompt: str) -> Path:
        self.prompt_dir.mkdir(parents=True, exist_ok=True)
        handle = tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=self.prompt_dir,
            prefix="prompt-",
            suffix=".txt",
            delete=False,
        )
        try:
            handle.write(prompt)
            handle.flush()
        finally:
            handle.close()
        return Path(handle.name)

    def generate(
        self,
        request: GenerationRequest,
        *,
        on_text: Callable[[str], None] | None = None,
        on_status: Callable[[str], None] | None = None,
        on_stderr: Callable[[str], None] | None = None,
    ) -> GenerationResult:
        validate_request(request)
        if not self._run_lock.acquire(blocking=False):
            raise BusyError("Model is busy")
        try:
            self.require_preflight()
            prompt_path = self._write_prompt(request.prompt)
            parser = self.parser_factory()
            chunks: list[str] = []
            output_started = False

            def _on_stdout(text: str) -> None:
                nonlocal output_started
                if not output_started:
                    output_started = True
                    if on_status is not None:
                        on_status("Streaming output...")
                parsed = parser.feed(text)
                if parsed:
                    chunks.append(parsed)
                    if on_text is not None:
                        on_text(parsed)

            try:
                command = build_llama_command(self.paths, request, prompt_path)
                if on_status is not None:
                    on_status("Loading model...")
                result: ProcessResult = self.process_manager.run(
                    command,
                    timeout=request.timeout,
                    on_stdout=_on_stdout,
                    on_stderr=on_stderr,
                )
            finally:
                prompt_path.unlink(missing_ok=True)

            tail = parser.finish()
            if tail:
                chunks.append(tail)
                if on_text is not None:
                    on_text(tail)
            answer = "".join(chunks).strip()
            return GenerationResult(
                answer=answer,
                returncode=result.returncode,
                wall_s=result.wall_s,
                stdout=result.stdout,
                stderr=result.stderr,
                parser_name=type(parser).__name__,
                timed_out=result.timed_out,
                cancelled=result.cancelled,
                perf=parse_llama_perf(result.stderr),
            )
        finally:
            self._run_lock.release()
