import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import context_sweep  # noqa: E402
from context_sweep import validate_context_sequence  # noqa: E402


class ContextSweepTest(unittest.TestCase):
    def test_full_sequence_is_valid(self):
        self.assertIsNone(validate_context_sequence([512, 1024, 2048, 4096, 8192]))

    def test_contiguous_prefix_is_valid(self):
        self.assertIsNone(validate_context_sequence([512]))
        self.assertIsNone(validate_context_sequence([512, 1024]))
        self.assertIsNone(validate_context_sequence([512, 1024, 2048, 4096]))

    def test_skipping_or_starting_late_is_rejected(self):
        self.assertEqual(
            validate_context_sequence([512, 2048]),
            "context_sequence_must_be_contiguous_from_512",
        )
        self.assertEqual(
            validate_context_sequence([1024]),
            "context_sequence_must_be_contiguous_from_512",
        )
        self.assertEqual(
            validate_context_sequence([512, 1024, 8192]),
            "context_sequence_must_be_contiguous_from_512",
        )
        self.assertEqual(validate_context_sequence([]), "contexts_empty")

    def test_plan_stores_tokenizer_and_model_provenance(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            prompt = root / "prompt.txt"
            prompt.write_text("hello", encoding="utf-8")
            manifest = root / "manifest.json"
            manifest.write_text("{}", encoding="utf-8")
            out = root / "plan.json"
            files = SimpleNamespace(
                hashes=("a" * 64,),
                primary_path=root / "model.gguf",
            )
            model = {
                "model_id": "qwen2.5-1.5b-q4_k_m",
                "revision": "rev",
            }
            manifest_data = {
                "tokenizer_name": "qwen",
                "tokenizer_version": "1",
                "tokenizer_binary_sha256": "b" * 64,
            }
            argv = [
                "context_sweep.py",
                "--role",
                "A",
                "--model-dir",
                str(root),
                "--prompt",
                str(prompt),
                "--tokenizer",
                str(root / "tokenizer"),
                "--tokenizer-manifest",
                str(manifest),
                "--out",
                str(out),
            ]
            with mock.patch.object(sys, "argv", argv), mock.patch.object(
                context_sweep, "load_config", return_value={}
            ), mock.patch.object(
                context_sweep, "find_model", return_value=model
            ), mock.patch.object(
                context_sweep, "verify_model_files", return_value=files
            ), mock.patch.object(
                context_sweep, "verify_manifest", return_value=manifest_data
            ), mock.patch.object(
                context_sweep, "count_prompt_tokens", return_value=10
            ), redirect_stdout(io.StringIO()):
                code = context_sweep.main()
            self.assertEqual(code, 0)
            payload = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(payload["tokenizer_name"], "qwen")
            self.assertEqual(payload["tokenizer_version"], "1")
            self.assertEqual(payload["tokenizer_binary_sha256"], "b" * 64)
            self.assertEqual(payload["model_id"], "qwen2.5-1.5b-q4_k_m")
            self.assertEqual(payload["model_file_sha256"], ["a" * 64])
            self.assertTrue(payload["tokenizer_manifest_sha256"])
            self.assertEqual(payload["rows"][0]["prompt_tokens_actual"], 10)


if __name__ == "__main__":
    unittest.main()
