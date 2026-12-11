from __future__ import annotations

import sys
import unittest
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
if str(PROJECT) not in sys.path:
    sys.path.insert(0, str(PROJECT))

import cloud_provider
import config
import server


class ServerSecurityTests(unittest.TestCase):
    def test_private_blocked_before_key_or_network(self) -> None:
        called = {"value": False}

        def post(*args, **kwargs):
            called["value"] = True
            return 200, {"choices": [{"message": {"content": "must not happen"}}]}

        status, body, cloud_called = server.process_cloud(
            {"private": True, "text": "secret"},
            env={"CLOUD_API_KEY": "test-key-not-real"},
            post=post,
        )
        self.assertEqual(status, 403)
        self.assertFalse(cloud_called)
        self.assertFalse(called["value"])
        self.assertNotIn("secret", str(body))

    def test_missing_key_fails_closed_without_leak(self) -> None:
        status, body, cloud_called = server.process_cloud(
            {"text": "hello"}, env={"CLOUD_MOCK": "0"}
        )
        self.assertEqual(status, 503)
        self.assertFalse(cloud_called)
        self.assertIn("cloud_not_configured", body["error"])
        self.assertNotIn("test-key", str(body))

    def test_mock_mode_returns_mock_without_key(self) -> None:
        status, body, cloud_called = server.process_cloud(
            {"text": "hello"}, env={"CLOUD_MOCK": "1"}
        )
        self.assertEqual(status, 200)
        self.assertTrue(body.get("mock"))
        self.assertFalse(cloud_called)

    def test_upstream_error_redacts_key(self) -> None:
        key = "test-key-not-real-1234567890"

        def post(*args, **kwargs):
            return 500, {"error": f"upstream rejected {key}"}

        status, body, cloud_called = server.process_cloud(
            {"text": "hello"}, env={"CLOUD_API_KEY": key}, post=post
        )
        self.assertEqual(status, 502)
        self.assertTrue(cloud_called)
        self.assertNotIn(key, str(body))
        self.assertIn("[redacted]", body["error"])

    def test_successful_proxy_response_has_no_key(self) -> None:
        key = "test-key-not-real-1234567890"

        def post(url, body, headers, timeout):
            self.assertIn(key, headers.get("Authorization", ""))
            return 200, {
                "choices": [{"message": {"content": "Cloud answer."}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 4},
                "model": "test-model",
            }

        status, body, cloud_called = server.process_cloud(
            {"text": "hello"}, env={"CLOUD_API_KEY": key}, post=post
        )
        self.assertEqual(status, 200)
        self.assertTrue(cloud_called)
        self.assertNotIn(key, str(body))
        self.assertEqual(body["answer"], "Cloud answer.")

    def test_client_modules_do_not_define_api_key(self) -> None:
        self.assertFalse(hasattr(config, "CLOUD_API_KEY"))
        self.assertFalse(hasattr(cloud_provider, "CLOUD_API_KEY"))
        source = (PROJECT / "config.py").read_text(encoding="utf-8")
        self.assertNotIn("CLOUD_API_KEY", source)


if __name__ == "__main__":
    unittest.main()
