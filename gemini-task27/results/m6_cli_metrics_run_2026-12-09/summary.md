# M6 CLI metrics verification — Qwen2.5-0.5B

Date: 2026-12-09T10:15–10:16Z
Backend: `cli` (llama-cli child process, no server running)
Runtime: llama.cpp b13044, commit `d9fdc03b8`, macOS x86_64
Model: `qwen2.5-0.5b-instruct-q4_k_m.gguf`, SHA-256 `74a4…a9db`, 491 400 032 bytes

## Why there are two probes

The first probe (`probe.py`, 10:15:21Z) ran `main.py` after the first metrics
fix. It exited 0 with wall 2.58 s, RSS 601 816 KB and swap unchanged, but still
printed no `[metrics]` line: b13044's `llama-cli` no longer prints
`llama_perf_context_print`; it runs an in-process `llama-server` and logs
`slot print_timing` lines instead.

`direct_probe.py` (10:16:45Z) ran the same `LocalLLM` backend once more and
kept the raw child stdout/stderr, which exposed the exact timing lines. The
parser was extended for that format and re-checked offline against the saved
logs. No model run was needed after the parser change for the one-shot path.

## Measured result (direct probe, one request)

| Metric | Value |
|---|---|
| Exit code | 0 |
| App wall time (`GenerationResult.wall_s`) | 2.49 s |
| Outer wall time | 2.50 s |
| Prompt tokens | 49 |
| Prompt eval time | 370.80 ms |
| Prompt rate | 132.15 tok/s |
| Generated tokens | 48 (hit `--max-tokens 48`) |
| Eval time | 1182.81 ms |
| Generation rate | 39.74 tok/s |
| Peak RSS of `llama-cli` | 604 460 KB (~590 MiB) |
| Swap before / after | 655.75 / 655.75 MB |
| Free memory before / after | 72% / 72% |
| Leftover `llama-cli` | none |

Answer (verbatim, truncated at 48 tokens):

> Локальная языковая модель - это специализированный алгоритм или модель, которая
> обучается на данных конкретного языка, чтобы предсказывать или обрабатывать
> текстовые сообщения в

Cross-check: the CLI's own stdout timing line was
`[ Prompt: 132.1 t/s | Generation: 39.7 t/s ]`, matching the parsed values.

## Log format found

```text
I slot print_timing: id 0 | task 0 | prompt eval time = 370.80 ms / 49 tokens (...)
I slot print_timing: id 0 | task 0 |        eval time = 1182.81 ms / 48 tokens (...)
I slot print_timing: id 0 | task 0 |       total time = 1553.61 ms / 97 tokens
```

`--log-verbosity 4` is required; the CLI default is error-only. INFO log lines
stay out of the console (only W/E lines are echoed as `[stderr]`).

## Files

- `probe.py`, `stdout.log`, `stderr.log`, `metrics.json` — first probe (no metrics line)
- `direct_probe.py`, `raw_stdout.txt`, `raw_stderr.txt`, `answer_stream.txt`, `direct_metrics.json` — raw capture with metrics
- `vm_stat_before.txt`, `vm_stat_after.txt`, `prompt.txt`
