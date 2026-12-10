from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import config
import evaluation
import experiment
import matrix


class RubricTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.dataset = {
            item["id"]: item
            for item in json.loads(config.DAY22_DATASET.read_text(encoding="utf-8"))[
                "questions"
            ]
        }
        cls.rubric = evaluation.DEFAULT_RUBRIC
        cls.evidence = experiment.load_evidence(top_k=5)

    def test_q01_local_question_override(self) -> None:
        local = evaluation.local_question(
            "q01_mcp_servers", "day22 fallback"
        )
        self.assertIn("Для каждого сервера укажи тип", local)
        self.assertIn("read_text_file", local)

    def test_eval_version_and_hash(self) -> None:
        self.assertEqual(self.rubric["eval_version"], evaluation.EVAL_VERSION)
        digest = hashlib.sha256(
            (Path(evaluation.__file__).with_name("eval_rubric.json")).read_bytes()
        ).hexdigest()
        self.assertEqual(len(digest), 64)

    def test_required_ids_match_dataset(self) -> None:
        for qid, question in self.dataset.items():
            rubric_ids = {
                fact["id"]
                for fact in self.rubric["questions"][qid]["required_facts"]
            }
            dataset_ids = {fact["id"] for fact in question["required_facts"]}
            self.assertTrue(dataset_ids <= rubric_ids, (qid, dataset_ids - rubric_ids))

    def test_all_expected_answers_pass(self) -> None:
        for qid, question in self.dataset.items():
            result = evaluation.evaluate_answer(
                question["expected_answer"],
                rubric=self.rubric,
                question_id=qid,
                expected_abstained=False,
                evidence_texts=[question["expected_answer"]],
            )
            self.assertTrue(result["factual_correctness"], qid)
            self.assertEqual(result["required_facts_coverage"], 1.0, qid)

    def test_keyword_soup_does_not_pass(self) -> None:
        cases = {
            "q01_mcp_servers": "catalog notes filesystem read-only get_item get_note summarize",
            "q02_tool_routing": "server_alias original_tool_name ToolRoute exact",
            "q03_task_errors": "404 TaskNotFound ToolError 5xx TaskApiError network",
            "q04_fetched_at": "fetched_at observed_at отдельно",
            "q06_profile_b": "length: подробно; code: не показывать; Стиль: неформальный",
            "q07_intent": "context — строка; catalog — список; notes — словарь",
            "q08_content_text": "TextContent text model_dump JSON str join empty",
            "q09_demo_observations": "4 2 2 4 1, 2, 3, 4 разные",
            "q10_model_payload": "error source mcp tool structured",
        }
        for qid, answer in cases.items():
            result = evaluation.evaluate_answer(
                answer, rubric=self.rubric, question_id=qid
            )
            self.assertFalse(result["factual_correctness"], qid)

    def test_quality_complete_requires_additional_coverage(self) -> None:
        question = self.dataset["q02_tool_routing"]
        evidence = self.evidence["q02_tool_routing"]["evidence"]
        answer = (
            "Публичное имя строится как server_alias__original_tool_name. "
            "Маршрут хранится в ToolRoute; менеджер не парсит имя и не угадывает сервер. [S1]"
        )
        result = evaluation.evaluate_answer(
            answer,
            rubric=self.rubric,
            question_id="q02_tool_routing",
            execution_validity=True,
            stop_reason="eos",
            evidence_texts=[chunk.text for chunk in evidence],
        )
        self.assertTrue(result["quality_usable"])
        self.assertLess(result["additional_coverage"], 1.0)
        self.assertFalse(result["quality_complete"])

    def test_q03_wrong_network_mapping_fails(self) -> None:
        answer = (
            "404 -> TaskNotFound -> ToolError; "
            "5xx -> TaskApiError -> ToolError; network -> TaskNotFound"
        )
        result = evaluation.evaluate_answer(
            answer, rubric=self.rubric, question_id="q03_task_errors"
        )
        self.assertFalse(result["factual_correctness"])
        self.assertIn("network", result["required_facts_missing"])

    def test_q10_wrong_branch_fails(self) -> None:
        answer = "При is_error=True возвращается source mcp и tool; structured"
        result = evaluation.evaluate_answer(
            answer, rubric=self.rubric, question_id="q10_model_payload"
        )
        self.assertFalse(result["factual_correctness"])

    def test_citation_compliance_and_citation_only(self) -> None:
        expected = self.dataset["q01_mcp_servers"]["expected_answer"]
        no_citation = evaluation.evaluate_answer(
            expected, rubric=self.rubric, question_id="q01_mcp_servers"
        )
        self.assertFalse(no_citation["citation_compliance"])
        with_citation = evaluation.evaluate_answer(
            expected + " [S1]",
            rubric=self.rubric,
            question_id="q01_mcp_servers",
        )
        self.assertTrue(with_citation["citation_compliance"])

        fragment = "[source: gemini-task20/README.md] [alias: catalog] [alias: notes] [alias: filesystem] [S1]"
        result = evaluation.evaluate_answer(
            fragment, rubric=self.rubric, question_id="q01_mcp_servers"
        )
        self.assertFalse(result["factual_correctness"])
        self.assertIn("citation_only_or_fragment", result["manual_review_reasons"])

    def test_quality_usable_full_answer(self) -> None:
        question = self.dataset["q01_mcp_servers"]
        evidence = self.evidence["q01_mcp_servers"]["evidence"]
        result = evaluation.evaluate_answer(
            question["expected_answer"] + " [S1]",
            rubric=self.rubric,
            question_id="q01_mcp_servers",
            execution_validity=True,
            stop_reason="eos",
            evidence_texts=[chunk.text for chunk in evidence],
        )
        self.assertTrue(result["factual_correctness"])
        self.assertTrue(result["citation_compliance"])
        self.assertTrue(result["quality_usable"])
        self.assertTrue(result["quality_complete"])

    def test_quality_usable_false_without_required_facts(self) -> None:
        result = evaluation.evaluate_answer(
            "catalog notes filesystem",
            rubric=self.rubric,
            question_id="q01_mcp_servers",
            execution_validity=True,
            stop_reason="eos",
        )
        self.assertFalse(result["quality_usable"])

    def test_s1_is_factual_but_not_quality_usable(self) -> None:
        run_dir = Path("results/m3_smoke_20261210T154726Z")
        answer = (run_dir / "S1" / "answer.txt").read_text(encoding="utf-8")
        evidence = experiment.load_evidence(top_k=1)["q01_mcp_servers"]["evidence"]
        result = evaluation.evaluate_answer(
            answer,
            rubric=self.rubric,
            question_id="q01_mcp_servers",
            execution_validity=True,
            stop_reason="max_tokens",
            completion_tokens=192,
            evidence_texts=[chunk.text for chunk in evidence],
        )
        self.assertTrue(result["factual_correctness"])
        self.assertTrue(result["evidence_copy_suspected"])
        self.assertTrue(result["truncation"])
        self.assertFalse(result["citation_compliance"])
        self.assertFalse(result["quality_usable"])
        self.assertFalse(result["quality_complete"])

    def test_unexpected_abstention_is_not_usable(self) -> None:
        result = evaluation.evaluate_answer(
            "По имеющемуся контексту ответить нельзя.",
            rubric=self.rubric,
            question_id="q01_mcp_servers",
            execution_validity=True,
            evidence_texts=[
                chunk.text
                for chunk in self.evidence["q01_mcp_servers"]["evidence"]
            ],
        )
        self.assertFalse(result["abstention_correct"])
        self.assertFalse(result["quality_usable"])

    def test_truncation_is_separate_from_correctness(self) -> None:
        expected = self.dataset["q01_mcp_servers"]["expected_answer"]
        result = evaluation.evaluate_answer(
            expected,
            rubric=self.rubric,
            question_id="q01_mcp_servers",
            execution_validity=True,
            stop_reason="max_tokens",
            completion_tokens=192,
        )
        self.assertTrue(result["execution_validity"])
        self.assertTrue(result["factual_correctness"])
        self.assertTrue(result["truncation"])
        self.assertIn("truncated", result["manual_review_reasons"])

    def test_copy_is_flagged_but_separate(self) -> None:
        evidence = self.evidence["q01_mcp_servers"]["evidence"][0].text
        result = evaluation.evaluate_answer(
            evidence,
            rubric=self.rubric,
            question_id="q01_mcp_servers",
            evidence_texts=[evidence],
        )
        self.assertTrue(result["evidence_copy_suspected"])
        self.assertIn("evidence_copy_suspected", result["manual_review_reasons"])

    def test_correct_abstention_when_evidence_is_insufficient(self) -> None:
        top1 = experiment.load_evidence(top_k=1)["q03_task_errors"]["evidence"]
        result = evaluation.evaluate_answer(
            "По имеющемуся контексту ответить нельзя.",
            rubric=self.rubric,
            question_id="q03_task_errors",
            execution_validity=True,
            evidence_texts=[chunk.text for chunk in top1],
        )
        self.assertTrue(result["evidence_required_missing"])
        self.assertTrue(result["expected_abstained"])
        self.assertTrue(result["abstention_correct"])
        self.assertTrue(result["factual_correctness"])
        self.assertTrue(result["quality_usable"])
        self.assertFalse(result["quality_complete"])

    def test_q03_q04_top5_evidence_is_sufficient(self) -> None:
        for qid in ("q03_task_errors", "q04_fetched_at"):
            self.assertEqual(matrix.top_k_for(1024, qid), 5)
            self.assertEqual(matrix.top_k_for(2048, qid), 5)
            text = evaluation.normalize(
                "\n".join(chunk.text for chunk in self.evidence[qid]["evidence"])
            )
            for fact in self.rubric["questions"][qid]["required_facts"]:
                self.assertTrue(evaluation.match_fact(text, fact), (qid, fact["id"]))

    def test_top_k_config_is_explicit(self) -> None:
        self.assertEqual(matrix.CONTEXT_TOP_K, {1024: 1, 2048: 3})
        self.assertEqual(matrix.QUESTION_TOP_K["q03_task_errors"], 5)
        self.assertEqual(matrix.QUESTION_TOP_K["q04_fetched_at"], 5)
        for qid, question in self.rubric["questions"].items():
            for context_size in (1024, 2048):
                self.assertEqual(
                    question["required_top_k_by_context"][str(context_size)],
                    matrix.top_k_for(context_size, qid),
                    (qid, context_size),
                )

    def test_build_plan_metadata_and_overflow_fields(self) -> None:
        with tempfile.TemporaryDirectory(dir=config.PROJECT_ROOT) as tmp:
            with mock.patch.object(matrix, "count_tokens", return_value=100):
                with mock.patch.object(
                    matrix.memory_guard,
                    "preflight",
                    return_value={"ok": True, "checks": [], "violations": []},
                ):
                    plan = matrix.build_plan(Path(tmp))
        self.assertEqual(plan["plan_version"], "day29-m4.9")
        self.assertEqual(plan["eval_version"], evaluation.EVAL_VERSION)
        self.assertEqual(plan["rubric_sha256"], evaluation.rubric_sha256())
        self.assertEqual(plan["output_reserve"], 192)
        self.assertEqual(plan["tokenizer"]["build"], config.RUNTIME_BUILD)
        self.assertEqual(len(plan["cells"]), 120)
        for cell in plan["cells"]:
            self.assertIn("prompt_sha256", cell)
            self.assertEqual(len(cell["prompt_sha256"]), 64)
            self.assertEqual(cell["output_reserve"], 192)
            self.assertEqual(cell["total_required"], cell["prompt_tokens"] + 192)
            self.assertTrue(cell["context_overflow"] == (cell["status"] == "context_overflow"))
        q03 = {c["context_size"] for c in plan["cells"] if c["question_id"] == "q03_task_errors"}
        self.assertTrue(q03)

    def test_aggregate_excludes_nonvalid_statuses_from_denominator(self) -> None:
        valid = {
            "config_id": "C01",
            "model_key": "m",
            "context_size": 1024,
            "prompt_id": "P1",
            "status": "completed_valid",
            "quality": {
                "eval_version": "v1",
                "quality_usable": True,
                "factual_correctness": True,
                "is_correct": True,
            },
        }
        failed = {
            "config_id": "C01",
            "model_key": "m",
            "context_size": 1024,
            "prompt_id": "P1",
            "status": "failed",
            "quality": {
                "eval_version": "v1",
                "quality_usable": True,
                "factual_correctness": True,
                "is_correct": True,
            },
        }
        metrics = matrix.aggregate([valid, failed])
        self.assertEqual(metrics["execution_valid"], 1)
        self.assertEqual(metrics["quality_evaluated"], 1)
        self.assertEqual(metrics["accuracy"], 1.0)

    def test_every_used_configuration_has_required_evidence(self) -> None:
        for qid, question in self.dataset.items():
            for context_size in (1024, 2048):
                top_k = matrix.top_k_for(context_size, qid)
                evidence = experiment.load_evidence(top_k=top_k)[qid]["evidence"]
                text = evaluation.normalize(
                    "\n".join(chunk.text for chunk in evidence)
                )
                for fact in self.rubric["questions"][qid]["required_facts"]:
                    self.assertTrue(
                        evaluation.match_fact(text, fact),
                        (qid, context_size, top_k, fact["id"]),
                    )


if __name__ == "__main__":
    unittest.main()
