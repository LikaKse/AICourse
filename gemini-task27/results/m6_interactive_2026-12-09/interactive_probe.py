#!/usr/bin/env python3
"""M6 interactive CLI check with the real Qwen2.5-0.5B model.

Sequence (one generation at a time):
  1. prompt 1 -> streamed answer -> [done]
  2. prompt 2 -> streamed answer -> [done]
  3. prompt 3 -> start streaming -> SIGINT -> [cancelled] -> prompt returns
  4. /exit -> clean exit

Records timestamped output, per-turn metrics lines, peak llama-cli RSS and
swap before/after.
"""

from __future__ import annotations

import codecs
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[1]

PROMPT_1 = "Что такое локальная языковая модель? Ответь одним предложением."
PROMPT_2 = "Назови два преимущества локальных языковых моделей. Ответь кратко."
PROMPT_3 = "Расскажи, что такое машинное обучение."

CMD = [
    sys.executable,
    "-B",
    str(ROOT / "main.py"),
    "--allow-model-run",
    "--backend",
    "cli",
    "--context-size",
    "1024",
    "--threads",
    "2",
    "--batch-size",
    "64",
    "--max-tokens",
    "48",
    "--timeout",
    "30",
]

T0 = time.monotonic()


def rel() -> float:
    return round(time.monotonic() - T0, 3)


