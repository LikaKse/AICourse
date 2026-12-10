from __future__ import annotations

import unittest
from pathlib import Path

import config
import smoke


class SmokeTest(unittest.TestCase):
    def test_planned_runs(self) -> None:
        self.assertEqual(len(smoke.SMOKE_RUNS), 5)
        self.assertEqual(len({run["id"] for run in smoke.SMOKE_RUNS}), 5)
        for run in smoke.SMOKE_RUNS:
            self.assertIn(run["model_key"], config.MODEL_SPECS_BY_KEY)
            self.assertIn(run["context_size"], config.CONTEXTS)
            self.assertIn(run["prompt_id"], config.PROMPT_IDS)
            self.assertIn(run["top_k"], (1, 5))
            self.assertEqual(run["question_id"], "q01_mcp_servers")

    def test_command_uses_system_prompt_and_file(self) -> None:
        spec = config.MODEL_SPECS_BY_KEY["qwen2.5-0.5b-instruct-q4_k_m"]
        command = smoke.build_command(
            spec,
            prompt_file=Path("/tmp/prompt.txt"),
            system_prompt="SYS",
            context_size=1024,
        )
        self.assertIn("-sys", command)
        self.assertIn("SYS", command)
        self.assertIn("-f", command)
        self.assertIn("/tmp/prompt.txt", command)
        self.assertIn("-c", command)
        self.assertIn("1024", command)
        self.assertIn("-ngl", command)
        self.assertIn("0", command)
        self.assertEqual(command[0], str(config.LLAMA_CLI))

    def test_answer_offset_skips_whitespace(self) -> None:
        prompt = b"hello prompt"
        buffer = b"banner\n> hello prompt\nanswer"
        self.assertEqual(smoke.answer_offset(buffer, prompt), len(b"banner\n> hello prompt\n"))
        self.assertIsNone(smoke.answer_offset(b"no prompt", prompt))
        self.assertIsNone(smoke.answer_offset(b"hello prompt   ", prompt))

    def test_answer_offset_truncated_echo(self) -> None:
        prompt = b"very long prompt that was cut"
        buffer = b"> very long pro ... (truncated)\nanswer"
        self.assertEqual(
            smoke.answer_offset(buffer, prompt), len(b"> very long pro ... (truncated)\n")
        )

    def test_extract_answer_truncated_echo(self) -> None:
        stdout = (
            "banner\n> long prompt ... (truncated)\n\nAnswer [S1].\n\n"
            "[ Prompt: 1 t/s | Generation: 2 t/s ]\nExiting...\n"
        )
        self.assertEqual(
            smoke.extract_answer(stdout, "the full original long prompt text"),
            "Answer [S1].",
        )

    def test_extract_answer(self) -> None:
        stdout = (
            "banner\n> USER PROMPT\n\nОтвет [S1].\n\n[ Prompt: 1 t/s | Generation: 2 t/s ]\nExiting...\n"
        )
        self.assertEqual(smoke.extract_answer(stdout, "USER PROMPT"), "Ответ [S1].")

    def test_first_generation_offset_ignores_banner(self) -> None:
        prompt = b"USER PROMPT"
        buffer = (
            b"build      : b13044\nmodel      : x\navailable commands:\n"
            b"> USER PROMPT\n\x1b[0mAnswer [S1].\n"
        )
        normalized = smoke.strip_ansi_bytes(buffer.replace(b"\r\n", b"\n"))
        self.assertEqual(
            smoke.first_generation_offset(buffer, prompt),
            normalized.index(b"Answer [S1]."),
        )

    def test_first_generation_offset_ignores_timing_lines(self) -> None:
        prompt = b"USER PROMPT"
        buffer = b"> USER PROMPT\n\n[ Prompt: 1 t/s | Generation: 2 t/s ]\nExiting...\n"
        self.assertIsNone(smoke.first_generation_offset(buffer, prompt))
        self.assertIsNone(
            smoke.first_generation_offset(b"> USER PROMPT\n[ Pro", prompt)
        )

    def test_first_generation_offset_truncated_echo(self) -> None:
        prompt = b"the original long prompt"
        buffer = b"> partial ... (truncated)\n\x1b[0mAnswer"
        normalized = smoke.strip_ansi_bytes(buffer.replace(b"\r\n", b"\n"))
        self.assertEqual(
            smoke.first_generation_offset(buffer, prompt),
            normalized.index(b"Answer"),
        )

    def test_first_generation_offset_waits_for_partial_service(self) -> None:
        prompt = b"USER"
        self.assertIsNone(smoke.first_generation_offset(b"> USER\n[", prompt))
        self.assertIsNone(smoke.first_generation_offset(b"> USER\nEx", prompt))

    def test_ttft_validation(self) -> None:
        self.assertEqual(
            smoke.ttft_validation(
                100.0,
                returncode=0,
                timed_out=False,
                guard_stopped=False,
                completion_tokens=5,
                answer="ok",
            ),
            (True, None),
        )
        for kwargs, reason in (
            ({"returncode": 0, "timed_out": True, "guard_stopped": False, "completion_tokens": 5, "answer": "ok"}, "timeout"),
            ({"returncode": 0, "timed_out": False, "guard_stopped": True, "completion_tokens": 5, "answer": "ok"}, "guard_stop"),
            ({"returncode": 1, "timed_out": False, "guard_stopped": False, "completion_tokens": 5, "answer": "ok"}, "nonzero_exit"),
            ({"returncode": 0, "timed_out": False, "guard_stopped": False, "completion_tokens": 0, "answer": "ok"}, "no_completion_tokens"),
            ({"returncode": 0, "timed_out": False, "guard_stopped": False, "completion_tokens": 5, "answer": "  "}, "empty_answer"),
        ):
            valid, got = smoke.ttft_validation(100.0, **kwargs)
            self.assertFalse(valid)
            self.assertEqual(got, reason)
        self.assertEqual(
            smoke.ttft_validation(
                None,
                returncode=0,
                timed_out=False,
                guard_stopped=False,
                completion_tokens=5,
                answer="ok",
            ),
            (False, "no_candidate"),
        )

    def test_extract_answer_without_prompt_echo(self) -> None:
        self.assertEqual(smoke.extract_answer("no marker", "USER"), "")

    def test_refuses_without_approval(self) -> None:
        self.assertEqual(smoke.main([]), 2)

    def test_list_mode(self) -> None:
        self.assertEqual(smoke.main(["--list"]), 0)


if __name__ == "__main__":
    unittest.main()
