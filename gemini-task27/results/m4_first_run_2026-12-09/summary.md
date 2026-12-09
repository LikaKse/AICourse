# M4 first controlled run — Qwen2.5-0.5B

Date: 2026-12-09T09:33:31Z  
Backend: `server` (llama-server on `127.0.0.1:8081`; port 8080 is used by Docker)  
Model: `models/qwen2.5-0.5b/qwen2.5-0.5b-instruct-q4_k_m.gguf`  
SHA-256: `74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db`  
Size: `491400032` bytes  
Runtime: llama.cpp b13044, x86_64, `-c 2048 -t 4 -b 256 -ub 128 -ngl 0 --seed 42`

## Results

| Run | Prompt | Exit | Wall | Prompt tok | Gen tok | Prompt t/s | Gen t/s | Peak RSS |
|---:|---|---:|---:|---:|---:|---:|---:|---:|
| 1 | EN, max 64 | 0 | 0.82 s | 41 | 33 | 137.93 | 62.37 | 617 136 KB |
| 2 | RU, max 64 | 0 | 1.07 s | 26 | 64 | 183.18 | 67.85 | 618 056 KB |

Server load time: 0.787 s; RSS after load: 594 976 KB (~581 MiB).  
Swap before/after: 916.75 MB / 916.75 MB (no growth). Memory pressure: normal.

## Answers (verbatim)

Run 1:

> A local language model is a type of artificial intelligence that can understand and generate natural language in a specific language, typically a local dialect or variant of a language.

Run 2 (hit `max_tokens=64`, ends mid-sentence):

> Локальная языковая модель (L2M) - это тип данных, который представляет собой модель языка программирования на языке программирования, например, C++, C#, Java, Python, JavaScript, etc. Она представляет собой набор данных, содержащих информацию о том,

## Observations

- Both requests completed with exit code 0 and no stderr output.
- The answers are factually weak; the 0.5B model is not suitable for correctness-critical use.
- The Russian answer is especially poor and was cut off by the 64-token limit.
- llama.cpp emitted a benign warning about token `</s>` not being control-type; the type was overridden at load.
- Server preflight confirmed `server-model: OK` for the same GGUF basename.
- The server was stopped after the run; port 8081 is free and no `llama-*` processes remain.
- Only the server backend was exercised. The `cli` backend was not run.

## Files

- `llama-server.log` — full server log with load and per-request timings
- `preflight_server.txt` — harness preflight output
- `prompt_1.txt`, `prompt_2.txt` — exact prompts
- `run_1.out/.err`, `run_2.out/.err` — harness stdout/stderr
- `peak_rss_kb_run1`, `peak_rss_kb_run2` — sampled peak RSS
- `metrics.json` — machine-readable summary
