#!/usr/bin/env python3
"""Day 27 M1 CLI skeleton.

The CLI is intentionally conservative: actual model execution requires the
explicit ``--allow-model-run`` flag.  Without it the program performs only the
read-only preflight and exits.
"""

from __future__ import annotations

import argparse
import re
import signal
import sys
import threading
import time
from pathlib import Path
from typing import Callable, TextIO

from config import (
    ALLOWED_CONTEXT_SIZES,
    DEFAULT_BATCH_SIZE,
    DEFAULT_CONTEXT_SIZE,
    DEFAULT_MAX_TOKENS,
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
)
from errors import (
    BusyError,
    ConfigError,
    NonZeroExitError,
    OutputDecodeError,
    OutputLimitError,
    PreflightError,
    ProcessCancelledError,
    ProcessError,
    ProcessTimeoutError,
)
from local_llm import GenerationRequest, LocalLLM, PerfMetrics
from preflight import PreflightReport
from server_llm import ServerLLM


_LOG_LEVEL_RE = re.compile(r"(?:^|\s)[WE]\s")


def format_metrics(perf: PerfMetrics) -> str:
    parts: list[str] = []
    if perf.prompt_tokens is not None:
        parts.append(f"prompt_tokens={perf.prompt_tokens}")
    generated = perf.generated_tokens
    if generated is not None:
        parts.append(f"generated_tokens={generated}")
    if perf.prompt_tokens_per_s is not None:
        parts.append(f"prompt={perf.prompt_tokens_per_s:.1f} t/s")
    if perf.generation_tokens_per_s is not None:
        parts.append(f"generation={perf.generation_tokens_per_s:.1f} t/s")
    if perf.load_ms is not None:
        parts.append(f"load={perf.load_ms / 1000:.2f}s")
    return " ".join(parts)


def stderr_diagnostics(stderr: str, *, limit: int = 5) -> list[str]:
    """Return only warning/error log lines so INFO logs stay out of the UI."""

    lines = [
        line.rstrip()
        for line in stderr.splitlines()
        if _LOG_LEVEL_RE.search(line)
    ]
    return lines[-limit:]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="task27",
        description="Day 27 local Qwen2.5-0.5B CLI (M1 offline skeleton)",
    )
    parser.add_argument("prompt", nargs="?", help="one-shot prompt")
    parser.add_argument("--prompt-file", help="read the prompt from a UTF-8 file")
    parser.add_argument(
        "--allow-model-run",
        action="store_true",
        help="required for actual llama-cli execution",
    )
    parser.add_argument(
        "--preflight-only",
        action="store_true",
        help="check model/runtime artifacts and exit",
    )
    parser.add_argument(
        "--require-tokenizer",
        action="store_true",
        help="make llama-tokenize preflight mandatory (cli backend only)",
    )
    parser.add_argument(
        "--backend",
        choices=("cli", "server"),
        default="cli",
        help=(
            "cli: run llama-cli as a child process; "
            "server: use an already running llama-server (default: cli)"
        ),
    )
    parser.add_argument(
        "--server-url",
        default="http://127.0.0.1:8080",
        help="llama-server base URL for --backend server",
    )
    parser.add_argument(
        "--context-size",
        type=int,
        default=DEFAULT_CONTEXT_SIZE,
        choices=ALLOWED_CONTEXT_SIZES,
    )
    parser.add_argument(
        "--max-tokens",
        type=int,
        default=DEFAULT_MAX_TOKENS,
        choices=range(1, MAX_OUTPUT_TOKENS + 1),
        metavar=f"1..{MAX_OUTPUT_TOKENS}",
    )
    parser.add_argument(
        "--temperature", type=float, default=DEFAULT_TEMPERATURE
    )
    parser.add_argument("--top-p", type=float, default=DEFAULT_TOP_P)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument(
        "--threads",
        type=int,
        default=DEFAULT_THREADS,
        choices=range(1, MAX_THREADS + 1),
        metavar=f"1..{MAX_THREADS}",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=DEFAULT_BATCH_SIZE,
        choices=range(1, MAX_BATCH_SIZE + 1),
        metavar=f"1..{MAX_BATCH_SIZE}",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_TIMEOUT,
        help=f"wall-clock timeout, max {MAX_TIMEOUT:g}s",
    )
    return parser


