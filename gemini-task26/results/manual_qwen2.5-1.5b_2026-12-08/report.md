# Manual Qwen2.5-1.5B run — 2026-12-08

Status of the manual direct run: **LOCAL LLM RUN VERIFIED — QWEN2.5-1.5B**

Production wrapper (`scripts/run_llama.sh` / `scripts/run_experiment.py`):
**BLOCKED and not used**. It requires `TRUSTED_PYTHON_SHA256`, a trusted
`runtime/bin/python3`, and non-null runtime/monitor anchors. None were filled or
bypassed.

## Preflight

- `runtime/llama-b13044-bin-macos-x64/llama-cli`:
  - SHA-256 `66c7f7e380e4c197664512812544ef645255550fe0d053cb568acaadf990f9cc`
  - size `20 744` B, regular file, not a symlink
  - Mach-O 64-bit executable x86_64
  - `@rpath` dependencies all present in the staged runtime
- Model A:
  - `quarantine/models/model_a/qwen2.5-1.5b-instruct-q4_k_m.gguf`
  - SHA-256 `6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e`
  - size `1 117 320 736` B, regular file, not a symlink
- Tokenizer anchor unchanged:
  `1df3bd475272f1bb7395ff103616f989fb66346f4a33c1bf39ff32d94799c9ea`
- `results/state` absent before the run.
- Runtime was staged by copying the already verified `llama-b13044/` directory
  to `runtime/llama-b13044-bin-macos-x64/`; quarantine was not modified.
- CPU-only: build has no GPU backend, `-ngl 0` passed explicitly.
- Safe settings: `-c 2048`, `-n 320`, `-t 4`, `-b 128`, `--temp 0`,
  `--top-p 1.0`, `--seed 42`, 300 s wall-clock timeout.

## Runtime command

```text
/usr/bin/time -l -o run_N.time.txt \
  runtime/llama-b13044-bin-macos-x64/llama-cli \
  -m quarantine/models/model_a/qwen2.5-1.5b-instruct-q4_k_m.gguf \
  -f prompt_N.txt \
  -n 320 -c 2048 -t 4 -b 128 \
  --seed 42 --temp 0.0 --top-p 1.0 \
  --no-display-prompt --single-turn --perf --show-timings -ngl 0
```

`-no-cnv` is rejected by this `llama-cli` build (`error: invalid argument:
-no-cnv`); it belongs to `llama-completion`. `--single-turn` was used instead.
The first attempt with `-no-cnv` is preserved under `attempts/`.

## Prompts and answers

### Run 1 — simple

Prompt: `What is a local language model? Explain briefly.`

Answer (`answer_1.txt`):

> A local language model is a type of language model that is trained on a
> specific language or dialect. It is a type of unsupervised learning model that
> is trained on a large corpus of text in a particular language or dialect. The
> model learns the patterns and structures of the language and can be used to
> generate text in that language. Local language models are often used in natural
> language processing tasks such as machine translation, speech recognition, and
> text generation.

Quality: factually weak. It confuses "local" with "language/dialect-specific".

### Run 2 — technical

Prompt: `Explain the difference between RAM and VRAM when running a local language model. Give three practical examples.`

Answer (`answer_2.txt`) is in the file. It is coherent but contains a factual
error: VRAM is called non-volatile. It also stops mid-sentence because it hit
the 320-token limit.

### Run 3 — more complex

Prompt: `You are a QA engineer. Design a concise test strategy for a REST API that creates invoices. Include positive tests, negative tests, boundary cases, and data integrity checks. Explain why each category matters.`

Answer (`answer_3.txt`) starts a structured test strategy with positive and
negative tests, but is cut off mid-sentence at the 320-token limit before
boundary cases and data-integrity checks.

## Measurements

