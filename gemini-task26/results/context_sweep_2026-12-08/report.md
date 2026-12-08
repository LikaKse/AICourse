# Context sweep — Qwen2.5-1.5B Q4_K_M — 2026-12-08

Status: **CONTEXT BOUNDARY REACHED — SAFE STOP**

The sweep stopped at the first planned size, `2048`, because the memory guard
detected a sharp collapse of free pages during model load. No later context size
was started. The failed size was not retried with relaxed limits.

## Preflight

- Model A:
  - `quarantine/models/model_a/qwen2.5-1.5b-instruct-q4_k_m.gguf`
  - SHA-256 `6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e`
  - size `1 117 320 736` B, regular file, not a symlink
- Runtime:
  - `runtime/llama-b13044-bin-macos-x64/llama-cli`
  - SHA-256 `66c7f7e380e4c197664512812544ef645255550fe0d053cb568acaadf990f9cc`
  - Mach-O 64-bit x86_64
- Tokenizer:
  - `runtime/llama-b13044-bin-macos-x64/llama-tokenize`
  - SHA-256 `1df3bd475272f1bb7395ff103616f989fb66346f4a33c1bf39ff32d94799c9ea`
  - anchor `TRUSTED_TOKENIZER_BINARY_SHA256` unchanged.
- No other `llama-cli` / `llama-server` / `llama-tokenize` process was running.
- Previous 1.5B and 7B result directories were not modified.
- `results/state` absent; production runner not used and still BLOCKED.

### Memory at sweep start

The machine was still recovering from the earlier 7B attempt; swap had fallen
from ~13 GB to ~11.9 GB, but free memory remained tight.

At the start of the 2048 run:

```text
swap total = 13 312 MB, used = 11 924.25 MB, free = 1 387.75 MB
pressure level = 1 (normal)
free pages = 86 820 (~339 MB)
active pages = 1 538 398
inactive pages = 1 531 436
wired pages = 929 798
system-wide free = 75%
```

This was treated as tight but not immediately unsafe. The memory guard was kept
active for the run.

## Prompts

Four prompts were built from real project documentation (README,
RUNTIME_VERIFICATION, the 1.5B and 7B reports, and `day26_tokenizer.py`). They
are increasing prefixes of the same dossier plus the same question. No synthetic
filler tokens were used.

| Context | Prompt file | Prompt tokens | Reserve for 128 gen | Fits | SHA-256 |
|---:|---|---:|---:|---|---|
| 2048 | `prompts/prompt_2048.txt` | 1781 | 267 | yes | `16c0793b27ebb8b3457022b62f89d29590a784f6ebbe117c63ecc5e49a2e2d69` |
| 4096 | `prompts/prompt_4096.txt` | 3780 | 316 | yes | `8038c3e0d7f276cd8dae8931101aadc197f6e3f5ac28e97568dbfe94c69c906f` |
| 8192 | `prompts/prompt_8192.txt` | 7855 | 337 | yes | `eaa4192cbada966f511073674ff66b2a186b90f1de10936d5e6c13e76c2da8e7` |
| 16384 | `prompts/prompt_16384.txt` | 15942 | 442 | yes | `77831c47bfa5c960ec290eaf2e26accbeb5ded84fa86761facf8969ac6ba4b04` |

Prompt counts were measured with the verified native `llama-tokenize`; the
prompts fit with the 128-token generation limit. Only the 2048 prompt was
actually run.

## Run settings

```text
-c 2048
-n 128
-t 4
-b 64
--seed 42 --temp 0.0 --top-p 1.0
--no-display-prompt --single-turn --perf --show-timings
-ngl 0
timeout 180 s
```

`-no-cnv` was not used.

## Result at context 2048

- The model began loading; stdout only showed `Loading model...`.
- No answer was generated.
- Wall time before the safety stop: **1.578 s**.
- Exit code: `-9` (SIGKILL by the controller).
- Stop reason: **`low_free_pages`**.
- Swap growth during the attempt: **0 MB**.
- Peak RSS: **not measured** — `/usr/bin/time` was killed before writing its
  report.
- Prompt tokens / generated tokens / tokens/sec: **N/A** — generation never
  started.
- Pressure level: `1` before, during, and after.

### Free-page collapse

| t, s | free pages | free, ~MB | active pages | swap used, MB | pressure |
|---:|---:|---:|---:|---:|---:|
| 0.003 | 86 461 | ~338 | 1 538 541 | 11 924.25 | 1 |
| 0.522 | 73 829 | ~288 | 1 545 449 | 11 924.25 | 1 |
| 1.041 | 21 661 | ~85 | 1 583 399 | 11 924.25 | 1 |
| ~1.58 | 3 892 | ~15 | — | 11 924.25 | 1 |