def read_prompt(args: argparse.Namespace) -> str | None:
    if args.prompt is not None and args.prompt_file is not None:
        raise ConfigError("use either a positional prompt or --prompt-file")
    if args.prompt_file is not None:
        path = Path(args.prompt_file)
        try:
            raw = path.read_bytes()
        except OSError as exc:
            raise ConfigError(f"cannot read prompt file: {exc}") from exc
        if len(raw) > MAX_PROMPT_BYTES:
            raise ConfigError(f"prompt file exceeds {MAX_PROMPT_BYTES} bytes")
        try:
            prompt = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ConfigError(f"prompt file is not valid UTF-8: {exc}") from exc
        if not prompt.strip():
            raise ConfigError("prompt file is empty")
        return prompt
    if args.prompt is not None:
        if not args.prompt.strip():
            raise ConfigError("prompt is empty")
        return args.prompt
    return None


def request_from_args(args: argparse.Namespace, prompt: str) -> GenerationRequest:
    return GenerationRequest(
        prompt=prompt,
        context_size=args.context_size,
        max_tokens=args.max_tokens,
        temperature=args.temperature,
        top_p=args.top_p,
        seed=args.seed,
        threads=args.threads,
        batch_size=args.batch_size,
        timeout=args.timeout,
    )


def print_report(
    report: PreflightReport,
    *,
    output: TextIO = sys.stdout,
) -> None:
    for line in report.status_lines():
        print(line, file=output, flush=True)


def print_generation(
    llm: LocalLLM,
    request: GenerationRequest,
    *,
    output: TextIO = sys.stdout,
    error_output: TextIO = sys.stderr,
) -> int:
    def status(message: str) -> None:
        print(f"[model] {message}", file=output, flush=True)

    def on_text(text: str) -> None:
        print(text, end="", file=output, flush=True)

    try:
        result = llm.generate(request, on_text=on_text, on_status=status)
    except BusyError:
        print("Model is busy", file=error_output, flush=True)
        return 7
    except ProcessTimeoutError as exc:
        print(f"[timeout] {exc}", file=error_output, flush=True)
        return 5
    except ProcessCancelledError:
        print("\n[cancelled]", file=error_output, flush=True)
        return 130
    except OutputLimitError as exc:
        print(f"[output-limit] {exc}", file=error_output, flush=True)
        return 4
    except OutputDecodeError as exc:
        print(f"[decode-error] {exc}", file=error_output, flush=True)
        return 4
    except NonZeroExitError as exc:
        print(f"[llama-cli] {exc}", file=error_output, flush=True)
        return 4
    except ProcessError as exc:
        print(f"[process-error] {exc}", file=error_output, flush=True)
        return 4
    except ConfigError as exc:
        print(f"[config-error] {exc}", file=error_output, flush=True)
        return 2
    except PreflightError as exc:
        print(f"[preflight-error] {exc}", file=error_output, flush=True)
        return 3
    except KeyboardInterrupt:
        llm.cancel()
        print("\n[cancelled]", file=error_output, flush=True)
        return 130

    print(f"\n[done] wall={result.wall_s:.2f}s exit={result.returncode}", file=output)
    if result.perf is not None:
        metrics = format_metrics(result.perf)
        if metrics:
            print(f"[metrics] {metrics}", file=output, flush=True)
    for line in stderr_diagnostics(result.stderr):
        print(f"[stderr] {line}", file=error_output, flush=True)
    return 0


class LockedTextIO:
    """Serialize writes from the interactive loop and the generator worker."""

    def __init__(self, stream: TextIO, lock: threading.Lock) -> None:
        self._stream = stream
        self._lock = lock

    def write(self, data: str) -> int:
        with self._lock:
            return self._stream.write(data)

    def flush(self) -> None:
        with self._lock:
            self._stream.flush()


class GenerationSession:
    """Exactly one active generation worker; new requests are rejected."""

    def __init__(
        self,
        llm: LocalLLM,
        args: argparse.Namespace,
        *,
        output: TextIO,
        error_output: TextIO,
    ) -> None:
        self.llm = llm
        self.args = args
        self.output = output
        self.error_output = error_output
        self._state_lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._worker_error: BaseException | None = None

    @property
    def is_busy(self) -> bool:
        with self._state_lock:
            return self._thread is not None and self._thread.is_alive()

    @property
    def worker_error(self) -> BaseException | None:
        with self._state_lock:
            return self._worker_error

    def submit(self, prompt: str) -> bool:
        with self._state_lock:
            if self._thread is not None and self._thread.is_alive():
                return False
            request = request_from_args(self.args, prompt)
            thread = threading.Thread(
                target=self._run,
                args=(request,),
                name="task27-generator",
                daemon=True,
            )
            self._thread = thread
            self._worker_error = None
            try:
                thread.start()
            except BaseException:
                self._thread = None
                raise
            return True

    def _run(self, request: GenerationRequest) -> None:
        try:
            code = print_generation(
                self.llm,
                request,
                output=self.output,
                error_output=self.error_output,
            )
            if code not in (0, 130):
                print(
                    "[error] request failed; ready for a new prompt",
                    file=self.error_output,
                    flush=True,
                )
        except BaseException as exc:  # noqa: BLE001 - keep worker contained
            with self._state_lock:
                self._worker_error = exc
            print(
                f"[worker-error] {type(exc).__name__}: {exc}",
                file=self.error_output,
                flush=True,
            )

    def cancel_and_wait(self, timeout: float = 5.0) -> None:
        self.llm.cancel()
        with self._state_lock:
            thread = self._thread
        if thread is None:
            return
        deadline = time.monotonic() + timeout
        while thread.is_alive() and time.monotonic() < deadline:
            try:
                thread.join(timeout=min(0.2, max(0.0, deadline - time.monotonic())))
            except KeyboardInterrupt:
                self.llm.cancel()

    def wait(self, timeout: float | None = None) -> None:
        with self._state_lock:
            thread = self._thread
        if thread is not None:
            thread.join(timeout=timeout)


