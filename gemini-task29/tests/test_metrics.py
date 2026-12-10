from __future__ import annotations

import unittest

import metrics

DAY27_LOG = """\
0.02.376.153 I slot print_timing: id  0 | task 0 | prompt eval time =     370.80 ms /    49 tokens (    7.57 ms per token,   132.15 tokens per second)
0.02.376.158 I slot print_timing: id  0 | task 0 |        eval time =    1182.81 ms /    48 tokens (   25.17 ms per token,    39.74 tokens per second)
0.02.376.160 I slot print_timing: id  0 | task 0 |       total time =    1553.61 ms /    97 tokens
"""


class MetricsTest(unittest.TestCase):
    def test_parse_day27_timing(self) -> None:
        parsed = metrics.parse_print_timing(DAY27_LOG)
        self.assertEqual(parsed["prompt_tokens"], 49)
        self.assertEqual(parsed["prompt_eval_ms"], 370.8)
        self.assertEqual(parsed["prompt_tokens_per_s"], 132.15)
        self.assertEqual(parsed["generated_tokens"], 48)
        self.assertEqual(parsed["eval_ms"], 1182.81)
        self.assertEqual(parsed["generation_tokens_per_s"], 39.74)
        self.assertEqual(parsed["total_ms"], 1553.61)
        self.assertIsNone(parsed["load_ms"])

    def test_missing_timing(self) -> None:
        parsed = metrics.parse_print_timing("no timings here")
        self.assertIsNone(parsed["prompt_tokens"])
        self.assertIsNone(parsed["generated_tokens"])

    def test_parse_free_percent(self) -> None:
        text = "System-wide memory free percentage: 72%"
        self.assertEqual(metrics.parse_free_percent(text), 72)
        self.assertIsNone(metrics.parse_free_percent("nothing"))

    def test_classify_stop(self) -> None:
        self.assertEqual(
            metrics.classify_stop(
                returncode=0, generated_tokens=192, max_output_tokens=192
            ),
            "max_tokens",
        )
        self.assertEqual(
            metrics.classify_stop(
                returncode=0, generated_tokens=10, max_output_tokens=192
            ),
            "eos",
        )
        self.assertEqual(
            metrics.classify_stop(
                returncode=1, generated_tokens=10, max_output_tokens=192
            ),
            "error",
        )
        self.assertEqual(
            metrics.classify_stop(
                returncode=0,
                generated_tokens=10,
                max_output_tokens=192,
                timed_out=True,
            ),
            "timeout",
        )
        self.assertEqual(
            metrics.classify_stop(
                returncode=0,
                generated_tokens=10,
                max_output_tokens=192,
                guard_stopped=True,
            ),
            "guard_stop",
        )

    def test_aggregate_quality(self) -> None:
        runs = [
            {"is_correct": True, "abstained": False, "forbidden_claims": [], "stop_reason": "eos"},
            {"is_correct": False, "abstained": True, "forbidden_claims": ["x"], "stop_reason": "max_tokens"},
        ]
        summary = metrics.aggregate_quality(runs)
        self.assertEqual(summary["total"], 2)
        self.assertEqual(summary["correct"], 1)
        self.assertEqual(summary["accuracy"], 0.5)
        self.assertEqual(summary["abstained"], 1)
        self.assertEqual(summary["forbidden_hits"], 1)
        self.assertEqual(summary["truncated"], 1)


if __name__ == "__main__":
    unittest.main()
