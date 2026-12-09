"""Controlled errors for the Day 27 CLI."""

from __future__ import annotations


class Task27Error(RuntimeError):
    """Base class for all controlled CLI errors."""


class ConfigError(Task27Error):
    """Invalid CLI argument or request value."""


class PreflightError(Task27Error):
    """Model/runtime artifact is missing, changed, or not trusted."""


class BusyError(Task27Error):
    """A generation is already active."""

    def __init__(self, message: str = "Model is busy") -> None:
        super().__init__(message)


class ProcessError(Task27Error):
    """The child process could not be started or managed."""


class ProcessTimeoutError(Task27Error):
    """The child process exceeded its wall-clock deadline."""


class ProcessCancelledError(Task27Error):
    """The child process was cancelled by the user or a signal."""


class OutputLimitError(Task27Error):
    """stdout or stderr exceeded the configured byte limit."""


class OutputDecodeError(Task27Error):
    """stdout was not valid UTF-8."""


class NonZeroExitError(ProcessError):
    """The child process exited with a non-zero status."""

    def __init__(self, returncode: int, stderr_tail: str = "") -> None:
        self.returncode = returncode
        self.stderr_tail = stderr_tail
        message = f"llama-cli exited with status {returncode}"
        if stderr_tail:
            message += f": {stderr_tail}"
        super().__init__(message)
