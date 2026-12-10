# Day29 — M4.9 Recovery: Token Accounting and Plan Regeneration

**Status: `M4.9_COMPLETE`**

Mode: controlled, tokenizer-only. No model inference, no matrix run, no smoke,
no E5/evaluator/aggregate. Historical results were not modified.

## 1. Preflight (Stage A)

Existing fail-closed preflight (`experiment.py --preflight`) was executed once.

- Started: `2026-12-10T17:07:56Z`
- Finished: `2026-12-10T17:07:56Z`
- Exit code: `0`
- Result: **PASS**, violations `[]`

| Metric | Value |
|---|---|
| available_mib | 7829.164 |
| free_pages | 887923 |
| inactive_pages | 1103050 |
| speculative_pages | 13293 |
| swap_used_mb | 89.5 |
| swap_free_mb | 934.5 |
| pressure_level | 1 |
| memory_free_percent | 73 |
| disk free | 696077361152 bytes (required 3585185056) |

Raw samples 10 s apart: swap used `89.50M` → `89.50M` (growth `0.00 MB`),
free pages `897866` → `894240`, pressure level `1` in both samples.

All preflight checks: observability, pressure, available_mib, swap_free,
swap_used, llama_processes, disk_free — all `true`.

Saved evidence: `preflight.json`, `preflight.exit_code`, `preflight.timestamp`,
`raw_memory.txt`.

## 2. Tokenizer identity (Stage B)

- Binary: `gemini-task26/runtime/llama-b13044-bin-macos-x64/llama-tokenize`
- Version: `version: 1.1.1-dev (build 13044, commit d9fdc03b8)`
- SHA-256: `1df3bd475272f1bb7395ff103616f989fb66346f4a33c1bf39ff32d94799c9ea`
- Matches pinned `config.LLAMA_TOKENIZE_SHA256`.
- Invocation: `llama-tokenize -m <model.gguf> -f <prompt.txt> --ids`
  (no `-n`, no prompt generation, no llama-cli).
- Empty-input probe returned `[]`; GGUF metadata has `add_bos_token=false`,
  so no hidden BOS token is added.

Exact request text was verified against the GGUF chat templates:

| Model | Template SHA-256 | add_bos | ChatML markers |
|---|---|---|---|
| qwen2.5-0.5b-instruct-q4_k_m | `d5495a1e5db0611132a97e46a65dbb64a642a499421228b9c8b93229097fa9a4` | false | yes |
| qwen2.5-0.5b-instruct-q8_0 | `d5495a1e5db0611132a97e46a65dbb64a642a499421228b9c8b93229097fa9a4` | false | yes |
| smollm2-360m-instruct-q4_k_m | `872be49dbb638044ad01b60388f48d469ff2980e5f0dccdc22ec907db54d0788` | false | yes |

`prompts.render_chatml()` matches these templates: system message, user
message, and the assistant generation prefix. Counted text therefore includes
system prompt, user prompt, retrieval evidence, chat template and special
tokens.

## 3. Token accounting results

- Cells accounted: **120 / 120**
- Plan accounting tokenizer calls: **72** successful, **0** failed,
  **0** skipped
- Diagnostic tokenizer-only probes: 2 empty-input + 4 independent recount
  checks, all successful (6 additional calls, no generation)
- Unique prompt texts per tokenizer: 36
  (q03/q04 use top-5 at both contexts, so their 1024/2048 P1/P2 texts are
  identical; 4 duplicate text pairs were served from cache)
- Qwen q4 and q8 share the same tokenizer/template; each cell still carries
  its model-specific entry.

| Metric | Value |
|---|---|
| fit (`planned`) | **94** |
| context_overflow | **26** |
| max input tokens | **2129** |
| min input tokens | 250 |
| output reserve | 192 |
| max total_required | 2321 |

Overflow distribution:

| Model | 1024 fit | 1024 overflow | 2048 fit | 2048 overflow |
|---|---:|---:|---:|---:|
| qwen2.5-0.5b-instruct-q4_k_m | 16 | 4 | 20 | 0 |
| qwen2.5-0.5b-instruct-q8_0 | 16 | 4 | 20 | 0 |
| smollm2-360m-instruct-q4_k_m | 7 | 13 | 15 | 5 |

Largest cell: `C04_q02_tool_routing` (SmolLM2, ctx 2048, P2, top_k 3):
input 2129 > budget 1856.