The guard floor was `8192` pages (~32 MB). Free pages fell from ~86k to ~21k in
about one second and then below the floor. The controller killed the process
group. Swap did not grow, so this was a free-page collapse, not swap growth.

After the stop:

```text
swap total = 13 312 MB, used = 11 924.25 MB, free = 1 387.75 MB
pressure level = 1
free pages = 3 997 (~16 MB)
```

## Comparative table

| Context | Prompt tokens | Peak RAM | Swap growth | Prompt tok/s | Generation tok/s | Result |
|---:|---:|---:|---:|---:|---:|---|
| 2048 (sweep) | 1781 | N/A | 0 MB | N/A | N/A | **Stopped by memory guard (`low_free_pages`) at 1.578 s** |
| 4096 | 3780 | — | — | — | — | Not run |
| 8192 | 7855 | — | — | — | — | Not run |
| 16384 | 15942 | — | — | — | — | Not run |

Prior manual 1.5B reference (different short prompt, no sweep guard):

| Context | Prompt tokens | Peak RAM | Swap growth | Prompt tok/s | Generation tok/s | Result |
|---:|---:|---:|---:|---:|---:|---|
| 2048 | 39 | 1.797 GiB | not measured / no growth reported | 83.9 | 30.3 | Success |

The prior manual run used the same model, runtime, context size, threads, and
sampling settings, but a short prompt and a different memory state. It is a
reference, not a like-for-like sweep point.

## Answers to the required questions

1. **Maximum successfully verified context size in this sweep:** none — the
   first size, 2048, was stopped during load. Based on the earlier manual 1.5B
   run, 2048 has worked with a short prompt.
2. **Maximum practically usable context:** 2048 is the safe recommendation
   from prior evidence. 4096, 8192, and 16384 remain unverified. This sweep did
   not prove that 2048 is unusable; it proved that the current machine state did
   not have enough free pages for the guarded attempt.
3. **Where performance degradation started:** not measured. The run stopped
   during model load, before prompt processing or generation.
4. **RAM and swap:** peak RSS unavailable; swap stayed at `11 924.25 MB` used /
   `1 387.75 MB` free; free pages collapsed from ~86k to ~3.9k; pressure level
   stayed 1.
5. **Stop reason:** `low_free_pages` — free pages crossed the 8192-page safety
   floor. This is a proactive safety stop, not an OOM, timeout, or swap-growth
   event.
6. **Comparison with the earlier 1.5B run:** the earlier run at `-c 2048` with a
   39-token prompt succeeded at 1.797 GiB peak RSS, 30.3 gen tok/s, 5.53 s. The
   sweep attempt used a 1781-token prompt and started with less free memory; it
   was stopped during load before any performance metric was produced.
7. **Model/runtime/quarantine/anchors:** all hashes unchanged; quarantine
   untouched; tokenizer anchor unchanged; runtime/monitor anchors still `None`;
   Python anchor still `""`; no state/publication.
8. **Tests:** full offline unittest passed (`220 tests`, `OK`); `git diff
   --check` exit `0`.
9. **Practical recommendation:** for this 16 GB Mac, use Qwen2.5-1.5B at
   `-c 2048` for now. Do not claim 4096+ support. Before another context sweep,
   reboot or otherwise restore a genuinely low-swap state; running while swap is
   ~12 GB used is not a safe benchmarking environment. 7B remains not
   practically usable on this machine.

## Why the sweep was not continued

The task requires stopping the whole sweep when the guard stops a run. The 2048
attempt was stopped by the guard, so 4096, 8192, and 16384 were not started.
No failed size was retried with a lower guard, larger timeout, or reduced
context.

The 4096/8192/16384 prompts are preserved for a future separately approved
attempt after the machine has recovered.

## Integrity and state

- Model A hash unchanged.
- `llama-cli` and `llama-tokenize` hashes unchanged.
- Quarantine hashes unchanged.
- Previous 1.5B and 7B result directories not modified.
- No `llama-cli`/`llama-server`/`llama-tokenize` process remains.
- `results/state` absent.
- Anchors unchanged.
- No secrets found.
- No commit or push.

## Limitations

- Only one sweep point was attempted.
- Peak RSS, prompt/generated token counts, and tokens/sec are unavailable for
  the stopped run.
- The stop was caused by the free-page guard, not by a completed context
  workload; it is an environmental memory-pressure result.
- The system started the sweep with ~11.9 GB swap used after the 7B experiment;
  this is not a clean benchmark state.
- No 7B run, no 1.5B rerun outside this sweep, no context sizes above 2048, no
  production runner.
