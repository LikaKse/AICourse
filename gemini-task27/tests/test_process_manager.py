from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
import unittest

from config import LLAMA_ENV
from errors import (
    BusyError,
    NonZeroExitError,
    OutputDecodeError,
    OutputLimitError,
    ProcessCancelledError,
    ProcessError,
    ProcessTimeoutError,
)
from process_manager import ProcessManager
from tests.helpers import kill_group_that_falls_back, make_popen_factory


class ProcessManagerFakeTest(unittest.TestCase):
    def make_manager(self, **kwargs) -> ProcessManager:
        return ProcessManager(
            kill_group=kill_group_that_falls_back,
            poll_interval=0.005,
            wait_timeout=1.0,
            reader_join_timeout=1.0,
            **kwargs,
        )

    def test_streams_stdout_and_stderr_independently(self) -> None:
        factory, calls = make_popen_factory(
            stdout_chunks=[b"Hello", b" ", b"world"],
            stderr_chunks=[b"warn", b"-line"],
        )
        manager = self.make_manager(popen_factory=factory)
        out: list[str] = []
        err: list[str] = []
        result = manager.run(
            ["llama-cli", "-m", "model"],
            timeout=2.0,
            on_stdout=out.append,
            on_stderr=err.append,
        )
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "Hello world")
        self.assertEqual(result.stderr, "warn-line")
        self.assertEqual("".join(out), "Hello world")
        self.assertEqual("".join(err), "warn-line")
        kwargs = calls[0]["kwargs"]
        self.assertFalse(kwargs["shell"])
        self.assertTrue(kwargs["start_new_session"])
        self.assertEqual(kwargs["env"], dict(LLAMA_ENV))
        self.assertIs(kwargs["stdin"], subprocess.DEVNULL)

    def test_utf8_split_across_reads(self) -> None:
        # "Привет" split at every UTF-8 boundary.
        chunks = [
            b"\xd0",
            b"\x9f",
            b"\xd1\x80\xd0\xb8",
            b"\xd0\xb2\xd0\xb5",
            b"\xd1\x82",
        ]
        factory, _ = make_popen_factory(stdout_chunks=chunks)
        manager = self.make_manager(popen_factory=factory)
        result = manager.run(["fake"], timeout=2.0)
        self.assertEqual(result.stdout, "Привет")

    def test_stdout_limit_terminates(self) -> None:
        factory, calls = make_popen_factory(
            stdout_chunks=[b"x" * 11], hang=True
        )
        manager = self.make_manager(popen_factory=factory, stdout_limit=10)
        with self.assertRaises(OutputLimitError):
            manager.run(["fake"], timeout=2.0)
        self.assertTrue(calls[0]["proc"].killed)
        self.assertFalse(manager.is_busy)

    def test_stderr_limit_terminates(self) -> None:
        factory, calls = make_popen_factory(
            stdout_chunks=[b"ok"], stderr_chunks=[b"y" * 11], hang=True
        )
        manager = self.make_manager(popen_factory=factory, stderr_limit=10)
        with self.assertRaises(OutputLimitError):
            manager.run(["fake"], timeout=2.0)
        self.assertTrue(calls[0]["proc"].killed)

    def test_invalid_utf8_stdout_is_controlled(self) -> None:
        factory, _ = make_popen_factory(stdout_chunks=[b"ok", b"\xff"])
        manager = self.make_manager(popen_factory=factory)
        with self.assertRaises(OutputDecodeError):
            manager.run(["fake"], timeout=2.0)
        self.assertFalse(manager.is_busy)

    def test_invalid_utf8_stderr_is_replaced(self) -> None:
        factory, _ = make_popen_factory(
            stdout_chunks=[b"ok"], stderr_chunks=[b"bad\xff"]
        )
        manager = self.make_manager(popen_factory=factory)
        result = manager.run(["fake"], timeout=2.0)
        self.assertEqual(result.stdout, "ok")
        self.assertIn("bad", result.stderr)
        self.assertIn("\ufffd", result.stderr)

    def test_nonzero_exit_is_controlled(self) -> None:
        factory, _ = make_popen_factory(
            stdout_chunks=[b"partial"],
            stderr_chunks=[b"bad tokenizer\n"],
            returncode=7,
        )
        manager = self.make_manager(popen_factory=factory)
        with self.assertRaises(NonZeroExitError) as caught:
            manager.run(["fake"], timeout=2.0)
        self.assertEqual(caught.exception.returncode, 7)
        self.assertIn("bad tokenizer", str(caught.exception))

    def test_timeout_is_controlled_and_kills_process(self) -> None:
        factory, calls = make_popen_factory(hang=True)
        manager = self.make_manager(popen_factory=factory)
        with self.assertRaises(ProcessTimeoutError):
            manager.run(["fake"], timeout=0.05)
        self.assertTrue(calls[0]["proc"].killed)
        self.assertFalse(manager.is_busy)

    def test_cancel_is_controlled_and_reusable(self) -> None:
        factory, _ = make_popen_factory(hang=True)
        manager = self.make_manager(popen_factory=factory)
        caught: list[BaseException] = []

        def target() -> None:
            try:
                manager.run(["fake"], timeout=5.0)
            except BaseException as exc:  # noqa: BLE001 - test captures it
                caught.append(exc)

        thread = threading.Thread(target=target)
        thread.start()
        deadline = time.monotonic() + 2.0
        while not manager.is_busy and time.monotonic() < deadline:
            time.sleep(0.005)
        self.assertTrue(manager.is_busy)
        manager.cancel()
        thread.join(timeout=2.0)
        self.assertFalse(thread.is_alive())
        self.assertEqual(len(caught), 1)
        self.assertIsInstance(caught[0], ProcessCancelledError)
        self.assertFalse(manager.is_busy)

        # A new run is accepted after cancellation.
        factory2, _ = make_popen_factory(stdout_chunks=[b"again"])
        manager._popen_factory = factory2  # test-only replacement
        result = manager.run(["fake"], timeout=2.0)
        self.assertEqual(result.stdout, "again")

    def test_second_request_is_busy(self) -> None:
        factory, _ = make_popen_factory(hang=True)
        manager = self.make_manager(popen_factory=factory)
        caught: list[BaseException] = []

        def target() -> None:
            try:
                manager.run(["fake"], timeout=5.0)
            except BaseException as exc:  # noqa: BLE001
                caught.append(exc)

        thread = threading.Thread(target=target)
        thread.start()
        deadline = time.monotonic() + 2.0
        while not manager.is_busy and time.monotonic() < deadline:
            time.sleep(0.005)
        with self.assertRaises(BusyError) as caught_busy:
            manager.run(["fake"], timeout=1.0)
        self.assertEqual(str(caught_busy.exception), "Model is busy")
        manager.cancel()
        thread.join(timeout=2.0)
        self.assertIsInstance(caught[0], ProcessCancelledError)

    def test_invalid_argv_is_rejected(self) -> None:
        manager = self.make_manager()
        with self.assertRaises(ProcessError):
            manager.run("not-a-list", timeout=1.0)  # type: ignore[arg-type]