def sh(argv: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(argv, capture_output=True, text=True)


def swap_used_mb() -> float:
    out = sh(["sysctl", "-n", "vm.swapusage"]).stdout
    match = re.search(r"used = ([\d.,]+)M", out)
    if not match:
        raise RuntimeError(f"cannot parse swap usage: {out!r}")
    return float(match.group(1).replace(",", "."))


def free_percent() -> int | None:
    proc = sh(["memory_pressure"])
    match = re.search(
        r"System-wide memory free percentage: (\d+)%",
        proc.stdout + proc.stderr,
    )
    return int(match.group(1)) if match else None


def llama_cli_rss_kb() -> int:
    proc = sh(["ps", "-Ao", "pid=,rss=,comm="])
    total = 0
    for line in proc.stdout.splitlines():
        parts = line.strip().split(None, 2)
        if len(parts) == 3 and parts[2].rsplit("/", 1)[-1] == "llama-cli":
            total += int(parts[1])
    return total


class Reader(threading.Thread):
    def __init__(self, stream, name: str, events: list, lock: threading.Lock) -> None:
        super().__init__(name=f"m6-{name}-reader", daemon=True)
        self.fd = stream.fileno()
        self.name = name
        self.events = events
        self.lock = lock
        self.text = ""
        self._decoder = codecs.getincrementaldecoder("utf-8")("replace")

    def snapshot(self) -> str:
        with self.lock:
            return self.text

    def run(self) -> None:
        while True:
            chunk = os.read(self.fd, 4096)
            if not chunk:
                break
            text = self._decoder.decode(chunk)
            if not text:
                continue
            with self.lock:
                self.text += text
                self.events.append({"t": rel(), "stream": self.name, "text": text})


def main() -> int:
    if sh(["pgrep", "-x", "llama-cli"]).returncode == 0:
        raise SystemExit("refusing to run: llama-cli already active")

    events: list[dict] = []
    lock = threading.Lock()
    swap_before = swap_used_mb()
    free_before = free_percent()
    peak = {"rss_kb": 0}
    stop = threading.Event()

    def sampler() -> None:
        while not stop.is_set():
            peak["rss_kb"] = max(peak["rss_kb"], llama_cli_rss_kb())
            stop.wait(0.1)

    proc = subprocess.Popen(
        CMD,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        shell=False,
    )
    assert proc.stdin is not None and proc.stdout is not None and proc.stderr is not None
    out_reader = Reader(proc.stdout, "stdout", events, lock)
    err_reader = Reader(proc.stderr, "stderr", events, lock)
    out_reader.start()
    err_reader.start()
    sampler_thread = threading.Thread(target=sampler, name="m6-rss", daemon=True)
    sampler_thread.start()

    def send(text: str) -> None:
        assert proc.stdin is not None
        proc.stdin.write((text + "\n").encode())
        proc.stdin.flush()

    def wait_stdout(predicate, timeout: float, label: str) -> str:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            text = out_reader.snapshot()
            if predicate(text):
                return text
            time.sleep(0.02)
        raise TimeoutError(f"timeout waiting for {label}")

    def wait_stderr(predicate, timeout: float, label: str) -> str:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            text = err_reader.snapshot()
            if predicate(text):
                return text
            time.sleep(0.02)
        raise TimeoutError(f"timeout waiting for {label}")

    summary: dict = {
        "date_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "command": CMD[1:],
        "prompts": [PROMPT_1, PROMPT_2, PROMPT_3],
        "swap_before_mb": swap_before,
        "memory_free_percent_before": free_before,
        "turns": [],
    }
    exit_code = None
    try:
        wait_stdout(lambda t: "Interactive mode." in t, 15, "startup")
        wait_stdout(lambda t: t.endswith("> "), 10, "initial prompt")

        for index, prompt in enumerate((PROMPT_1, PROMPT_2), start=1):
            send(prompt)
            sent_at = rel()
            wait_stdout(
                lambda t, n=index: t.count("[model] Streaming output...") >= n,
                20,
                f"streaming marker turn {index}",
            )
            marker_at = rel()
            marker = "[model] Streaming output..."
            marker_pos = out_reader.snapshot().rindex(marker) + len(marker)
            wait_stdout(
                lambda t, pos=marker_pos: len(t[pos:].lstrip("\n")) > 0,
                20,
                f"first answer text turn {index}",
            )
            first_text_at = rel()
            wait_stdout(
                lambda t, n=index: t.count("[done]") >= n,
                40,
                f"done turn {index}",
            )
            done_at = rel()
            text = out_reader.snapshot()
            metrics_matches = re.findall(r"\[metrics\] [^\n]+", text)
            answers = re.findall(
                r"\[model\] Streaming output\.\.\.\n(.*?)\n\n\[done\]", text, re.S
            )
            summary["turns"].append(
                {
                    "turn": index,
                    "prompt": prompt,
                    "sent_at_s": sent_at,
                    "streaming_marker_at_s": marker_at,
                    "first_answer_text_at_s": first_text_at,
                    "done_at_s": done_at,
                    "streaming_visible_before_done_s": round(done_at - first_text_at, 3),
                    "answer": answers[-1].strip() if answers else None,
                    "metrics": metrics_matches[-1] if metrics_matches else None,
                }
            )
            # The interactive loop prints the next "> " as soon as a prompt is
            # submitted, so it is already blocked on input when [done] arrives.

        # Turn 3: cancel an active generation with Ctrl+C (SIGINT to Python only).
        send(PROMPT_3)
        cancel_started = rel()
        wait_stdout(lambda t: t.count("[model] Streaming output...") >= 3, 20, "turn 3 streaming")
        time.sleep(0.7)
        proc.send_signal(signal.SIGINT)
        try:
            wait_stderr(lambda t: "[cancelled]" in t, 15, "cancelled marker")
            cancel_marker_at = rel()
            wait_stdout(lambda t: t.endswith("> "), 15, "prompt after cancel")
            cancel_prompt_at = rel()
            summary["cancel"] = {
                "prompt": PROMPT_3,
                "started_at_s": cancel_started,
                "cancelled_at_s": cancel_marker_at,
                "prompt_returned_at_s": cancel_prompt_at,
                "ok": True,
            }
        except TimeoutError as exc:
            summary["cancel"] = {
                "prompt": PROMPT_3,
                "ok": False,
                "error": str(exc),
            }

        send("/exit")
        exit_code = proc.wait(timeout=20)
    finally:
        stop.set()
        sampler_thread.join(timeout=2.0)
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)
        out_reader.join(timeout=2.0)
        err_reader.join(timeout=2.0)

    stdout_text = out_reader.snapshot()
    stderr_text = err_reader.snapshot()
    (OUT / "stdout.txt").write_text(stdout_text, encoding="utf-8")
    (OUT / "stderr.txt").write_text(stderr_text, encoding="utf-8")
    (OUT / "events.jsonl").write_text(
        "\n".join(json.dumps(event, ensure_ascii=False) for event in events) + "\n",
        encoding="utf-8",
    )

    summary.update(
        {
            "exit_code": exit_code,
            "done_count": stdout_text.count("[done]"),
            "metrics_count": stdout_text.count("[metrics]"),
            "cancelled_count": stderr_text.count("[cancelled]"),
            "model_busy_count": (stdout_text + stderr_text).count("Model is busy"),
            "worker_error_present": "[worker-error]" in stderr_text,
            "peak_rss_kb": peak["rss_kb"],
            "peak_rss_mib": round(peak["rss_kb"] / 1024, 2),
            "swap_after_mb": swap_used_mb(),
            "memory_free_percent_after": free_percent(),
            "leftover_pids": sh(["pgrep", "-x", "llama-cli"]).stdout.strip(),
        }
    )
    (OUT / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if exit_code == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
