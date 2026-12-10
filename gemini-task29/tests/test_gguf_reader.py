from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import gguf
from tests.helpers import CHATML_TEMPLATE, build_gguf


class GgufReaderTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def test_reads_metadata_and_tensors(self) -> None:
        path = build_gguf(self.root / "model.gguf", tensor_types=(0, 8))
        info = gguf.read_gguf(path)

        self.assertEqual(info.version, 3)
        self.assertEqual(info.architecture, "qwen2")
        self.assertEqual(info.name, "fixture-model")
        self.assertEqual(info.file_type, 15)
        self.assertEqual(info.quantization, "MOSTLY_Q4_K_M")
        self.assertEqual(info.context_length, 2048)
        self.assertEqual(info.embedding_length, 64)
        self.assertEqual(info.block_count, 2)
        self.assertEqual(info.tokenizer_model, "gpt2")
        self.assertEqual(info.vocab_size, 2)
        self.assertEqual(info.bos_token_id, 1)
        self.assertEqual(info.eos_token_id, 2)
        self.assertFalse(info.add_bos_token)
        self.assertEqual(info.tensor_count, 2)
        self.assertEqual(info.parameter_count, 12)
        self.assertEqual(info.tensor_types, {"F32": 1, "Q8_0": 1})
        self.assertEqual(info.chat_template, CHATML_TEMPLATE)
        markers = gguf.chatml_markers(info.chat_template)
        self.assertTrue(markers["im_start"])
        self.assertTrue(markers["im_end"])
        self.assertTrue(markers["system_role"])
        self.assertGreater(info.data_offset, 0)

    def test_special_token_names(self) -> None:
        path = build_gguf(
            self.root / "special.gguf",
            vocab=("<|endoftext|>", "<|im_start|>", "<|im_end|>"),
        )
        info = gguf.read_gguf(path)
        self.assertEqual(info.bos_token, "<|im_start|>")
        self.assertEqual(info.eos_token, "<|im_end|>")
        self.assertEqual(info.padding_token, "<|endoftext|>")
        self.assertEqual(
            info.special_tokens,
            {"<|endoftext|>": 0, "<|im_start|>": 1, "<|im_end|>": 2},
        )

    def test_file_type_names(self) -> None:
        path = build_gguf(self.root / "q8.gguf", file_type=7)
        info = gguf.read_gguf(path)
        self.assertEqual(info.quantization, "MOSTLY_Q8_0")

    def test_missing_chat_template(self) -> None:
        path = build_gguf(self.root / "no-template.gguf", chat_template=None)
        info = gguf.read_gguf(path)
        self.assertIsNone(info.chat_template)
        self.assertIsNone(info.chat_template_sha256)

    def test_rejects_bad_magic(self) -> None:
        path = self.root / "bad.gguf"
        path.write_bytes(b"NOPE" + b"\x00" * 64)
        with self.assertRaises(gguf.GgufError):
            gguf.read_gguf(path)

    def test_rejects_unsupported_version(self) -> None:
        path = self.root / "v99.gguf"
        path.write_bytes(b"GGUF" + (99).to_bytes(4, "little") + b"\x00" * 64)
        with self.assertRaisesRegex(gguf.GgufError, "unsupported GGUF version"):
            gguf.read_gguf(path)

    def test_rejects_truncated_file(self) -> None:
        path = build_gguf(self.root / "truncated.gguf")
        data = path.read_bytes()
        path.write_bytes(data[: len(data) // 2])
        with self.assertRaises(gguf.GgufError):
            gguf.read_gguf(path)


if __name__ == "__main__":
    unittest.main()
