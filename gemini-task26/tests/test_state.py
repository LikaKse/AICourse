import json
import multiprocessing
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from day26_state import (
    EMERGENCY_FILE,
    HISTORY_FILE,
    LOCK_FILE,
    STATE_FILE,
    LockBusy,
    StateError,
    block_state_error,
    clear_run_in_progress,
    clear_stale_emergency_block,
    clear_stale_run_in_progress,
    read_emergency_block,
    init_state,
    load_state,
    paths,
    read_history,
    read_registry,
    read_run_in_progress,
    seal_run,
    register_run,
    run_in_progress_error,
    run_lock,
    write_block_state,
    write_emergency_block,
    write_run_in_progress,
)


def _try_lock(state_dir: str, queue) -> None:
    try:
        with run_lock(state_dir):
            queue.put("acquired")
    except LockBusy:
        queue.put("busy")
    except Exception as exc:  # pragma: no cover - diagnostic
        queue.put(f"error:{type(exc).__name__}:{exc}")


class StateTest(unittest.TestCase):
    def test_init_and_empty_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = init_state(tmp)
            self.assertTrue(state["state_id"])
            self.assertEqual(load_state(tmp)["state_id"], state["state_id"])
            self.assertEqual(read_history(tmp), [])
            self.assertIsNone(block_state_error(tmp, boot_id="boot-1"))

    def test_block_state_and_reboot(self):
        with tempfile.TemporaryDirectory() as tmp:
            init_state(tmp)
            write_block_state(
                tmp, boot_id="boot-1", run_id="r1", reason="b3_not_restored"
            )
            self.assertIn(
                "blocked_until_reboot",
                block_state_error(tmp, boot_id="boot-1"),
            )
            self.assertIsNone(block_state_error(tmp, boot_id="boot-2"))
            self.assertEqual(len(read_history(tmp)), 1)

    def test_tampered_boot_id_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            init_state(tmp)
            write_block_state(
                tmp, boot_id="boot-1", run_id="r1", reason="b3_not_restored"
            )
            block_path = paths(tmp)["block"]
            payload = json.loads(block_path.read_text())
            payload["boot_id"] = "boot-2"
            block_path.write_text(json.dumps(payload))
            with self.assertRaises(StateError):
                block_state_error(tmp, boot_id="boot-1")

    def test_missing_block_but_history_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            init_state(tmp)
            write_block_state(
                tmp, boot_id="boot-1", run_id="r1", reason="b3_not_restored"
            )
            paths(tmp)["block"].unlink()
            with self.assertRaises(StateError):
                block_state_error(tmp, boot_id="boot-1")

    def test_missing_or_corrupt_marker_history_and_block(self):
        variants = [
            lambda p: p["state"].unlink(),
            lambda p: p["history"].unlink(),
            lambda p: p["state"].write_text(""),
            lambda p: p["state"].write_text("not-json"),
            lambda p: p["history"].write_text("{broken"),
            lambda p: p["history"].write_text('{"schema_version": "x"}\n'),
        ]
        for mutate in variants:
            with tempfile.TemporaryDirectory() as tmp:
                init_state(tmp)
                mutate(paths(tmp))
                with self.subTest(tmp=tmp):
                    with self.assertRaises(StateError):
                        block_state_error(tmp, boot_id="boot-1")

    def test_corrupt_or_empty_block_fails(self):
        for content in ("", "not-json", "{}", '{"schema_version": "day26-block-v1"}'):
            with tempfile.TemporaryDirectory() as tmp:
                init_state(tmp)
                paths(tmp)["block"].write_text(content)
                with self.assertRaises(StateError):
                    block_state_error(tmp, boot_id="boot-1")

    def test_emergency_marker_blocks(self):
        with tempfile.TemporaryDirectory() as tmp:
            init_state(tmp)
            write_emergency_block(tmp, reason="finalization_error")
            self.assertTrue(paths(tmp)["emergency"].is_file())
            with self.assertRaises(StateError):
                block_state_error(tmp, boot_id="boot-1")

    def test_open_permissions_fail_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            init_state(tmp)
            os.chmod(tmp, 0o777)
            with self.assertRaises(StateError):
                load_state(tmp)

    def test_run_registry_is_global_and_unique(self):
        with tempfile.TemporaryDirectory() as tmp:
            init_state(tmp)
            identity = dict(
                role="A",
                model_id="qwen2.5-1.5b-q4_k_m",
                model_revision="rev",
                model_quantization="Q4_K_M",
                context_size=512,
                prompt_id="context_sweep",
                prompt_sha256="a" * 64,
                experiment_type="cli",
                run_kind="context",
            )
            register_run(tmp, run_id="a_ctx_512", boot_id="boot-1", **identity)
            self.assertEqual(len(read_registry(tmp)), 1)
            with self.assertRaises(StateError):
                register_run(tmp, run_id="a_ctx_512", boot_id="boot-2", **identity)
            paths(tmp)["registry"].write_text("{broken\n", encoding="utf-8")
            with self.assertRaises(StateError):
                read_registry(tmp)

    def test_registry_reserve_and_seal_binding(self):
        with tempfile.TemporaryDirectory() as tmp:
            init_state(tmp)
            identity = dict(
                role="A",
                model_id="qwen2.5-1.5b-q4_k_m",
                model_revision="rev",
                model_quantization="Q4_K_M",
                context_size=512,
                prompt_id="context_sweep",
                prompt_sha256="a" * 64,
                experiment_type="cli",
                run_kind="context",
            )
            register_run(tmp, run_id="a_ctx_512", boot_id="boot-1", **identity)
            seal_run(
                tmp,
                run_id="a_ctx_512",
                boot_id="boot-1",
                result_sha256="b" * 64,
                status="completed",
                experiment_status="success",
            )
            rows = read_registry(tmp)
            self.assertEqual(
                [row["record_type"] for row in rows], ["reserve", "seal"]
            )
            with self.assertRaises(StateError):
                seal_run(
                    tmp,
                    run_id="a_ctx_512",
                    boot_id="boot-1",
                    result_sha256="b" * 64,
                    status="completed",
                    experiment_status="success",
                )

    def test_invalid_utf8_registry_is_state_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            init_state(tmp)
            paths(tmp)["registry"].write_bytes(b"\xff\xfe")
            with self.assertRaises(StateError):
                read_registry(tmp)

    def test_missing_registry_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            init_state(tmp)
            paths(tmp)["registry"].unlink()
            with self.assertRaises(StateError):
                load_state(tmp)

    def test_lock_is_exclusive_across_processes(self):
        with tempfile.TemporaryDirectory() as tmp:
            init_state(tmp)
            queue = multiprocessing.get_context("fork").Queue()
            with run_lock(tmp):
                proc = multiprocessing.get_context("fork").Process(
                    target=_try_lock, args=(tmp, queue)
                )
                proc.start()
                proc.join(timeout=10)
                self.assertFalse(proc.is_alive())
                self.assertEqual(queue.get(timeout=5), "busy")
            proc = multiprocessing.get_context("fork").Process(
                target=_try_lock, args=(tmp, queue)
            )
            proc.start()
            proc.join(timeout=10)
            self.assertFalse(proc.is_alive())
            self.assertEqual(queue.get(timeout=5), "acquired")

    def test_individual_state_rollback_is_detected(self):
        with tempfile.TemporaryDirectory() as tmp:
            init_state(tmp)
            p = paths(tmp)
            saved = {
                "state": p["state"].read_bytes(),
                "history": p["history"].read_bytes(),
                "registry": p["registry"].read_bytes(),
            }
            write_block_state(
                tmp, boot_id="boot-1", run_id="r", reason="b3_not_restored"
            )
            p["state"].write_bytes(saved["state"])
            p["history"].write_bytes(saved["history"])
            p["registry"].write_bytes(saved["registry"])
            with self.assertRaises(StateError):
                load_state(tmp)

    def test_generation_log_rollback_is_detected(self):
        with tempfile.TemporaryDirectory() as tmp:
            init_state(tmp)
            p = paths(tmp)
            saved_log = p["generation"].read_bytes()
            write_block_state(
                tmp, boot_id="boot-1", run_id="r", reason="b3_not_restored"
            )
            p["generation"].write_bytes(saved_log)
            with self.assertRaises(StateError):
                load_state(tmp)

    def test_full_state_snapshot_restore_is_documented_limitation(self):
        with tempfile.TemporaryDirectory() as tmp:
            init_state(tmp)
            p = paths(tmp)
            saved = {
                "state": p["state"].read_bytes(),
                "history": p["history"].read_bytes(),
                "registry": p["registry"].read_bytes(),
                "generation": p["generation"].read_bytes(),
            }
            write_block_state(
                tmp, boot_id="boot-1", run_id="r", reason="b3_not_restored"
            )
            for key, data in saved.items():
                p[key].write_bytes(data)
            p["block"].unlink(missing_ok=True)
            # Known limitation: a complete internally consistent rollback of
            # every state file cannot be distinguished without an external
            # trusted monotonic anchor.
            self.assertIsNone(block_state_error(tmp, boot_id="boot-1"))

    def test_full_state_restore_to_new_directory_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "source"
            target = Path(tmp) / "target"
            init_state(source)
            write_block_state(
                source, boot_id="boot-1", run_id="r", reason="b3_not_restored"
            )
            shutil.copytree(source, target)
            with self.assertRaises(StateError):
                load_state(target)

    def test_run_in_progress_blocks_and_can_be_cleared(self):
        with tempfile.TemporaryDirectory() as tmp:
            init_state(tmp)
            write_run_in_progress(
                tmp,
                run_id="r",
                boot_id="boot-1",
                supervisor_pid=os.getpid(),
                child_pid=None,
                child_pgid=None,
            )
            self.assertIn("unfinished_run_detected", run_in_progress_error(tmp))
            with self.assertRaises(StateError):
                block_state_error(tmp, boot_id="boot-1")
            clear_run_in_progress(tmp, run_id="r")
            self.assertIsNone(run_in_progress_error(tmp))
            self.assertIsNone(block_state_error(tmp, boot_id="boot-1"))

    def test_run_in_progress_survives_child_exit_until_cleared(self):
        with tempfile.TemporaryDirectory() as tmp:
            init_state(tmp)
            child = subprocess.Popen(
                [sys.executable, "-c", "import time; time.sleep(0.2)"]
            )
            write_run_in_progress(
                tmp,
                run_id="crash-child",
                boot_id="boot-1",
                supervisor_pid=os.getpid(),
                child_pid=child.pid,
                child_pgid=os.getpgid(child.pid),
            )
            child.wait(timeout=5)
            self.assertIn("unfinished_run_detected", run_in_progress_error(tmp))
            with self.assertRaises(StateError):
                block_state_error(tmp, boot_id="boot-1")
            clear_run_in_progress(tmp, run_id="crash-child")
            self.assertIsNone(block_state_error(tmp, boot_id="boot-1"))

    def test_stale_progress_requires_explicit_safe_recovery(self):
        with tempfile.TemporaryDirectory() as tmp:
            init_state(tmp)
            write_run_in_progress(
                tmp,
                run_id="old",
                boot_id="boot-old",
                supervisor_pid=os.getpid(),
                child_pid=999999,
                child_pgid=999999,
            )
            self.assertIn(
                "stale_run_in_progress",
                run_in_progress_error(tmp, boot_id="boot-new"),
            )
            with self.assertRaises(StateError):
                clear_stale_run_in_progress(
                    tmp,
                    current_boot_id="boot-new",
                    confirm_no_processes=False,
                    process_alive=lambda pid: False,
                )
            with self.assertRaises(StateError):
                clear_stale_run_in_progress(
                    tmp,
                    current_boot_id="boot-new",
                    confirm_no_processes=True,
                    process_alive=lambda pid: True,
                )
            clear_stale_run_in_progress(
                tmp,
                current_boot_id="boot-new",
                confirm_no_processes=True,
                process_alive=lambda pid: False,
            )
            self.assertIsNone(run_in_progress_error(tmp))

    def test_current_boot_progress_cannot_be_recovered_as_stale(self):
        with tempfile.TemporaryDirectory() as tmp:
            init_state(tmp)
            write_run_in_progress(
                tmp,
                run_id="current",
                boot_id="boot-current",
                supervisor_pid=os.getpid(),
                child_pid=None,
                child_pgid=None,
            )
            with self.assertRaises(StateError):
                clear_stale_run_in_progress(
                    tmp,
                    current_boot_id="boot-current",
                    confirm_no_processes=True,
                    process_alive=lambda pid: False,
                )

    def test_stale_emergency_requires_explicit_recovery(self):
        with tempfile.TemporaryDirectory() as tmp:
            init_state(tmp)
            write_emergency_block(tmp, reason="finalization_error", boot_id="boot-old")
            self.assertEqual(
                read_emergency_block(tmp)["boot_id"],
                "boot-old",
            )
            with self.assertRaises(StateError):
                block_state_error(tmp, boot_id="boot-new")
            with self.assertRaises(StateError):
                clear_stale_emergency_block(
                    tmp,
                    current_boot_id="boot-new",
                    confirm_no_processes=False,
                )
            clear_stale_emergency_block(
                tmp,
                current_boot_id="boot-new",
                confirm_no_processes=True,
            )
            self.assertIsNone(read_emergency_block(tmp))
            self.assertIsNone(block_state_error(tmp, boot_id="boot-new"))

    def test_corrupt_progress_types_and_utf8_become_state_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            init_state(tmp)
            write_run_in_progress(
                tmp,
                run_id="r",
                boot_id="boot-old",
                supervisor_pid=123,
                child_pid="not-an-int",
                child_pgid=None,
            )
            with self.assertRaises(StateError):
                read_run_in_progress(tmp)
            with self.assertRaises(StateError):
                clear_stale_run_in_progress(
                    tmp,
                    current_boot_id="boot-new",
                    confirm_no_processes=True,
                )

        with tempfile.TemporaryDirectory() as tmp:
            init_state(tmp)
            paths(tmp)["emergency"].write_bytes(b"\xff\xfe")
            with self.assertRaises(StateError):
                read_emergency_block(tmp)
            with self.assertRaises(StateError):
                block_state_error(tmp, boot_id="boot-1")

    def test_lock_file_deletion_does_not_release_directory_lock(self):
        with tempfile.TemporaryDirectory() as tmp:
            init_state(tmp)
            with run_lock(tmp):
                paths(tmp)["lock"].unlink()
                with self.assertRaises(LockBusy):
                    with run_lock(tmp):
                        pass

    def test_lock_released_after_exception(self):
        with tempfile.TemporaryDirectory() as tmp:
            init_state(tmp)
            with self.assertRaises(RuntimeError):
                with run_lock(tmp):
                    raise RuntimeError("boom")
            with run_lock(tmp):
                self.assertTrue(paths(tmp)["lock"].is_file())


if __name__ == "__main__":
    unittest.main()
