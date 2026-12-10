from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import settings
from llama_tokenizer import LlamaTokenizer, TokenizerError, parse_ids_output
from memory_guard import MemorySample, violation_reason
from metrics import preserved_groups
from models import FactGroup
from retrieval import dedupe_chunks
from tests.helpers import make_chunk, make_retrieved
from token_dry_run import _summary
from task21_reader import sha256_file


class M2UtilsTest(unittest.TestCase):
    def test_parse_ids_output(self) -> None:
        self.assertEqual(parse_ids_output("[1, 2, 3]\n"), [1, 2, 3])
        with self.assertRaises(TokenizerError):
            parse_ids_output("")
        with self.assertRaises(TokenizerError):
            parse_ids_output("not json")
        with self.assertRaises(TokenizerError):
            parse_ids_output("[]")
        with self.assertRaises(TokenizerError):
            parse_ids_output("[1, \"x\"]")

    def test_dedupe_by_source_and_offsets(self) -> None:
        chunk = make_chunk("c1")
        duplicate = make_chunk("c1-copy", text=chunk.text)
        items = [make_retrieved(chunk, rank=1), make_retrieved(duplicate, rank=2)]
        self.assertEqual(len(dedupe_chunks(items)), 1)

    def test_preserved_groups(self) -> None:
        chunk = make_chunk("c1", text="Локальная модель работает на компьютере.")
        groups = [
            FactGroup(id="a", all_of=("локальная", "компьютере")),
            FactGroup(id="b", all_of=("облачного",)),
        ]
        result = preserved_groups(groups, [make_retrieved(chunk)])
        self.assertTrue(result["a"])
        self.assertFalse(result["b"])

    def test_summary_counts_overflow_and_lost(self) -> None:
        rows = [
            {
                "question_id": "q1",
                "question_set": "control",
                "context_size": 1024,
                "top_k": 1,
                "context_overflow": False,
                "truncated": True,
                "dropped_tokens": 10,
                "prompt_tokens": 100,
                "could_lose_correct_answer": True,
            },
            {
                "question_id": "q2",
                "question_set": "trap",
                "context_size": 1024,
                "top_k": 1,
                "context_overflow": True,
                "truncated": True,
                "dropped_tokens": 0,
                "prompt_tokens": 0,
                "could_lose_correct_answer": None,
            },
        ]
        summary = _summary(rows, (1024,), (1,))
        self.assertEqual(summary["by_condition"]["1024/top1"]["fit"], 1)
        self.assertEqual(summary["by_condition"]["1024/top1"]["overflow"], 1)
        self.assertEqual(summary["overflow_questions"], ["q2"])
        self.assertEqual(summary["could_lose_correct_answer_questions"], ["q1"])

    def test_memory_guard_thresholds(self) -> None:
        base = MemorySample(
            swap_used_mb=100.0, swap_free_mb=1000.0, free_pages=100000, pressure_level=1
        )
        self.assertIsNone(
            violation_reason(
                base,
                MemorySample(100.0, 1000.0, 100000, 1),
            )
        )
        self.assertEqual(
            violation_reason(base, MemorySample(700.0, 1000.0, 100000, 1)),
            "swap_growth",
        )
        self.assertEqual(
            violation_reason(base, MemorySample(100.0, 100.0, 100000, 1)),
            "swap_exhausted",
        )
        self.assertEqual(
            violation_reason(base, MemorySample(100.0, 1000.0, 100, 1)),
            "low_free_pages",
        )
        self.assertEqual(
            violation_reason(base, MemorySample(100.0, 1000.0, 100000, 2)),
            "pressure_warning",
        )

    def test_tokenizer_paths_and_hashes(self) -> None:
        with tempfile.TemporaryDirectory(dir=settings.PROJECT_ROOT) as tmp:
            root = Path(tmp)
            model = root / "model.gguf"
            tokenizer = root / "llama-tokenize"
            model.write_bytes(b"model")
            tokenizer.write_bytes(b"tokenizer")
            tokenizer.chmod(0o755)
            instance = LlamaTokenizer(
                model_path=model,
                tokenizer_path=tokenizer,
                expected_model_sha256=sha256_file(model),
                expected_tokenizer_sha256=sha256_file(tokenizer),
                work_dir=root,
            )
            self.assertEqual(instance.calls, 0)
            with self.assertRaises(TokenizerError):
                LlamaTokenizer(
                    model_path=model,
                    tokenizer_path=tokenizer,
                    expected_model_sha256=sha256_file(model),
                    expected_tokenizer_sha256="0" * 64,
                    work_dir=root,
                )


if __name__ == "__main__":
    unittest.main()
