import unittest

from models25 import ChatMessage, TaskMemorySnapshot
from query_rewrite import RuleBasedQueryRewriter, SAFE_INTENT_TERMS, tokenize


def msg(text, role="user", no=1):
    return ChatMessage(role=role, text=text, message_no=no)


class QueryRewriteTest(unittest.TestCase):
    def setUp(self):
        self.r = RuleBasedQueryRewriter()

    def test_what_is_sqlite_is_standalone(self):
        rw = self.r.rewrite("Что такое SQLite?")
        self.assertEqual(rw.mode, "standalone")
        self.assertEqual(rw.search_query, "Что такое SQLite?")

    def test_full_question_not_rewritten(self):
        rw = self.r.rewrite("Как настроить MCP-сервер?")
        self.assertEqual(rw.mode, "standalone")
        self.assertEqual(rw.search_query, rw.original)

    def test_sqlite_in_prod_is_contextual(self):
        rw = self.r.rewrite("А SQLite в проде так же?", [msg("Что такое SQLite?")])
        self.assertEqual(rw.mode, "contextual")
        self.assertIn("SQLite", rw.search_query)
        self.assertIn("production", rw.search_query)

    def test_how_to_setup_this_with_topic(self):
        rw = self.r.rewrite("А как это настроить?", [msg("Настроим MCP-сервер.")])
        self.assertEqual(rw.mode, "contextual")
        self.assertIn("MCP-сервер", rw.search_query)
        self.assertEqual(rw.original, "А как это настроить?")

    def test_how_to_setup_this_without_topic_is_unresolved(self):
        rw = self.r.rewrite("А как это настроить?")
        self.assertEqual(rw.mode, "unresolved")
        self.assertEqual(rw.search_query, rw.original)

    def test_topic_switch_uses_latest_topic(self):
        history = [
            msg("Что такое SQLite?", no=1),
            msg("Теперь про MCP-сервер.", no=2),
        ]
        rw = self.r.rewrite("А как это настроить?", history)
        self.assertEqual(rw.mode, "contextual")
        self.assertIn("MCP", rw.search_query)
        self.assertNotIn("SQLite", rw.search_query)

    def test_ambiguous_two_topics_in_last_message(self):
        rw = self.r.rewrite("А как это настроить?", [msg("SQLite и MCPCallResult")])
        self.assertEqual(rw.mode, "unresolved")
        self.assertEqual(rw.search_query, rw.original)

    def test_no_invented_terms(self):
        history = [msg("Настроим MCP-сервер.")]
        rw = self.r.rewrite("А как это настроить?", history)
        history_tokens = {
            token for item in history for token in tokenize(item.text)
        }
        self.assertIn("MCP-сервер".casefold(), history_tokens)
        for term in rw.added_terms:
            self.assertTrue(
                term.casefold() in history_tokens or term in SAFE_INTENT_TERMS,
                term,
            )

    def test_identifiers_and_versions_preserved(self):
        rw = self.r.rewrite("Что такое 2.4.0?")
        self.assertEqual(rw.mode, "standalone")
        self.assertIn("2.4.0", rw.search_query)

    def test_standalone_not_rewritten_even_with_history(self):
        history = [msg("Что такое SQLite?")]
        rw = self.r.rewrite("Как работает relevance gate?", history)
        self.assertEqual(rw.mode, "standalone")
        self.assertEqual(rw.search_query, "Как работает relevance gate?")


if __name__ == "__main__":
    unittest.main()
