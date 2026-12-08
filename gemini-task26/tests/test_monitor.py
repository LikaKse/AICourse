import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MONITOR = ROOT / "scripts" / "monitor_macos.sh"


def write_fake(path: Path, body: str) -> None:
    path.write_text(body, encoding="utf-8")
    path.chmod(0o755)


class MonitorShellTest(unittest.TestCase):
    def test_invalid_pid_exits_2(self):
        result = subprocess.run(
            ["/bin/sh", str(MONITOR), "not-a-pid"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("positive integer", result.stderr)
        result = subprocess.run(
            ["/bin/sh", str(MONITOR), "0"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        self.assertEqual(result.returncode, 2)

    def test_fake_path_does_not_replace_system_tools(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fake_bin = root / "bin"
            fake_bin.mkdir()
            write_fake(
                fake_bin / "ps",
                "#!/bin/sh\necho '999999'\n",
            )
            write_fake(
                fake_bin / "sysctl",
                "#!/bin/sh\n"
                "case \"$*\" in\n"
                "  *vm.swapusage*) echo 'used = 99999.00M free = 1.00M' ;;\n"
                "  *memorystatus*) echo 4 ;;\n"
                "  *) exit 1 ;;\n"
                "esac\n",
            )
            write_fake(fake_bin / "dirname", "#!/bin/sh\necho /evil\n")
            out = root / "monitor.csv"
            child = subprocess.Popen(
                [sys.executable, "-c", "import time; time.sleep(1.0)"]
            )
            env = dict(os.environ)
            env["PATH"] = str(fake_bin) + os.pathsep + env["PATH"]
            monitor = None
            try:
                monitor = subprocess.Popen(
                    ["/bin/sh", str(MONITOR), str(child.pid), "0.05", str(out)],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    env=env,
                )
                child.wait(timeout=5)
                stdout, stderr = monitor.communicate(timeout=5)
            finally:
                child.poll()
                if child.returncode is None:
                    child.kill()
                    child.wait(timeout=5)
                if monitor is not None and monitor.poll() is None:
                    monitor.kill()
                    monitor.wait(timeout=5)
            self.assertEqual(monitor.returncode, 0, stderr)
            self.assertIn("wrote", stdout)
            lines = out.read_text(encoding="utf-8").splitlines()
            self.assertGreaterEqual(len(lines), 2)
            data = lines[1].split(",")
            self.assertEqual(len(data), 7)
            self.assertNotEqual(data[2], "999999")
            self.assertNotEqual(data[3], str(999999 * 1024))
            self.assertNotEqual(data[4], "99999.00")
            self.assertNotEqual(data[5], "1.00")
            self.assertNotEqual(data[6], "critical")

    def test_existing_output_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "monitor.csv"
            out.write_text("keep-me\n", encoding="utf-8")
            result = subprocess.run(
                ["/bin/sh", str(MONITOR), str(os.getpid()), "0.1", str(out)],
                capture_output=True,
                text=True,
                timeout=5,
            )
            self.assertEqual(result.returncode, 3)
            self.assertEqual(out.read_text(encoding="utf-8"), "keep-me\n")

    def test_identity_mismatch_exits_4(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "monitor.csv"
            child = subprocess.Popen(
                [sys.executable, "-c", "import time; time.sleep(1.0)"]
            )
            try:
                result = subprocess.run(
                    [
                        "/bin/sh",
                        str(MONITOR),
                        str(child.pid),
                        "0.05",
                        str(out),
                        "definitely-not-the-real-identity",
                    ],
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
            finally:
                child.poll()
                if child.returncode is None:
                    child.kill()
                child.wait(timeout=5)
            self.assertEqual(result.returncode, 4)
            self.assertIn("identity mismatch", result.stderr)

    def test_matching_identity_runs_to_process_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "monitor.csv"
            child = subprocess.Popen(
                [sys.executable, "-c", "import time; time.sleep(1.0)"]
            )
            identity = " ".join(
                subprocess.check_output(
                    ["/bin/ps", "-o", "lstart=,user=,pgid=", "-p", str(child.pid)],
                    text=True,
                ).split()
            )
            monitor = None
            try:
                monitor = subprocess.Popen(
                    [
                        "/bin/sh",
                        str(MONITOR),
                        str(child.pid),
                        "0.05",
                        str(out),
                        identity,
                    ],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                )
                child.wait(timeout=5)
                stdout, stderr = monitor.communicate(timeout=5)
            finally:
                child.poll()
                if child.returncode is None:
                    child.kill()
                    child.wait(timeout=5)
                if monitor is not None and monitor.poll() is None:
                    monitor.kill()
                    monitor.wait(timeout=5)
            self.assertEqual(monitor.returncode, 0, stderr)
            self.assertIn("wrote", stdout)


if __name__ == "__main__":
    unittest.main()
