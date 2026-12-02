import tempfile
import unittest
from pathlib import Path

from experiment import ExperimentConfig, RunExists, load_dataset, run_experiment
from llm_client import FakeLLM, LiveBudget, scripted_fake_answers
from tests.fakes import FakeReader, FakeRetriever


class ExperimentTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.questions = load_dataset()

    def test_offline_experiment_both_modes(self):
        with tempfile.TemporaryDirectory() as tmp:
            llm = FakeLLM(scripted_fake_answers(self.questions))
            run_dir, summary = run_experiment(
                questions=self.questions,
                reader=FakeReader(),
                embedder=object(),
                llm=llm,
                config=ExperimentConfig(
                    mode="both",
                    family="structural",
                    top_k=5,
                    results_dir=Path(tmp),
                    run_id="offline-test",
                ),
                retriever=FakeRetriever(),
            )
            self.assertTrue(run_dir.is_dir())
            self.assertEqual(summary["requests_planned"], 20)
            self.assertEqual(summary["requests_used"], 20)
            self.assertEqual(summary["no_rag_correct"], 0)
            self.assertEqual(summary["rag_correct"], 8)
            self.assertEqual(summary["generation_misses"], 11)
            self.assertEqual(summary["by_mode_errors"]["rag"]["generation_miss"], 1)
            self.assertEqual(summary["by_mode_errors"]["no-rag"]["generation_miss"], 10)
            self.assertEqual(summary["manual_review"], 1)
            self.assertEqual(summary["retrieval_misses"], 0)
            for name in ("config.json", "dataset.json", "retrieval.jsonl", "answers.jsonl",
                         "evaluation.json", "summary.json", "report.md"):
                self.assertTrue((run_dir / name).is_file(), name)

    def test_no_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = ExperimentConfig(
                mode="no-rag", family="structural", top_k=5,
                results_dir=Path(tmp), run_id="same",
            )
            run_experiment(
                questions=self.questions,
                reader=FakeReader(),
                embedder=object(),
                llm=FakeLLM(scripted_fake_answers(self.questions)),
                config=config,
                retriever=FakeRetriever(),
            )
            with self.assertRaises(RunExists):
                run_experiment(
                    questions=self.questions,
                    reader=FakeReader(),
                    embedder=object(),
                    llm=FakeLLM(scripted_fake_answers(self.questions)),
                    config=config,
                    retriever=FakeRetriever(),
                )

    def test_planned_request_budget(self):
        with self.assertRaises(Exception):
            LiveBudget(planned=41, hard_limit=40)


if __name__ == "__main__":
    unittest.main()
