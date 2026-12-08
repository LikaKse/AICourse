# Qwen2.5-7B memory-boundary check — 2026-12-08

Status: **7B MEMORY BOUNDARY EXCEEDED — NOT SAFELY LOADED**

The model was **not** successfully loaded. The single approved attempt was
stopped by the safety controller after 3.15 s because swap was actively growing.
No retry was made and no protective limit was relaxed.

## Preflight

- `runtime/llama-b13044-bin-macos-x64/llama-cli`
  - SHA-256 `66c7f7e380e4c197664512812544ef645255550fe0d053cb568acaadf990f9cc`
  - regular file, not a symlink, Mach-O 64-bit x86_64
- Model B part 1:
  - `quarantine/models/model_b/qwen2.5-7b-instruct-q4_k_m-00001-of-00002.gguf`
  - SHA-256 `dfce12e3862a5283ccfb88221b48480e58745165de856439950d0f22590580db`
  - size `3 993 201 344` B
- Model B part 2:
  - `quarantine/models/model_b/qwen2.5-7b-instruct-q4_k_m-00002-of-00002.gguf`
  - SHA-256 `539cf93f78e887edea1c04e2d7d8cdaca9d01dae9c9025bcb8accbe29df3d72a`
  - size `689 872 288` B
- Total model size: `4 683 073 632` B.
- Split GGUF metadata:
  - part 1: `split.count = 2`, `split.no = 0`, `split.tensors.count = 339`
  - part 2: `split.count = 2`, `split.no = 1`, `split.tensors.count = 339`
  - tensor counts: 280 + 59 = 339; split structure is consistent.
- Runtime and both model parts are regular files; no symlinks.
- No other `llama-cli`/`llama-server`/`llama-tokenize` process was running.
- Production runner was not used and remains BLOCKED.

## Memory state before the run

Preflight state (before reading the 4.6 GB model for hashing):

```text
swap total = 11 264 MB, used = 10 245 MB, free = 1 019 MB
pressure level = 1 (normal)
system-wide free = 56%
```

Immediately before `llama-cli` started, after the two model parts had been read
for SHA-256 verification:

```text
swap total = 14 336 MB, used = 12 634.75 MB, free = 1 701.25 MB
pressure level = 1
free pages = 201 465 (~787 MB)
active pages = 1 305 136 (~4.98 GB)
inactive pages = 1 507 273 (~5.75 GB)
wired pages = 955 657 (~3.65 GB)
```

The system had already expanded swap from 11 GB to 14 GB before the model
started. Reading the 4.6 GB of model data for hashing was enough to push the
machine into a tighter memory state. This means the run did **not** start from a
clean/cold memory state, and the existing swap was not treated as free memory.

## Run settings

```text
-m part1 (llama.cpp auto-loads part2)
-f prompt_1.txt
-n 64
-c 1024
-t 4
-b 64
--seed 42 --temp 0.0 --top-p 1.0
--no-display-prompt --single-turn --perf --show-timings
-ngl 0
timeout 300 s
```

`-no-cnv` was not passed; it is rejected by this `llama-cli` build.

## Result

- stdout: only `Loading model...` spinner; no model answer.
- stderr: empty.
- exit code: `-9` (SIGKILL by the safety controller).
- wall time before abort: `3.15 s`.
- stop reason: `swap_growth`.
- swap before: `12 634.75 MB` used, `1 701.25 MB` free.
- swap at abort: `13 270.50 MB` used, `1 065.50 MB` free.
- swap growth during the attempt: **+635.75 MB**.
- peak RSS: **not measured**; `/usr/bin/time -l` was killed before writing its
  output, so no maximum RSS value is available.
- model load: **not completed**.
- prompt/generated tokens and tokens/sec: **N/A** — generation never started.

## Memory timeline during the attempt

| t, s | swap used, MB | swap free, MB | free pages | active pages | pressure |
|---:|---:|---:|---:|---:|---:|
| 0.006 | 12 634.75 | 1 701.25 | 200 656 | 1 305 397 | 1 |
| 0.527 | 12 634.75 | 1 701.25 | 185 429 | 1 316 600 | 1 |
| 1.047 | 12 634.75 | 1 701.25 | 180 099 | 1 320 465 | 1 |
| 1.569 | 12 634.75 | 1 701.25 | 177 173 | 1 321 217 | 1 |
| 2.090 | 12 634.75 | 1 701.25 | 96 052 | 1 401 594 | 1 |
| 2.611 | 12 634.75 | 1 701.25 | 19 195 | 1 484 362 | 1 |
| ~3.15 | 13 270.50 | 1 065.50 | — | — | 1 |

Free pages fell from ~201k (~787 MB) to ~19k (~75 MB) in 2.6 s; active pages
rose by ~179k pages (~700 MB). The next sample crossed the 512 MB swap-growth
safety threshold and the process group was killed. The kernel pressure level
stayed at `1` (normal), so macOS did not report a critical pressure event before
the controller stopped the run.

After the abort:

```text
swap total = 14 336 MB, used = 12 982.50 MB, free = 1 353.50 MB
pressure level = 1
system-wide free = 74%
```

## Comparison with Qwen2.5-1.5B

| | Qwen2.5-1.5B Q4_K_M | Qwen2.5-7B Q4_K_M |
|---|---|---|
| Model file size | 1.04 GiB | 4.36 GiB (4.19x larger) |
| Load result | loaded successfully | aborted during load |
| Peak RSS | ~1.93 GB | not measured (killed before completion) |
| Generation speed | 27–31 tok/s | N/A |
| Prompt speed | 77–94 tok/s | N/A |
| Typical successful run | 5.5–14.3 s | 3.15 s to safety abort |
| Swap behavior | no growth | +635.75 MB in ~3 s |

The 1.5B model fits comfortably. The 7B model does not fit safely in the current
16 GB machine state: the system was already using ~12.6 GB of swap before the
model started, and loading immediately pushed another 636 MB into swap while
free RAM dropped to ~75 MB.

## Practical conclusion

Under the tested conditions, Qwen2.5-7B-Instruct Q4_K_M is **not practically
usable** on this 16 GB Intel MacBook Pro. The model could not complete loading
without active swap growth, and the safety controller stopped it before the
system became unstable. No answer was generated.

This is a valid boundary result, not a model-quality result. A clean reboot with
much lower baseline memory might change the outcome, but that was not tested and
must not be assumed. A larger-memory machine or a smaller quantization would be
the practical path for 7B.

## Integrity and state

- Model part hashes unchanged after the attempt.
- `runtime/llama-b13044-bin-macos-x64/llama-cli` hash unchanged.
- Quarantine hashes unchanged.
- No `llama-cli`/`llama-server`/`llama-tokenize` process remains.
- `results/state` absent; no registry publication.
- Anchors unchanged:
  - tokenizer anchor pinned as before;
  - runtime/monitor anchors `None`;
  - Python anchor `""`.
- Production runner remains BLOCKED and was not used.

## Limitations

- One attempt only; no retry with reduced context or other relaxed limits.
- Peak RSS is unavailable because the process was killed before `/usr/bin/time`
  wrote its report.
- No prompt/generated token counts or tokens/sec because generation never began.
- The pre-run SHA-256 verification itself read 4.6 GB and contributed to the
  already-tight memory state; a cold, freshly rebooted machine was not tested.
- No context sweep, no additional prompts, no 1.5B rerun, no other models.
