import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from day26_core import append_jsonl  # noqa: E402
from run_experiment import (  # noqa: E402
    PreflightError,
    make_not_run_result,
    write_emergency_result,
    write_result,
)
from tests.test_safety_limits import valid_row  # noqa: E402
from unittest import mock  # noqa: E402


class PathSafetyTest(unittest.TestCase):
    def test_write_result_rejects_unsafe_run_ids(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out = root / "out"
            for run_id in (
                "../escape",
                "/tmp/escape",
                "nested/path",
                "a\\b",
                "..",
                ".",
                "",
                "a_ctx_512\x00",
                "a_ctx_512\n",
                "%2e%2e%2fescape",
                "a_ctx_512/..",
            ):
                with self.subTest(run_id=run_id):
                    result = make_not_run_result(
                        run_id=run_id,
                        experiment_type="cli",
                        stop_reason="rejected",
                    )
                    with self.assertRaises(Exception):
                        write_result(out_dir=out, run_id=run_id, result=result)
            self.assertFalse((root / "escape").exists())
            self.assertFalse((root / "out" / "nested").exists())

    def test_write_result_and_emergency_stay_inside_out_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out = root / "out"
            result = make_not_run_result(
                run_id="a_ctx_512",
                experiment_type="cli",
                stop_reason="not_run",
            )
            path = write_result(out_dir=out, run_id="a_ctx_512", result=result)
            self.assertEqual(path.parent.resolve(), (out / "a_ctx_512").resolve())
            self.assertTrue(path.is_file())
            emergency = write_emergency_result(
                out_dir=out,
                run_id="a_ctx_1024",
                payload={"reason": "test"},
            )
            self.assertEqual(
                emergency.parent.resolve(), (out / "a_ctx_1024").resolve()
            )

    def test_symlinked_out_dir_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            real = root / "real"
            real.mkdir()
            link = root / "link"
            link.symlink_to(real)
            result = make_not_run_result(
                run_id="a_ctx_512",
                experiment_type="cli",
                stop_reason="not_run",
            )
            with self.assertRaises(Exception):
                write_result(out_dir=link, run_id="a_ctx_512", result=result)

    def test_symlinked_run_dir_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out = root / "out"
            outside = root / "outside"
            outside.mkdir()
            out.mkdir()
            (out / "a_ctx_512").symlink_to(outside)
            result = make_not_run_result(
                run_id="a_ctx_512",
                experiment_type="cli",
                stop_reason="not_run",
            )
            with self.assertRaises(Exception):
                write_result(out_dir=out, run_id="a_ctx_512", result=result)
            self.assertEqual(list(outside.iterdir()), [])

    def test_append_jsonl_rejects_symlink_fifo_and_escape(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out = root / "out"
            out.mkdir()
            target = root / "outside.jsonl"
            target.write_text("")
            (out / "runs.jsonl").symlink_to(target)
            with self.assertRaises(ValueError):
                append_jsonl(out / "runs.jsonl", valid_row("a_ctx_512"))
            self.assertEqual(target.read_text(), "")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fifo = root / "runs.jsonl"
            os.mkfifo(fifo)
            with self.assertRaises(ValueError):
                append_jsonl(fifo, valid_row("a_ctx_512"))

    def test_partial_publication_never_creates_jsonl_without_result_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out"
            row = make_not_run_result(
                run_id="a_ctx_512",
                experiment_type="cli",
                stop_reason="not_run",
            )
            with mock.patch(
                "run_experiment._write_new_file_at",
                side_effect=PreflightError("forced result failure"),
            ):
                with self.assertRaises(PreflightError):
                    write_result(
                        out_dir=out, run_id="a_ctx_512", result=row
                    )
            self.assertFalse((out / "runs.jsonl").exists())

        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out"
            row = make_not_run_result(
                run_id="a_ctx_512",
                experiment_type="cli",
                stop_reason="not_run",
            )
            with mock.patch(
                "run_experiment.append_jsonl",
                side_effect=ValueError("forced append failure"),
            ):
                with self.assertRaises(ValueError):
                    write_result(
                        out_dir=out, run_id="a_ctx_512", result=row
                    )
            self.assertTrue(
                (out / "a_ctx_512" / "result.json").is_file()
            )
            self.assertFalse((out / "runs.jsonl").exists())
            with self.assertRaises(PreflightError):
                write_result(out_dir=out, run_id="a_ctx_512", result=row)
            self.assertFalse((out / "runs.jsonl").exists())

    def test_existing_invalid_jsonl_blocks_append(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "runs.jsonl"
            path.write_text('{"run_id": "a_ctx_512"}\n', encoding="utf-8")
            with self.assertRaises(ValueError):
                append_jsonl(path, valid_row("a_ctx_1024"))
            self.assertEqual(len(path.read_text().splitlines()), 1)


if __name__ == "__main__":
    unittest.main()
