# M6 first real CLI run — Qwen2.5-0.5B

Date: 2026-12-09T10:08:34Z
Backend: `cli` (llama-cli child process, no server running)
Runtime: llama.cpp b13044, commit `d9fdc03b8`, macOS x86_64
Model: `qwen2.5-0.5b-instruct-q4_k_m.gguf`, SHA-256 `74a4…a9db`, 491 400 032 bytes

## Command

```bash
python3 -B main.py "Что такое локальная языковая модель? Ответь одним предложением." \
  --allow-model-run --backend cli \
  --context-size 1024 --threads 2 --batch-size 64 \
  --max-tokens 48 --timeout 30
```

One request, no parallel server backend, no retry.

## Result

| Metric | Value |
|---|---|
| Exit code | 0 |
| App wall time (`[done]`) | 2.59 s |
| Whole process wall time (preflight + load + generation) | 3.29 s |
| Peak RSS of `llama-cli` | 602 360 KB (~588 MiB) |
| Swap before | 655.75 MB |
| Swap after | 655.75 MB |
| Swap delta | 0.00 MB |
| Free memory before / after | 72% / 72% |
| Prompt tokens | not captured (see defect) |
| Generated tokens | not captured (answer hit `--max-tokens 48`) |
| Generation rate | not captured |

Answer (verbatim, truncated at 48 tokens):

> Локальная языковая модель - это специализированный алгоритм или модель, которая
> обучается на данных конкретного языка, чтобы предсказывать или обрабатывать
> текстовые сообщения в

`llama-cli` exited cleanly; `pgrep -x llama-cli` found no leftovers.

## Defect found

llama-cli b13044 sets `params.verbosity = LOG_LEVEL_ERROR` by default. The
backend already passed `--perf`, but the `llama_perf_context_print` summary is
emitted at INFO level, so token counts and rates were silently dropped.
`--show-timings` printed an aggregate `[ Prompt: … t/s | Generation: … t/s ]`
line, but the temporary answer filter consumes it as the end marker and the
counts are not derivable from it.

## Fix (CLI backend only)

- `build_llama_command` now passes `--log-verbosity 4` (INFO maps to level 4 in
  this build) alongside `--perf`.
- `local_llm.parse_llama_perf` parses prompt tokens, eval runs, load time and
  both rates from captured stderr; `GenerationResult.perf` exposes them.
- `main` prints one compact `[metrics]` line after `[done]` and echoes only
  W/E log lines, so INFO model-load logs do not flood the console.
- `generated_tokens = eval runs + 1` (first token is sampled during prompt
  evaluation; one single-token decode per further token).
- Offline suite grew from 70 to 77 tests, all passing.

A second controlled CLI run is required to verify the new metrics path and to
record the prompt/generated token numbers for M6.

## Memory precheck (before the run)

- `memory_pressure`: 72% free
- `vm.swapusage`: used 655.75 MB (unchanged from M5)
- No `llama-cli` / `llama-server` processes
- Disk: 645 GiB available
- Preflight: model, llama-cli, llama-tokenize all OK (SHA-256 and x86_64 arch)
