import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from day26_core import RUN_SPECS, row_fingerprint  # noqa: E402
from day26_state import init_state, read_registry, register_run, seal_run  # noqa: E402
from run_experiment import write_result  # noqa: E402
from tests.test_safety_limits import valid_row  # noqa: E402
import recover_publish  # noqa: E402


class RecoverPublishTest(unittest.TestCase):
    def test_recovery_is_explicit_and_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state = root / "state"
            out = root / "out"
            init_state(state)
            row = valid_row("a_ctx_512")
            spec = RUN_SPECS["a_ctx_512"]
            register_run(
                state,
                run_id="a_ctx_512",
                boot_id="boot-1",
                role=spec["role"],
                model_id=spec["model_id"],
                model_revision=spec["model_revision"],
                model_quantization=spec["model_quantization"],
                context_size=spec["context_size"],
                prompt_id=spec["prompt_id"],
                prompt_sha256=spec["prompt_sha256"],
                experiment_type="cli",
                run_kind=spec["run_kind"],
            )
            seal_run(
                state,
                run_id="a_ctx_512",
                boot_id="boot-1",
                result_sha256=row_fingerprint(row),
                status="completed",
                experiment_status="success",
            )
            write_result(out_dir=out, run_id="a_ctx_512", result=row)
            argv = [
                "recover_publish.py",
                "--state-dir",
                str(state),
                "--out-dir",
                str(out),
                "--run-id",
                "a_ctx_512",
                "--boot-id",
                "boot-1",
            ]
            with mock.patch.object(sys, "argv", argv):
                self.assertEqual(recover_publish.main(), 0)
            publish = [
                item
                for item in read_registry(state)
                if item["record_type"] == "publish"
            ]
            self.assertEqual(len(publish), 1)
            with mock.patch.object(sys, "argv", argv):
                self.assertEqual(recover_publish.main(), 0)
            publish = [
                item
                for item in read_registry(state)
                if item["record_type"] == "publish"
            ]
            self.assertEqual(len(publish), 1)


if __name__ == "__main__":
    unittest.main()