Sample independent re-count check (direct tokenizer call vs plan):

| Cell | Plan tokens | Direct tokens | Prompt SHA match |
|---|---:|---:|---|
| C01_q01_mcp_servers | 967 | 967 | yes |
| C04_q02_tool_routing | 2129 | 2129 | yes |
| C05_q03_task_errors | 940 | 940 | yes |
| C10_q04_fetched_at | 1293 | 1293 | yes |

Note: the historical plan counted only the user message (e.g. 374 or 650
tokens), which is why it reported only 5 overflows. The new plan counts the
full request actually built by `llama-cli -sys ... -f ...`.

## 4. New plan (Stage C)

- Directory: `results/m4.9_plan_20261210T170825Z/`
- Plan: `results/m4.9_plan_20261210T170825Z/plan.json`
- Created: `2026-12-10T17:08:51Z`
- Plan SHA-256: `a69ab73faf5eaa87a54bb91f602ca256645903f8f606461395eacf901bcba651`
- Manifest: `results/m4.9_plan_20261210T170825Z/manifest.json`
- Manifest SHA-256: `a38fe88e8f0aaf5ae7d10abe9c58763d51156a78de420c55bd64e5276566dc42`

Each cell contains: model, context size, prompt variant, question ID, top_k,
input token count, output reserve, total_required, prompt budget, prompt
SHA-256, fit/overflow status and exclusion reason.

Consistency checks (all passed, errors `[]`):

- `planned + overflow = 94 + 26 = 120`
- unique `run_id`: 120, duplicates: 0
- every `total_required == prompt_tokens + 192`
- every `prompt_budget == context_size - 192`
- every status/reason matches the arithmetic
- all 120 prompt SHA-256 values recomputed from inputs match
- all 3 model SHA-256 values match pinned specs
- no `runs.jsonl`, no synthetic run rows, no generated artifacts

Input SHA-256:

| Input | SHA-256 |
|---|---|
| day22 dataset | `6ed2da16f19f77809d38b85fbfd02576fd5644bd136df9be2bb6b7bd6d16b6e6` |
| day28 retrieval | `e18a9278f68053997323986bd4a243b433d58a813e5ca4728926997461d64b75` |
| eval_rubric.json | `9ae44cd78441433c46af28b0277d66f21f9a41e65dab73fa565491d95270f33d` |
| prompts.py | `5b1fce3de814fee0bf532211b47f36505810e6a175de82470a550bc687a1a41f` |
| matrix.py | `6089d4f0ce46b6d84d8bf2fa518560dc7917dc8ce384561eca5e6ce0bfb347c3` |

## 5. Offline verification (Stage D)

Command: `python3 -B -m unittest -v` on modules:
`test_matrix_accounting`, `test_memory_guard`, `test_prompts`,
`test_security`, `test_config`, `test_smoke_guard`, `test_termination`.

- Tests run: **116**
- Result: **OK**
- Exit code: `0`
- No real models, tokenizer or llama-cli were started by these tests
  (subprocess/Popen and smoke calls are mocked).

Evidence: `offline_tests.stdout`, `offline_tests.stderr`,
`offline_tests.exit_code`, `offline_tests.timestamp`.

## 6. Containment / historical protection

Historical SHA-256 before and after are identical:

| File | SHA-256 |
|---|---|
| results/m3_plan.json | `e6fd61b42f9cfdb9f6eda21578755b1dc26882498902fe3edef92e11a9b08ae8` |
| .../m3_matrix_20261210T140607Z/runs.jsonl | `e8b4a27d40ae31705a14a8ce82d5af54602e1c0a8cdf67bd5d65da6e47530bab` |
| .../progress.json | `ad973b8e4e0f2485a02ac5666806f61c52fd43b5fd3b49600f6612004c3ce584` |
| .../resume_meta.json | `50038e5ad978b4b37de4637fa38ede1dedb3d48fa4e7f9553c7aa56e80b8d926` |

No active `matrix.py`, `llama-cli` or `llama-tokenize` after completion.
No temp directories left. Git status remains `?? gemini-task29/` (no
add/commit/push).

## 7. Confirmation

- Model inference: **not started**
- Matrix run / resume / smoke: **not started**
- E5 / evaluator / aggregate: **not run**
- Guard thresholds: **not changed**
- Historical results: **not modified**

Experimental matrix execution is still not authorized; it requires a separate
explicit user approval.
