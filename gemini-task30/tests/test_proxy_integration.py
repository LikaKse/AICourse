from __future__ import annotations

import json
import sys
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
if str(PROJECT) not in sys.path:
    sys.path.insert(0, str(PROJECT))

from cloud_provider import ProxyCloudProvider
from policy import Request
from server import make_handler


class ProxyIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.server = ThreadingHTTPServer(
            ("127.0.0.1", 0), make_handler({"CLOUD_MOCK": "1", "CLOUD_MODEL": "mock"})
        )
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)

    def test_mock_proxy_roundtrip_has_no_secret(self) -> None:
        provider = ProxyCloudProvider(proxy_url=f"http://127.0.0.1:{self.port}")
        self.assertTrue(provider.health())
        response = provider.complete(Request("T01", "hello"))
        self.assertTrue(response.mock)
        self.assertTrue(response.text)

    def test_private_is_rejected_by_http_proxy(self) -> None:
        body = json.dumps({"private": True, "text": "secret"}).encode("utf-8")
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/cloud",
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(req, timeout=5)
        self.assertEqual(ctx.exception.code, 403)
        self.assertNotIn(b"secret", ctx.exception.read())


if __name__ == "__main__":
    unittest.main()
