from __future__ import annotations

import sys
import unittest
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
if str(PROJECT) not in sys.path:
    sys.path.insert(0, str(PROJECT))

from cloud_provider import MockCloudProvider
from local_provider import MockLocalProvider
from policy import Request
from router import Router


class RouterTests(unittest.TestCase):
    def make_router(self, local_answer: str, cloud_answer: str = "Cloud answer with enough detail."):
        local = MockLocalProvider(default=local_answer)
        cloud = MockCloudProvider(default=cloud_answer)
        return Router(local, cloud, online=True), local, cloud

    def test_simple_valid_local_does_not_call_cloud(self) -> None:
        router, local, cloud = self.make_router("Париж.")
        result = router.handle(Request("S01", "Столица Франции?", category="simple"))
        self.assertTrue(result.local_validation.ok)
        self.assertEqual(result.final_provider, "local")
        self.assertFalse(result.cloud_attempted)
        self.assertEqual(cloud.calls, [])

    def test_simple_invalid_local_falls_back(self) -> None:
        router, local, cloud = self.make_router("Не могу ответить.")
        result = router.handle(Request("S02", "Сколько будет 2+2?", category="simple"))
        self.assertFalse(result.local_validation.ok)
        self.assertTrue(result.cloud_attempted)
        self.assertEqual(result.final_provider, "cloud")
        self.assertEqual(cloud.calls, ["S02"])

    def test_complex_fallback(self) -> None:
        router, local, cloud = self.make_router("коротко")
        request = Request(
            "C01",
            "Проанализируй и сравни два подхода, объясни причины и предложи план.",
            category="complex",
        )
        result = router.handle(request)
        self.assertEqual(result.final_provider, "cloud")
        self.assertTrue(result.cloud_attempted)

    def test_private_explicit_never_calls_cloud(self) -> None:
        router, local, cloud = self.make_router("Не могу ответить.")
        result = router.handle(
            Request("P01", "секретная заметка", private=True, category="private")
        )
        self.assertTrue(result.private)
        self.assertTrue(result.privacy_protected)
        self.assertFalse(result.cloud_attempted)
        self.assertEqual(result.final_provider, "local")
        self.assertEqual(cloud.calls, [])

    def test_private_pattern_never_calls_cloud(self) -> None:
        router, local, cloud = self.make_router("Не могу ответить.")
        result = router.handle(
            Request("P02", "email student@example.com", category="private")
        )
        self.assertTrue(result.private)
        self.assertFalse(result.cloud_attempted)
        self.assertEqual(cloud.calls, [])

    def test_offline_never_calls_cloud(self) -> None:
        local = MockLocalProvider(default="Не могу ответить.")
        cloud = MockCloudProvider()
        router = Router(local, cloud, online=False)
        result = router.handle(Request("C02", "Сложный вопрос " * 50))
        self.assertEqual(result.mode, "OFFLINE")
        self.assertFalse(result.cloud_attempted)
        self.assertEqual(cloud.calls, [])
        self.assertEqual(result.final_provider, "local")

    def test_cloud_unavailable_preserves_local(self) -> None:
        local = MockLocalProvider(default="Не могу ответить.")
        cloud = MockCloudProvider(fail=True)
        router = Router(local, cloud, online=True)
        result = router.handle(Request("S03", "Сколько дней в неделе?"))
        self.assertTrue(result.cloud_attempted)
        self.assertEqual(result.final_provider, "local")
        self.assertIn("cloud", result.cloud_error or "")

    def test_local_unavailable_private_is_error_and_no_cloud(self) -> None:
        local = MockLocalProvider(fail=True)
        cloud = MockCloudProvider()
        router = Router(local, cloud, online=True)
        result = router.handle(Request("P03", "пароль: demo", private=True))
        self.assertEqual(result.final_provider, "none")
        self.assertTrue(result.privacy_protected)
        self.assertFalse(result.cloud_attempted)
        self.assertEqual(cloud.calls, [])

    def test_local_unavailable_public_falls_back(self) -> None:
        local = MockLocalProvider(fail=True)
        cloud = MockCloudProvider(default="Cloud answer.")
        router = Router(local, cloud, online=True)
        result = router.handle(Request("S04", "Что такое Python?"))
        self.assertEqual(result.final_provider, "cloud")
        self.assertTrue(result.cloud_attempted)

    def test_offline_local_unavailable_reports_error(self) -> None:
        router = Router(MockLocalProvider(fail=True), MockCloudProvider(), online=False)
        result = router.handle(Request("S05", "Что такое Python?"))
        self.assertEqual(result.final_provider, "none")
        self.assertEqual(result.mode, "OFFLINE")
        self.assertFalse(result.cloud_attempted)
        self.assertTrue(result.local_error)

    def test_cloud_not_configured_preserves_local(self) -> None:
        local = MockLocalProvider(default="Не могу ответить.")
        router = Router(local, None, online=True)
        result = router.handle(Request("S06", "Сколько дней в неделе?"))
        self.assertEqual(result.final_provider, "local")
        self.assertFalse(result.cloud_attempted)
        self.assertIn("not configured", result.cloud_error or "")

    def test_result_safe_metadata_does_not_contain_answers(self) -> None:
        local = MockLocalProvider(default="Секретный локальный ответ")
        cloud = MockCloudProvider(default="Секретный облачный ответ")
        router = Router(local, cloud, online=True)
        result = router.handle(Request("P04", "ИНН 000000000000", private=True))
        meta = result.safe_metadata()
        self.assertNotIn("answer", meta)
        self.assertNotIn("Секретный", str(meta))


class SecurityRouterTests(unittest.TestCase):
    def test_private_never_reaches_cloud_even_if_local_fails(self) -> None:
        local = MockLocalProvider(fail=True)
        cloud = MockCloudProvider()
        router = Router(local, cloud, online=True)
        result = router.handle(Request("P05", "email test@example.com"))
        self.assertFalse(result.cloud_attempted)
        self.assertEqual(cloud.calls, [])
        self.assertTrue(result.privacy_protected)


if __name__ == "__main__":
    unittest.main()