class ProcessManagerRealChildTest(unittest.TestCase):
    """Uses a tiny Python child, never llama-cli or a model."""

    def test_timeout_reaps_child(self) -> None:
        manager = ProcessManager(poll_interval=0.01, wait_timeout=2.0)
        script = "import time; time.sleep(10)"
        with self.assertRaises(ProcessTimeoutError):
            manager.run([sys.executable, "-c", script], timeout=0.2)
        pid = manager.last_pid
        self.assertIsNotNone(pid)
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)  # type: ignore[arg-type]

    def test_cancel_reaps_child(self) -> None:
        manager = ProcessManager(poll_interval=0.01, wait_timeout=2.0)
        script = "import time; time.sleep(10)"
        caught: list[BaseException] = []

        def target() -> None:
            try:
                manager.run([sys.executable, "-c", script], timeout=10.0)
            except BaseException as exc:  # noqa: BLE001
                caught.append(exc)

        thread = threading.Thread(target=target)
        thread.start()
        deadline = time.monotonic() + 2.0
        while not manager.is_busy and time.monotonic() < deadline:
            time.sleep(0.01)
        manager.cancel()
        thread.join(timeout=2.0)
        self.assertFalse(thread.is_alive())
        self.assertIsInstance(caught[0], ProcessCancelledError)
        pid = manager.last_pid
        self.assertIsNotNone(pid)
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