| Run | Prompt tokens | Generated tokens | Prompt t/s | Gen t/s | Load time (derived) | Gen time (derived) | Wall time | Peak RSS | Exit |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 39 | ≈90 (proxy) | 83.9 | 30.3 | 2.09 s | 2.97 s | 5.53 s | 1.797 GiB | 0 |
| 2 | 50 | 320 (hit `-n`) | 93.8 | 27.3 | 2.05 s | 11.72 s | 14.31 s | 1.798 GiB | 0 |
| 3 | 69 | 320 (hit `-n`) | 77.3 | 28.2 | 1.84 s | 11.35 s | 14.08 s | 1.800 GiB | 0 |

- Prompt tokens are exact for the ChatML prompt rendered from the GGUF chat
  template and counted with the pinned `llama-tokenize`.
- Runs 2 and 3 generated exactly 320 tokens because they hit `-n 320`.
- Run 1 stopped before the limit. Its generated count is a re-tokenized proxy
  (≈90); this `llama-cli` conversation mode does not print token counts.
- Load time and generation time are derived from wall time and the t/s values
  printed by `llama-cli`; they are not directly printed by this build.
- Peak RSS is from `/usr/bin/time -l` (`maximum resident set size`), per
  `llama-cli` process.
- All final runs had empty stderr.

## First run vs subsequent runs

The first successful model load was the pilot run (same prompt 1, before
`--perf/--show-timings`): wall `5.54 s`, peak RSS `1.928 GB`, generation
`30.6 t/s`. The measured run 1 after it: wall `5.53 s`, peak RSS `1.929 GB`,
generation `30.3 t/s`. There is no meaningful difference; the model file was
already read by hashing/tokenizer checks, so a true cold-cache load was not
measured.

## RAM and system state

- Peak `llama-cli` RSS: about `1.93 GB` (1.80 GiB), stable across runs.
- Swap before/after was roughly `10.7–10.8 GB` used and did **not** grow during
  the runs.
- Existing system swap was already high before the experiment; no instability,
  hang, or new pressure was observed. System-wide free memory was 62–73% by
  `memory_pressure`.
- No parallel model instances were run.

## Warnings and errors

- Final three runs: exit code 0, empty stderr.
- `llama-cli` prints its banner and echoes the user message to stdout even with
  `--no-display-prompt`; this is cosmetic.
- `-no-cnv` is invalid for this `llama-cli` build.
- `scripts/run_experiment.py` passes `-no-cnv` to `llama-cli`; it would be
  rejected by this build. This is a production-runner incompatibility and was
  not fixed here.
- Detailed per-run token counts and load time are not printed by this
  `llama-cli` conversation mode.

## Tests

```text
PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover -s tests -t .
Ran 220 tests in 17.534s
OK
```

`git diff --check` exit `0`.

## Git, quarantine, anchors

- `git status --short`: `?? gemini-task26/` only; no changes outside it.
- Quarantine hashes unchanged; model A size still `1 117 320 736` B.
- No `results/state`; no registry publication.
- Anchors:
  - `TRUSTED_TOKENIZER_BINARY_SHA256` unchanged and pinned;
  - `TRUSTED_RUNTIME_BINARY_SHA256 = None`;
  - `TRUSTED_MONITOR_SCRIPT_SHA256 = None`;
  - `TRUSTED_PYTHON_SHA256 = ""`.
- No commit or push.

## Comfort assessment

Qwen2.5-1.5B-Instruct Q4_K_M is usable on this Intel Mac with 4 threads:
about 27–31 generated tokens/s, 77–94 prompt tokens/s, ~1.93 GB peak RSS, and
no swap growth. Short answers take ~5.5 s including load; a full 320-token
answer takes ~14 s. This is comfortable for interactive local use and small
experiments, but the answer quality is limited: factual errors appear and
structured answers need more than 320 tokens.

## Limitations / readiness

- Manual direct run only; not a production experiment and not published.
- Production runner remains blocked by missing anchors, missing
  `runtime/bin/python3`, and the `-no-cnv` incompatibility.
- No Qwen2.5-7B run and no context sweep.
- TOK-02/TOK-03, A-01/A-03, F-03/F-08 and other findings remain open.
- Next step (7B or context-boundary experiments) needs separate approval.