def interactive_loop(
    llm: LocalLLM,
    args: argparse.Namespace,
    *,
    output: TextIO = sys.stdout,
    error_output: TextIO = sys.stderr,
    input_fn: Callable[[str], str] = input,
) -> int:
    lock = threading.Lock()
    locked_output = LockedTextIO(output, lock)
    locked_error = LockedTextIO(error_output, lock)
    session = GenerationSession(
        llm, args, output=locked_output, error_output=locked_error
    )
    print(
        "Interactive mode. Commands: /exit, /quit. Ctrl+C cancels generation.",
        file=locked_output,
        flush=True,
    )
    try:
        while True:
            locked_output.write("> ")
            locked_output.flush()
            try:
                line = input_fn("")
            except EOFError:
                print("", file=locked_output, flush=True)
                return 0
            except KeyboardInterrupt:
                if session.is_busy:
                    # The worker reports "[cancelled]" when its generate call
                    # returns, so do not print a second copy here.
                    session.cancel_and_wait()
                    continue
                print("\nExiting.", file=locked_output, flush=True)
                return 0
            prompt = line.strip()
            if not prompt:
                continue
            if prompt in ("/exit", "/quit"):
                if session.is_busy:
                    session.cancel_and_wait()
                return 0
            try:
                accepted = session.submit(prompt)
            except ConfigError as exc:
                print(f"[config-error] {exc}", file=locked_error, flush=True)
                continue
            if not accepted:
                print("Model is busy", file=locked_error, flush=True)
    finally:
        if session.is_busy:
            session.cancel_and_wait()
        session.wait(timeout=5.0)


def make_sigterm_handler(llm: LocalLLM) -> Callable[[int, object], None]:
    def _handle_sigterm(_signum: int, _frame: object) -> None:
        llm.cancel()
        raise SystemExit(143)

    return _handle_sigterm


def run_cli(
    argv: list[str] | None = None,
    *,
    llm_factory: Callable[[], LocalLLM] = LocalLLM,
    output: TextIO = sys.stdout,
    error_output: TextIO = sys.stderr,
    input_fn: Callable[[str], str] = input,
) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.backend == "server":
            llm = ServerLLM(base_url=args.server_url)
        else:
            llm = llm_factory()
        report = llm.preflight(require_tokenizer=args.require_tokenizer)
        print_report(report, output=output)
        if not report.ok:
            return 3
        if args.preflight_only:
            return 0
        if not args.allow_model_run:
            print(
                "Dry run: preflight only. Re-run with --allow-model-run "
                "to execute the model.",
                file=output,
                flush=True,
            )
            return 0
        prompt = read_prompt(args)
    except ConfigError as exc:
        print(f"[config-error] {exc}", file=error_output, flush=True)
        return 2
    except PreflightError as exc:
        print(f"[preflight-error] {exc}", file=error_output, flush=True)
        return 3

    previous_sigterm = signal.getsignal(signal.SIGTERM)
    signal.signal(signal.SIGTERM, make_sigterm_handler(llm))
    try:
        if prompt is not None:
            return print_generation(
                llm,
                request_from_args(args, prompt),
                output=output,
                error_output=error_output,
            )
        return interactive_loop(
            llm,
            args,
            output=output,
            error_output=error_output,
            input_fn=input_fn,
        )
    finally:
        signal.signal(signal.SIGTERM, previous_sigterm)


def main(argv: list[str] | None = None) -> int:
    return run_cli(argv)


if __name__ == "__main__":
    raise SystemExit(main())
