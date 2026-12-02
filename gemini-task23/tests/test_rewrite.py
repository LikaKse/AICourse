import unittest

from models import EvidenceGroup, FactGroup, Question
from query_rewrite import FakeRewriter


def q(text, expected="POISON expected", facts=(("x", ("POISON_FACT",)),), anchors=("POISON_ANCHOR",)):
    return Question(
        id="q",
        category="test",
        question=text,
        expected_answer=expected,
        expected_source="POISON_SOURCE",
        expected_section="POISON_SECTION",
        evidence_groups=(EvidenceGroup("g", all_of=anchors),),
        required_facts=tuple(FactGroup(i, all_of=a) for i, a in facts),
    )


class RewriteTest(unittest.TestCase):
    def test_uses_only_question_and_preserves_original(self):
        rewriter = FakeRewriter()
        question = q("Что возвращает MCPCallResult.to_model_payload?")
        result = rewriter.rewrite(question)
        self.assertEqual(result.original, question.question)
        self.assertIn("MCPCallResult", result.rewritten)
        self.assertIn("to_model_payload", result.rewritten)
        self.assertNotIn("POISON", result.rewritten)

    def test_profile_rule(self):
        result = FakeRewriter().rewrite(q("Какие настройки у профиля B?"))
        self.assertIn("Профиль B", result.rewritten)
        self.assertNotIn("POISON", result.rewritten)

    def test_identifier_query(self):
        result = FakeRewriter().rewrite(q("Что делает _content_text?"))
        self.assertIn("_content_text", result.rewritten)


if __name__ == "__main__":
    unittest.main()
