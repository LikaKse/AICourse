import shutil
import unittest
import uuid

import chat_config
from clients.memory_client import MemoryWorkerClient
from ipc import IPCError
from task_memory import TaskMemory


class TaskMemoryTest(unittest.TestCase):
    def setUp(self):
        self.state = chat_config.STATE_DIR / f"test_memory_{uuid.uuid4().hex}"
        self.client = MemoryWorkerClient(state_dir=self.state)
        self.memory = TaskMemory(self.client, task_id="test-task")
        self.memory.open()
        self.no = 0

    def tearDown(self):
        try:
            self.memory.close()
        finally:
            shutil.rmtree(self.state, ignore_errors=True)

    def update(self, text, assistant=None):
        self.no += 1
        return self.memory.update_from_message(
            text,
            assistant_text=assistant,
            message_no=self.no,
            timestamp=f"2026-12-05T00:{self.no:02d}:00+00:00",
        )

    def test_goal_and_status(self):
        snapshot = self.update("Хочу понять, как работает SQLite.")
        self.assertIn("SQLite", snapshot.goal)
        self.assertEqual(snapshot.status, "in_progress")

    def test_constraints_deduplicated(self):
        self.update("Ограничение: без Docker.")
        self.update("Ограничение: без Docker.")
        snapshot = self.memory.snapshot()
        self.assertEqual(sum("Docker" in item for item in snapshot.constraints), 1)

    def test_clarification_confirmed(self):
        snapshot = self.update(
            "уточняю: проект MCP",
            assistant="Уточните, какой проект?",
        )
        self.assertTrue(snapshot.clarifications)
        self.assertEqual(snapshot.clarifications[0]["answer"], "проект MCP")

    def test_assistant_proposal_not_confirmed(self):
        self.update("Ассистент предложил использовать Redis.")
        snapshot = self.memory.snapshot()
        self.assertFalse(snapshot.constraints)
        self.assertFalse(snapshot.clarifications)

    def test_status_blocked(self):
        self.update("Хочу разобраться.")
        snapshot = self.update("статус: blocked")
        self.assertEqual(snapshot.status, "blocked")

    def test_goal_retained_after_15(self):
        self.update("Хочу разобраться в MCP-оркестрации.")
        for index in range(2, 15):
            self.update(f"Сообщение {index} про MCP.")
        final = self.update("Зафиксируй цель: разобраться в MCP-оркестрации.")
        self.assertIn("MCP", final.goal)
        self.assertIn("MCP", self.memory.snapshot().goal)

    def test_goal_can_change_only_explicitly(self):
        self.update("Хочу понять SQLite.")
        self.update("Что такое SQLite?")
        self.assertEqual(self.memory.snapshot().goal, "понять SQLite")
        final = self.update("новая цель: понять MCP")
        self.assertEqual(final.goal, "понять MCP")

    def test_state_path_outside_day25_rejected(self):
        client = MemoryWorkerClient(state_dir=chat_config.PROJECT_ROOT.parent / "outside")
        try:
            with self.assertRaises(IPCError):
                client.open()
        finally:
            client.close()


if __name__ == "__main__":
    unittest.main()
