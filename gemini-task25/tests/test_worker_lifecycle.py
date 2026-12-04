import unittest

from ipc import IPCClient, WorkerCrashed, WorkerTimeout
from clients.memory_client import MemoryWorkerClient


ROOT = __import__("pathlib").Path(__file__).resolve().parent


class WorkerLifecycleTest(unittest.TestCase):
    def test_timeout_and_cleanup(self):
        client = IPCClient(ROOT / "slow_worker.py", name="slow")
        try:
            with self.assertRaises(WorkerTimeout):
                client.request("health", {}, timeout=0.1)
        finally:
            client.close()
            client.close()

    def test_crash_is_fail_closed(self):
        client = IPCClient(ROOT / "crash_worker.py", name="crash")
        try:
            with self.assertRaises(WorkerCrashed):
                client.request("health", {}, timeout=1.0)
        finally:
            client.close()

    def test_stdout_is_jsonl_only(self):
        client = MemoryWorkerClient()
        try:
            result = client.health()
        finally:
            client.close()
        self.assertEqual(result["status"], "ok")

    def test_cleanup_is_idempotent(self):
        client = IPCClient(ROOT / "slow_worker.py", name="idem")
        client.start()
        client.close()
        client.close()
        self.assertTrue(client.proc is None or client.proc.poll() is not None)


if __name__ == "__main__":
    unittest.main()
