import hashlib
import json
import shutil
import unittest
import uuid

import chat_config
from scenario_runner import load_scenario, run_scenario


class ScenarioTest(unittest.TestCase):
    def setUp(self):
        self.run_id = f"unittest-{uuid.uuid4().hex}"
        self.state_root = chat_config.STATE_DIR / self.run_id

    def tearDown(self):
        shutil.rmtree(self.state_root, ignore_errors=True)

    def test_scenario_shape_and_antecedents(self):
        for name in ("scenario_mcp.json", "scenario_sqlite.json"):
            path = chat_config.SCENARIO_DIR / name
            data = load_scenario(path)
            controls = [item for item in data["messages"] if item.get("control_id")]
            self.assertEqual(len(data["messages"]), 15)
            self.assertEqual(len(controls), 5)
            self.assertEqual(len({item["control_id"] for item in controls}), 5)
            for item in controls:
                self.assertTrue(item["expected_chunk_id"].startswith("chk_"))
                self.assertTrue(item["expected_source"])
                self.assertTrue(item["expected_title"])
                self.assertTrue(item["expected_section"])
                self.assertTrue(item["relevance_rationale"])

    def test_control_antecedents_are_ordered(self):
        mcp = load_scenario(chat_config.SCENARIO_DIR / "scenario_mcp.json")
        by_index = {item["index"]: item for item in mcp["messages"]}
        self.assertIn("MultiMCPManager", by_index[6]["text"])
        self.assertNotIn("ToolRoute", by_index[6]["text"])
        self.assertIn("ToolRoute", by_index[8]["text"])
        self.assertEqual(by_index[7]["control_id"], "A-C2")
        sqlite = load_scenario(chat_config.SCENARIO_DIR / "scenario_sqlite.json")
        by_index = {item["index"]: item for item in sqlite["messages"]}
        self.assertIn("read_observations", by_index[2]["text"])
        self.assertNotIn("build_report", by_index[2]["text"])
        self.assertIn("build_report", by_index[6]["text"])
        self.assertEqual(by_index[3]["control_id"], "B-C1")

    def test_both_scenarios_offline(self):
        for name in ("scenario_mcp.json", "scenario_sqlite.json"):
            path = chat_config.SCENARIO_DIR / name
            before = hashlib.sha256(path.read_bytes()).hexdigest()
            result = run_scenario(path, run_id=self.run_id)
            after = hashlib.sha256(path.read_bytes()).hexdigest()
            self.assertEqual(before, after)
            self.assertEqual(result["history_messages"], 30)
            self.assertEqual(result["control_count"], 5)
            self.assertTrue(result["goal_retained_at_15"])
            self.assertEqual(result["metrics"]["rewrite_hit_count"], 5)
            self.assertGreaterEqual(result["metrics"]["original_hit_count"], 0)
            self.assertEqual(result["answered_source_coverage"], 1.0)
            self.assertEqual(result["errors"], 0)
            self.assertEqual(result["unsupported_quote_count"], 0)
            self.assertEqual(result["status"], "ok")


if __name__ == "__main__":
    unittest.main()
