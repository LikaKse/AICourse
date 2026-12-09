# M5 integration — Qwen2.5-0.5B server backend

Date: 2026-12-09T09:39:55Z  
Model: `qwen2.5-0.5b-instruct-q4_k_m.gguf` (SHA-256 `74a4…a9db`, 491400032 bytes)  
Server: `127.0.0.1:8081`, `-c 2048 -t 4 -b 256 -ub 128 -ngl 0`

## Scenario matrix

| # | Scenario | Implementation | Offline test | Real check |
|---:|---|---|---|---|
| 1 | Connect to local server | preflight `/health` + `/v1/models` | `test_preflight_ok` | PASS (exit 0) |
| 2 | Streaming response | SSE delta parsing in `_read_stream` | `test_generate_streams_sse_deltas` | PASS, `Streaming output` observed |
| 3 | Display while generating | `print_generation` writes each `on_text` chunk | `test_one_shot_streams_chunks_in_order` | PASS, answer before `[done]` |
| 4 | Second request while busy | `_run_lock` + `GenerationSession` | `test_second_generation_is_busy`, `test_interactive_busy_then_completion_accepts_next` | PASS, one answer + one `Model is busy` |
| 5 | Cancel active generation | socket shutdown + `ProcessCancelledError` | `test_cancel_stops_active_generation` | PASS, `[cancelled]`, exit 0 |
| 6 | Graceful exit | `/exit`, EOF, SIGTERM handler | `test_interactive_eof_exits_cleanly`, SIGTERM tests | PASS (`/exit`, exit 0) |
| 7 | Unavailable server | `OSError` → `ProcessError` / preflight failure | `test_unreachable_server_fails_preflight` | PASS (exit 3, Connection refused) |
| 8 | HTTP error | non-200 → `ProcessError` | `test_http_error_is_controlled` | offline only |
| 9 | Connection drop mid-stream | EOF before `[DONE]` → `ProcessError` (fixed) | `test_disconnect_before_done_is_an_error` | offline only |
| 10 | Request timeout | socket timeout + wall deadline | `test_stream_timeout_is_controlled` | offline only |

## Defects found and fixed

1. **Partial answer accepted on a dropped SSE stream.** EOF before `[DONE]` used to
   break the read loop and return exit 0. Now it raises a controlled
   `ProcessError("stream ended before [DONE]…")`.
2. **Double-close race on cancellation.** `cancel()` called `conn.close()` while
   `generate()` also closed the connection in `finally`; http.client then raised
   `AttributeError: 'NoneType' object has no attribute 'close'` in the worker.
   `cancel()` now performs only `socket.shutdown(SHUT_RDWR)`; the connection is
   closed exactly once in `generate()`.
3. **Lost cancellation during preflight.** The cancel event was cleared after
   preflight, so a Ctrl+C during preflight could be ignored. It is now cleared at
   generation start and re-checked after preflight.

## Integration results

| Check | Exit | Result |
|---|---:|---|
| preflight | 0 | model, llama-server, server-model OK |
| one-shot, max 32, timeout 30 | 0 | wall 0.85 s, answer streamed, `[done]` |
| busy: second prompt during generation | 0 | exactly one answer, one `Model is busy` |
| cancel: SIGINT during streaming | 0 | `[cancelled]`, no worker-error |
| graceful `/exit` | 0 | clean shutdown |
| unavailable server | 3 | preflight FAIL, connection refused |

## Memory and swap

- Server RSS after load: `596 104 KB`
- Peak RSS during all checks: `619 548 KB` (~605 MiB)
- Swap before/after: `655.75 MB / 655.75 MB` (no growth)
- Memory pressure: `normal`
- Server stopped; port 8081 free; no `llama-*` processes remain.

## Files

- `preflight.txt`, `one_shot.out/.err`, `busy.out/.err`, `cancel.out/.err`, `exit.out/.err`, `unavailable.out`
- `llama-server.log`, `peak_rss_kb`, `metrics.json`

## Limitations

- HTTP 500, connection drop, and timeout were verified against the fake HTTP
  server; the real llama-server was not fault-injected.
- Only the server backend was exercised; the cli backend was not run.
- Model quality was not evaluated.
