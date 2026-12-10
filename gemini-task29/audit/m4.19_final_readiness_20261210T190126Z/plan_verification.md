# M4.19 plan verification

**Approved plan (selected evidence-based, not automatically):**

```
results/m4.9_plan_20261210T170825Z/plan.json
```

Absolute path:
`/Users/ksevskayanzela/work/AICourse/gemini-task29/results/m4.9_plan_20261210T170825Z/plan.json`

| Property | Value |
|---|---|
| Plan file SHA-256 | `a69ab73faf5eaa87a54bb91f602ca256645903f8f606461395eacf901bcba651` |
| Canonical plan SHA-256 (`matrix.plan_sha256`) | `b5ef957290beab3cc959dd05a2d36bd9eaa57126180c9df11af2b7e35ade544b` |
| Schema / version | `day29-m3-plan` / `day29-m4.9` |
| Cells | **120** |
| Planned / context_overflow | **94 / 26** |
| Duplicate run_id | **0** (120 unique) |
| Manifest | `results/m4.9_plan_20261210T170825Z/manifest.json` |
| Manifest plan_path | `results/m4.9_plan_20261210T170825Z/plan.json` (matches) |
| Manifest plan_sha256 | `a69ab73f…bcba651` (matches file SHA) |
| Manifest counts | 120 / 94 / 26 (matches) |
| `load_verified_plan()` | accepted; returned file SHA `a69ab73f…bcba651` |

## Plan candidates

`find results` shows multiple plan-looking files:

```
results/emergency_m4.9_stop_.../{plan.json,post/plan.json,post_wave2/plan.json,prestop/plan.json,wave2_prestop/plan.json}
results/m3_matrix_20261210T140607Z/plan.json        (historical)
results/m3_plan.json                                (historical)
results/m4.9_plan_20261210T170825Z/plan.json        (approved)
```

There is exactly **one** `manifest.json`, and it points to the M4.9 plan with
the matching SHA. The M4.16/M4.17/M4.18 reports, M4.9 plan SHA and the
explicit `--plan-path` in DEMO all identify this plan. Historical `m3_plan.json`
is explicitly rejected by `load_verified_plan()`; the emergency copies are
snapshots of an interrupted run. The M4.9 plan is therefore unambiguous.

## Configuration checks

| Check | Result |
|---|---|
| `output_reserve` / `max_output_tokens` | 192 / 192 |
| `context_top_k` | `{1024: 1, 2048: 3}` |
| `question_top_k` | `q03_task_errors: 5`, `q04_fetched_at: 5` |
| Tokenizer SHA | `1df3bd47…99c9ea` — matches local binary |
| Tokenizer build / commit | `b13044` / `d9fdc03b…38ff630` |
| Model keys | exactly the 3 configured models |
| `..` / unsafe path fields in plan | none |
| Artifact paths | no external artifact paths in plan; matrix constructs paths under the run directory |

## Models (read-only verification, no inference)

| Key | Path | Exists | Symlink | nlink | SHA-256 |
|---|---|---:|---:|---:|---|
| qwen2.5-0.5b-instruct-q4_k_m | `gemini-task27/models/qwen2.5-0.5b/qwen2.5-0.5b-instruct-q4_k_m.gguf` | yes | no | 1 | `74a4da8c…a9db` VERIFIED |
| qwen2.5-0.5b-instruct-q8_0 | `gemini-task29/models/qwen2.5-0.5b/qwen2.5-0.5b-instruct-q8_0.gguf` | yes | no | 1 | `ca59ca7f…844e` VERIFIED |
| smollm2-360m-instruct-q4_k_m | `gemini-task29/models/smollm2-360m/SmolLM2-360M-Instruct-Q4_K_M.gguf` | yes | no | 1 | `16c7f166…9e63` VERIFIED |

`models.verify_model()` status: **VERIFIED** for all three. No GGUF was loaded
into memory; only file reads/hashes and static metadata checks.

## Resource limits

Plan-level limits are unchanged: output reserve 192, tokenizer safety 8,
context sizes 1024/2048. Memory Guard thresholds are unchanged (see
`memory_guard.md`). No limit was relaxed for M4.19.

## Result

Plan is valid, matches its manifest, contains 120 unique cells (94 planned,
26 overflow), and points to verified model/tokenizer artifacts. **PASS.**
