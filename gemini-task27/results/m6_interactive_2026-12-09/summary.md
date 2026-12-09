# M6 interactive console — Qwen2.5-0.5B (real model)

Date: 2026-12-09T10:18:56Z
Command: `python3 -B main.py --allow-model-run --backend cli
--context-size 1024 --threads 2 --batch-size 64 --max-tokens 48 --timeout 30`
Runtime: llama.cpp b13044, commit `d9fdc03b8`, macOS x86_64

Driven with piped stdin (no terminal echo); output is streamed and timestamped
by the harness. One generation at a time.

## Scenario results

| Step | Result |
|---|---|
| Startup | `Interactive mode.` and prompt printed |
| Turn 1: "Что такое локальная языковая модель?…" | streamed answer, `[done] wall=2.59s exit=0`, metrics line |
| Turn 2: "Назови два преимущества…" after turn 1 | accepted, streamed answer, `[done] wall=2.53s exit=0`, metrics line |
| Ctrl+C during turn 3 | `[cancelled]`, prompt returned in 0.037 s, loop stayed usable |
| `/exit` | clean exit code 0 |
| "Model is busy" | 0 occurrences (requests were strictly sequential) |
| `[worker-error]` | absent |
| Leftover `llama-cli` | none |

## Per-turn metrics

| Turn | Prompt tokens | Generated tokens | Prompt tok/s | Gen tok/s | Wall |
|---:|---:|---:|---:|---:|---:|
| 1 | 49 | 48 | 128.2 | 37.5 | 2.59 s |
| 2 | 54 | 48 | 144.5 | 39.1 | 2.53 s |

Turn 1 answer:

> Локальная языковая модель - это специализированный алгоритм или модель, которая
> обучается на данных конкретного языка, чтобы предсказывать или обрабатывать
> текстовые сообщения в

Turn 2 answer (truncated at 48 tokens):

> Локальные языковые моделлы имеют следующие преимущества:
>
> 1. Простота обучения: Они могут обучаться быстро и эффективно, что делает их
> более доступными для использования.
>
> 2. Отсут

## Streaming evidence

Timestamps from `summary.json` / `events.jsonl`:

- Turn 1: first answer text 3.240 s, `[done]` 3.330 s → visible 0.09 s before completion.
- Turn 2: first answer text 5.019 s, `[done]` 5.885 s → visible 0.866 s before completion.
- Turn 3: streaming started, SIGINT sent, `[cancelled]` 0.812 s later, prompt 0.025 s after that.

## Memory

| Metric | Value |
|---|---|
| Peak RSS of `llama-cli` | 606 004 KB (~592 MiB) |
| Swap before / after | 623.75 / 623.75 MB |
| Free memory before / after | 72% / 72% |

## Cosmetic defect observed and fixed

The real run printed `[cancelled]` twice: once from `print_generation` (worker
caught `ProcessCancelledError`) and once from the interactive loop's
`KeyboardInterrupt` branch. The loop now calls `cancel_and_wait()` without a
second print; the worker message is the single source. Covered by the updated
offline test `test_interactive_cancel_then_accepts_next` (asserts exactly one
`[cancelled]`). This cosmetic fix was not re-run against the real model; all
functional cancel behavior in this session already passed.

## Files

- `interactive_probe.py`, `stdout.txt`, `stderr.txt`, `events.jsonl`, `summary.json`
