import hashlib
import os
import re
import shutil
import sys
import threading
import time
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WRAPPER = ROOT / "scripts" / "run_llama.sh"


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def make_project(root: Path, *, trusted_python: bool, trusted_marker: Path) -> Path:
    scripts = root / "scripts"
    scripts.mkdir(parents=True)
    runner = scripts / "run_experiment.py"
    runner.write_text("# dummy runner\n", encoding="utf-8")
    python = root / "runtime" / "bin" / "python3"
    if trusted_python:
        python.parent.mkdir(parents=True)
        python.write_text(
            "#!/bin/sh\n"
            f"printf trusted > '{trusted_marker}'\n"
            "exit 0\n",
            encoding="utf-8",
        )
        python.chmod(0o755)
    wrapper_text = WRAPPER.read_text(encoding="utf-8")
    wrapper_text = re.sub(
        r'TRUSTED_RUNNER_SHA256="[^"]*"',
        f'TRUSTED_RUNNER_SHA256="{_sha(runner)}"',
        wrapper_text,
    )
    python_hash = _sha(python) if trusted_python else "0" * 64
    wrapper_text = re.sub(
        r'TRUSTED_PYTHON_SHA256="[^"]*"',
        f'TRUSTED_PYTHON_SHA256="{python_hash}"',
        wrapper_text,
    )
    wrapper = scripts / "run_llama.sh"
    wrapper.write_text(wrapper_text, encoding="utf-8")
    wrapper.chmod(0o755)
    return wrapper


def write_fake(path: Path, marker: Path) -> None:
    path.write_text(
        "#!/bin/sh\n"
        f"printf fake > '{marker}'\n"
        "exit 0\n",
        encoding="utf-8",
    )
    path.chmod(0o755)


ARGS = [
    "--allow-model-run",
    "--role",
    "A",
    "--tokenizer",
    "/tmp/tokenizer",
    "--tokenizer-manifest",
    "/tmp/manifest.json",
    "--model-dir",
    "/tmp/models",
    "--prompt",
    "/tmp/prompt.txt",
    "--context-size",
    "512",
    "--output-tokens",
    "64",
    "--reserve-tokens",
    "32",
    "--b1",
    "/tmp/b1.json",
    "--out-dir",
    "/tmp/out",
]


