"""Тестовый worker, который не отвечает вовремя."""

import json
import sys
import time

for line in sys.stdin:
    request = json.loads(line)
    time.sleep(2)
    sys.stdout.write(json.dumps({"id": request.get("id"), "ok": True, "result": {}}) + "\n")
    sys.stdout.flush()
