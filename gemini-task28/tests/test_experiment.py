from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import settings
from backends import FakeBackend
from context_manager import ContextManager
from datasets import load_bundle
from experiment import ExperimentConfig, RunExists, run_experiment
from pipeline import AllowAllGate, RAGPipeline
from retrieval import StaticRetriever
from task21_reader import Task21Reader
from tests.helpers import make_chunk, make_retrieved, model_json, quote


class ExperimentTest(unittest.TestCase):
    def test_results_are_saved_and_not_overwritten(self) -> None:
        bundle = load_bundle()
        chunk = make_chunk()
        retrieved = [make_retrieved(chunk)]
        response = model_json("Ответ [S1].", [quote(chunk.text, "S1")])
        backend = FakeBackend(
            {
                item.id: response
                for item in list(bundle.control) + list(bundle.traps)
            }
        )
        pipeline = RAGPipeline(
            retriever=StaticRetriever({}, default=retrieved),
            context_manager=ContextManager(
                context_size=2048,
                max_output_tokens=192,
                safety_margin=128,
            ),
            backend=backend,
            gate=AllowAllGate(),
        )
        reader = Task21Reader()
        try:
            with tempfile.TemporaryDirectory(dir=settings.PROJECT_ROOT) as tmp:
                results_dir = Path(tmp)
                config = ExperimentConfig(
                    run_id="run_test",
                    results_dir=results_dir,
                    top_k=1,
                )
                run_dir, summary = run_experiment(
                    control=list(bundle.control),
                    traps=list(bundle.traps),
                    pipeline=pipeline,
                    config=config,
                    reader=reader,
                    dataset_info={
                        "control_sha256": bundle.control_sha256,
                        "trap_sha256": bundle.trap_sha256,
                    },
                )
                self.assertTrue((run_dir / "config.json").is_file())
                self.assertTrue((run_dir / "results.jsonl").is_file())
                self.assertTrue((run_dir / "summary.json").is_file())
                self.assertTrue((run_dir / "report.md").is_file())
                lines = [
                    line
                    for line in (run_dir / "results.jsonl").read_text(encoding="utf-8").splitlines()
                    if line.strip()
                ]
                self.assertEqual(len(lines), 15)
                saved = json.loads((run_dir / "summary.json").read_text(encoding="utf-8"))
                self.assertEqual(saved["control"]["questions"], 10)
                self.assertEqual(saved["traps"]["questions"], 5)
                self.assertGreater(saved["control"]["prompt_tokens_total"], 0)
                with self.assertRaises(RunExists):
                    run_experiment(
                        control=list(bundle.control),
                        traps=list(bundle.traps),
                        pipeline=pipeline,
                        config=config,
                    )
        finally:
            reader.close()


if __name__ == "__main__":
    unittest.main()
