import unittest

from claim_audit import audit_claims, split_claims


class ClaimSplittingTest(unittest.TestCase):
    def test_version_not_split(self):
        claims = split_claims(
            "Версия 2.4.0 поддерживает --read-only. Затем проверь workspace."
        )
        self.assertEqual(len(claims), 2)
        self.assertIn("2.4.0", claims[0].text)
        self.assertIn("--read-only", claims[0].text)

    def test_decimal_not_split(self):
        claims = split_claims("Порог 0.55 не подходит. Нужен другой порог.")
        self.assertEqual(len(claims), 2)
        self.assertIn("0.55", claims[0].text)

    def test_date_not_split(self):
        claims = split_claims("Прогон 2026-11-17 завершён. Затем был отчёт.")
        self.assertEqual(len(claims), 2)
        self.assertIn("2026-11-17", claims[0].text)

    def test_abbreviation_not_split(self):
        claims = split_claims("Это важно, т.е. обязательно. Далее проверь тесты.")
        self.assertEqual(len(claims), 2)
        self.assertIn("т.е.", claims[0].text)
        claims2 = split_claims("Используй e.g. этот пример. Потом проверь.")
        self.assertEqual(len(claims2), 2)

    def test_path_not_split(self):
        claims = split_claims(
            "Файл gemini-task20/README.md содержит данные. Проверь его."
        )
        self.assertEqual(len(claims), 2)
        self.assertIn("gemini-task20/README.md", claims[0].text)

    def test_state_path_not_split(self):
        claims = split_claims(
            "Настройки лежат в state/user_profile.json. Они перечитываются."
        )
        self.assertEqual(len(claims), 2)
        self.assertIn("state/user_profile.json", claims[0].text)

    def test_filename_not_split(self):
        claims = split_claims("Открой README.md и mcp_client.py. Затем проверь.")
        self.assertEqual(len(claims), 2)
        self.assertIn("README.md", claims[0].text)
        self.assertIn("mcp_client.py", claims[0].text)

    def test_identifier_not_split(self):
        claims = split_claims(
            "Используй MCPCallResult и _content_text. Затем проверь is_error=True."
        )
        self.assertEqual(len(claims), 2)
        self.assertIn("MCPCallResult", claims[0].text)
        self.assertIn("_content_text", claims[0].text)

    def test_empty_or_short_no_artificial_claims(self):
        self.assertEqual(split_claims(""), [])
        self.assertEqual(split_claims("Ок."), [])

    def test_ambiguous_span_is_not_reviewable(self):
        from claim_audit import audit_claims

        claims = audit_claims(
            "Первое [S1] утверждение без опоры. Второе утверждение.",
            [],
        )
        self.assertTrue(claims)
        self.assertEqual(claims[0].auto_verdict_proxy, "not_reviewable")

    def test_claim_audit_marks_unsupported(self):
        claims = audit_claims(
            "Профиль D имеет style: формальный. Второе утверждение без цитаты.",
            [],
        )
        self.assertTrue(claims)
        self.assertTrue(all(claim.auto_verdict_proxy == "unsupported" for claim in claims))


if __name__ == "__main__":
    unittest.main()
