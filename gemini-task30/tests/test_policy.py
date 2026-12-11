from __future__ import annotations

import sys
import unittest
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
if str(PROJECT) not in sys.path:
    sys.path.insert(0, str(PROJECT))

from demo_queries import build_queries
from policy import Request, classify, detect_private, validate_local_answer


class PolicyTests(unittest.TestCase):
    def test_private_explicit_and_patterns(self) -> None:
        self.assertTrue(detect_private("Мой email student@example.com")[0])
        self.assertTrue(detect_private("телефон +7 900 000-00-00")[0])
        self.assertTrue(detect_private("ИНН 000000000000")[0])
        self.assertTrue(detect_private("пароль: demo")[0])
        self.assertFalse(detect_private("Столица Франции?")[0])

    def test_private_flag_and_detection_classify_private(self) -> None:
        self.assertEqual(classify("обычный текст", private_flag=True).category, "private")
        decision = classify("email student@example.com")
        self.assertTrue(decision.private)
        self.assertEqual(decision.category, "private")

    def test_complex_and_long_classification(self) -> None:
        complex_text = (
            "Проанализируй и сравни два подхода, объясни причины, "
            "предложи план и оцени риски."
        )
        self.assertIn(classify(complex_text).category, {"complex", "long_context"})
        long_text = "контекст " + "нейтральный текст " * 80
        self.assertEqual(classify(long_text).category, "long_context")

    def test_answer_validation(self) -> None:
        self.assertTrue(validate_local_answer("Что такое Python?", "Python — язык.").ok)
        self.assertFalse(validate_local_answer("Что такое Python?", "").ok)
        self.assertFalse(validate_local_answer("Что такое Python?", "Не могу ответить.").ok)
        self.assertFalse(validate_local_answer("Длинный вопрос " * 20, "ок").ok)

    def test_required_format(self) -> None:
        self.assertTrue(
            validate_local_answer("json", '{"ok": true}', required_format="json").ok
        )
        self.assertFalse(
            validate_local_answer("json", "not json", required_format="json").ok
        )
        self.assertTrue(
            validate_local_answer("list", "- one\n- two", required_format="list").ok
        )
        self.assertFalse(
            validate_local_answer("list", "one and two", required_format="list").ok
        )

    def test_demo_set_has_required_distribution(self) -> None:
        queries = build_queries()
        self.assertEqual(len(queries), 20)
        counts = {}
        for query in queries:
            counts[query.category] = counts.get(query.category, 0) + 1
        self.assertEqual(
            counts, {"simple": 6, "complex": 6, "private": 5, "long_context": 3}
        )
        self.assertEqual(sum(1 for q in queries if q.private), 1)
        # four more private requests are detected by policy patterns
        detected = sum(1 for q in queries if classify(q.text, private_flag=q.private).private)
        self.assertEqual(detected, 5)


if __name__ == "__main__":
    unittest.main()
