import unittest

from lexical_retrieval import LexicalIndex, extract_identifiers
from tests.fakes import chunk


class LexicalTest(unittest.TestCase):
    def setUp(self):
        self.chunks = [
            chunk("content", "def _content_text(result): return result.content", section="_content_text"),
            chunk("payload", "class MCPCallResult:\n    def to_model_payload(self): ...", section="MCPCallResult"),
            chunk("task", "404 TaskNotFound and 5xx TaskApiError -> ToolError", section="MCP-сервер"),
            chunk("filesystem", "Filesystem MCP 2.4.0\n--read-only --confine-roots workspace", section="Filesystem MCP 2.4.0"),
            chunk("other", "generic text about dictionaries and lists", source="other.md", section="Other"),
        ]
        self.index = LexicalIndex(self.chunks)

    def _top(self, query):
        return self.index.search(query, raw_k=3)[0].chunk.chunk_id

    def test_identifiers(self):
        self.assertIn("_content_text", extract_identifiers("Как _content_text работает?"))
        self.assertIn("MCPCallResult", extract_identifiers("MCPCallResult.to_model_payload"))
        self.assertIn("2.4.0", extract_identifiers("Версия 2.4.0?"))
        self.assertIn("--read-only", extract_identifiers("Что делает --read-only?"))

    def test_content_text_exact(self):
        self.assertEqual(self._top("Что делает _content_text в mcp_client.py?"), "content")

    def test_dotted_method_exact(self):
        self.assertEqual(self._top("Что возвращает MCPCallResult.to_model_payload?"), "payload")

    def test_error_identifier(self):
        self.assertEqual(self._top("TaskNotFound 5xx TaskApiError"), "task")

    def test_version_and_flag(self):
        self.assertEqual(self._top("Filesystem MCP 2.4.0 --read-only"), "filesystem")


if __name__ == "__main__":
    unittest.main()
