"""Offline test helpers: fake subprocess objects and Mach-O headers."""

from __future__ import annotations

import itertools
import struct
import threading
from typing import Iterable


def macho_x86_64(payload: bytes = b"") -> bytes:
    # MH_MAGIC_64 + CPU_TYPE_X86_64
    return struct.pack("<II", 0xFEEDFACF, 0x01000007) + payload


def macho_arm64(payload: bytes = b"") -> bytes:
    # MH_MAGIC_64 + CPU_TYPE_ARM64
    return struct.pack("<II", 0xFEEDFACF, 0x0100000C) + payload


class FakePipe:
    def __init__(self, chunks: Iterable[bytes]) -> None:
        self._chunks = list(chunks)
        self._index = 0
        self.closed = False

    def read(self, size: int = -1) -> bytes:
        if self.closed:
            return b""
        if self._index >= len(self._chunks):
            return b""
        chunk = self._chunks[self._index]
        self._index += 1
        if size is not None and size >= 0:
            return chunk[:size]
        return chunk

    def close(self) -> None:
        self.closed = True


class FakePopen:
    _pids = itertools.count(10000)

    def __init__(
        self,
        *,
        stdout_chunks: Iterable[bytes] = (),
        stderr_chunks: Iterable[bytes] = (),
        returncode: int = 0,
        hang: bool = False,
    ) -> None:
        self.pid = next(self._pids)
        self.stdout = FakePipe(stdout_chunks)
        self.stderr = FakePipe(stderr_chunks)
        self._returncode = None if hang else returncode
        self._final_returncode = returncode
        self._hang = hang
        self.killed = False
        self.wait_calls = 0

    def poll(self) -> int | None:
        return self._returncode

    def wait(self, timeout: float | None = None) -> int:
        self.wait_calls += 1
        if self._returncode is None:
            if self.killed:
                self._returncode = -9
            else:
                raise TimeoutError("fake process is still running")
        return self._returncode

    def kill(self) -> None:
        self.killed = True
        self._returncode = -9

    def mark_done(self, returncode: int | None = None) -> None:
        self.killed = False
        self._returncode = self._final_returncode if returncode is None else returncode


def make_popen_factory(
    *,
    stdout_chunks: Iterable[bytes] = (),
    stderr_chunks: Iterable[bytes] = (),
    returncode: int = 0,
    hang: bool = False,
):
    calls: list[dict[str, object]] = []

    def factory(argv, **kwargs):
        proc = FakePopen(
            stdout_chunks=stdout_chunks,
            stderr_chunks=stderr_chunks,
            returncode=returncode,
            hang=hang,
        )
        calls.append({"argv": argv, "kwargs": kwargs, "proc": proc})
        return proc

    return factory, calls


def kill_group_that_falls_back(_pid: int, _sig: int) -> None:
    raise ProcessLookupError("fake process has no group")


class StartedEvent:
    """Tiny synchronization helper for busy/cancel tests."""

    def __init__(self) -> None:
        self.event = threading.Event()

    def set(self) -> None:
        self.event.set()

    def wait(self, timeout: float = 2.0) -> bool:
        return self.event.wait(timeout)