class WrapperTest(unittest.TestCase):
    def test_missing_trusted_python_fails_closed_and_fake_path_not_used(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fake_python = root / "fake-python-marker"
            fake_dirname = root / "fake-dirname-marker"
            fake_bin = root / "fakebin"
            fake_bin.mkdir()
            write_fake(fake_bin / "python3", fake_python)
            write_fake(fake_bin / "dirname", fake_dirname)
            trusted_marker = root / "trusted-marker"
            wrapper = make_project(root, trusted_python=False, trusted_marker=trusted_marker)
            env = dict(os.environ)
            env["PATH"] = str(fake_bin) + os.pathsep + env["PATH"]
            result = subprocess.run(
                ["/bin/sh", str(wrapper), *ARGS],
                capture_output=True,
                text=True,
                timeout=10,
                env=env,
            )
            self.assertEqual(result.returncode, 4)
            self.assertIn("trusted Python", result.stderr)
            self.assertFalse(fake_python.exists())
            self.assertFalse(fake_dirname.exists())
            self.assertFalse(trusted_marker.exists())

    def test_cdpath_cannot_change_project_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proj = root / "proj"
            (proj / "scripts").mkdir(parents=True)
            shutil.copy2(WRAPPER, proj / "scripts" / "run_llama.sh")
            (proj / "scripts" / "run_llama.sh").chmod(0o755)
            (proj / "scripts" / "run_experiment.py").write_text("# real\n")
            evil = root / "evil"
            (evil / "scripts").mkdir(parents=True)
            (evil / "scripts" / "run_experiment.py").write_text("# fake\n")
            (evil / "runtime" / "bin").mkdir(parents=True)
            marker = root / "fake-marker"
            fake = evil / "runtime" / "bin" / "python3"
            write_fake(fake, marker)
            env = dict(os.environ)
            env["CDPATH"] = str(evil)
            env["PROJECT_ROOT"] = str(evil)
            env["PYTHON_BIN"] = str(fake)
            result = subprocess.run(
                ["/bin/sh", "scripts/run_llama.sh", *ARGS],
                cwd=proj,
                capture_output=True,
                text=True,
                timeout=10,
                env=env,
            )
            self.assertEqual(result.returncode, 4, result.stderr)
            self.assertFalse(marker.exists())
            self.assertIn(str(proj), result.stderr)

    def test_relative_invocation_uses_real_project(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            marker = root / "trusted-marker"
            wrapper = make_project(root, trusted_python=True, trusted_marker=marker)
            env = dict(os.environ)
            env["PATH"] = "/usr/bin:/bin:/usr/sbin:/sbin"
            result = subprocess.run(
                ["/bin/sh", "scripts/run_llama.sh", *ARGS],
                cwd=root,
                capture_output=True,
                text=True,
                timeout=10,
                env=env,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(marker.exists())

    def test_runner_replacement_after_hash_does_not_change_executed_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            marker = root / "runner-marker"
            started = root / "python-started"
            wrapper = make_project(
                root, trusted_python=True, trusted_marker=root / "trusted"
            )
            runner = root / "scripts" / "run_experiment.py"
            runner.write_text(
                "from pathlib import Path\n"
                f"def _main_from_trusted_launcher():\n"
                f"    Path({str(marker)!r}).write_text('original')\n"
                "    return 0\n"
            )
            real_python = root / "runtime" / "bin" / "python3"
            real_python.write_text(
                "#!/bin/sh\n"
                f"printf started > {str(started)!r}\n"
                "sleep 0.6\n"
                f"exec {sys.executable!r} \"$@\"\n"
            )
            real_python.chmod(0o755)
            text = wrapper.read_text(encoding="utf-8")
            text = re.sub(
                r'TRUSTED_RUNNER_SHA256="[^"]*"',
                f'TRUSTED_RUNNER_SHA256="{_sha(runner)}"',
                text,
            )
            text = re.sub(
                r'TRUSTED_PYTHON_SHA256="[^"]*"',
                f'TRUSTED_PYTHON_SHA256="{_sha(real_python)}"',
                text,
            )
            wrapper.write_text(text, encoding="utf-8")
            wrapper.chmod(0o755)

            def replace_runner():
                for _ in range(100):
                    if started.exists():
                        break
                    time.sleep(0.02)
                replacement = runner.with_name("run_experiment.replacement.py")
                replacement.write_text(
                    "from pathlib import Path\n"
                    f"def _main_from_trusted_launcher():\n"
                    f"    Path({str(marker)!r}).write_text('replacement')\n"
                    "    return 0\n"
                )
                os.replace(replacement, runner)

            thread = threading.Thread(target=replace_runner)
            thread.start()
            result = subprocess.run(
                ["/bin/sh", str(wrapper), *ARGS],
                capture_output=True,
                text=True,
                timeout=15,
                env=dict(os.environ, PATH="/usr/bin:/bin:/usr/sbin:/sbin"),
            )
            thread.join()
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(marker.read_text(encoding="utf-8"), "original")

    def test_symlinked_python_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            wrapper = make_project(root, trusted_python=True, trusted_marker=root / "marker")
            py = root / "runtime" / "bin" / "python3"
            real = root / "real-python"
            real.write_text("#!/bin/sh\nexit 0\n")
            real.chmod(0o755)
            py.unlink()
            py.symlink_to(real)
            result = subprocess.run(
                ["/bin/sh", str(wrapper), *ARGS],
                capture_output=True,
                text=True,
                timeout=10,
                env=dict(os.environ, PATH="/usr/bin:/bin:/usr/sbin:/sbin"),
            )
            self.assertEqual(result.returncode, 4)
            self.assertIn("symlink", result.stderr)

    def test_fake_runner_with_valid_owner_is_rejected_by_hash(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            marker = root / "fake-runner-marker"
            wrapper = make_project(
                root, trusted_python=True, trusted_marker=root / "trusted"
            )
            fake = root / "scripts" / "run_experiment.py"
            fake.write_text(
                "#!/bin/sh\n"
                f"printf fake > '{marker}'\n"
                "exit 0\n",
                encoding="utf-8",
            )
            fake.chmod(0o755)
            result = subprocess.run(
                ["/bin/sh", str(wrapper), *ARGS],
                capture_output=True,
                text=True,
                timeout=10,
                env=dict(os.environ, PATH="/usr/bin:/bin:/usr/sbin:/sbin"),
            )
            self.assertEqual(result.returncode, 4)
            self.assertIn("runner hash mismatch", result.stderr)
            self.assertFalse(marker.exists())

    def test_fake_interpreter_with_valid_owner_is_rejected_by_hash(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            marker = root / "fake-python-marker"
            wrapper = make_project(
                root, trusted_python=True, trusted_marker=root / "trusted"
            )
            python = root / "runtime" / "bin" / "python3"
            python.write_text(
                "#!/bin/sh\n"
                f"printf fake > '{marker}'\n"
                "exit 0\n",
                encoding="utf-8",
            )
            python.chmod(0o755)
            result = subprocess.run(
                ["/bin/sh", str(wrapper), *ARGS],
                capture_output=True,
                text=True,
                timeout=10,
                env=dict(os.environ, PATH="/usr/bin:/bin:/usr/sbin:/sbin"),
            )
            self.assertEqual(result.returncode, 4)
            self.assertIn("interpreter hash mismatch", result.stderr)
            self.assertFalse(marker.exists())

    def test_symlinked_wrapper_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            real_project = root / "real"
            wrapper = make_project(
                real_project,
                trusted_python=True,
                trusted_marker=root / "trusted",
            )
            fake_project = root / "fake"
            (fake_project / "scripts").mkdir(parents=True)
            link = fake_project / "scripts" / "run_llama.sh"
            link.symlink_to(wrapper)
            result = subprocess.run(
                ["/bin/sh", str(link), *ARGS],
                capture_output=True,
                text=True,
                timeout=10,
                env=dict(os.environ, PATH="/usr/bin:/bin:/usr/sbin:/sbin"),
            )
            self.assertEqual(result.returncode, 3)
            self.assertIn("must not be invoked through a symlink", result.stderr)

    def test_unconfigured_python_anchor_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            wrapper = make_project(
                root, trusted_python=True, trusted_marker=root / "trusted"
            )
            text = wrapper.read_text(encoding="utf-8")
            text = re.sub(
                r'TRUSTED_PYTHON_SHA256="[^"]*"',
                'TRUSTED_PYTHON_SHA256=""',
                text,
            )
            wrapper.write_text(text, encoding="utf-8")
            result = subprocess.run(
                ["/bin/sh", str(wrapper), *ARGS],
                capture_output=True,
                text=True,
                timeout=10,
                env=dict(os.environ, PATH="/usr/bin:/bin:/usr/sbin:/sbin"),
            )
            self.assertEqual(result.returncode, 4)
            self.assertIn("interpreter trust anchor is not configured", result.stderr)
            self.assertFalse((root / "trusted").exists())

    def test_trusted_python_used_with_clean_environment(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fake_python = root / "fake-python-marker"
            fake_dirname = root / "fake-dirname-marker"
            fake_bin = root / "fakebin"
            fake_bin.mkdir()
            write_fake(fake_bin / "python3", fake_python)
            write_fake(fake_bin / "dirname", fake_dirname)
            trusted_marker = root / "trusted-marker"
            wrapper = make_project(root, trusted_python=True, trusted_marker=trusted_marker)
            env = dict(os.environ)
            env["PATH"] = str(fake_bin) + os.pathsep + env["PATH"]
            env["DYLD_INSERT_LIBRARIES"] = "bad"
            result = subprocess.run(
                ["/bin/sh", str(wrapper), *ARGS],
                capture_output=True,
                text=True,
                timeout=10,
                env=env,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(trusted_marker.exists())
            self.assertFalse(fake_python.exists())
            self.assertFalse(fake_dirname.exists())


if __name__ == "__main__":
    unittest.main()
