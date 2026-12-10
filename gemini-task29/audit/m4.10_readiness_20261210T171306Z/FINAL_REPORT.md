# Day29 — M4.10 Final Matrix Readiness Audit

**Status: `NEEDS_CORRECTION`**

Read-only audit. No `llama-cli`, `llama-tokenize`, inference, smoke, `matrix.py`,
E5, evaluator or aggregate was run. No historical result, M4.9 plan or manifest
was modified. No fixes were applied.

Audit directory: `gemini-task29/audit/m4.10_readiness_20261210T171306Z/`

---

## 1. Executive summary

The M4.9 plan itself is internally consistent: 120 cells, 12 configurations,
26 overflow cells, correct model/tokenizer hashes, correct 192-token reserve,
and correct context arithmetic. Current memory preflight passes.

However, the matrix is **not ready for explicit approval** because the
sanctioned CLI cannot execute the M4.9 plan, and the guard is not applied
before every cell:

1. `matrix.py --run --approved` loads the historical
   `results/m3_plan.json` (115 fit / 5 overflow), not the M4.9 plan.
   There is no `--plan-path`/`--plan-file` option.
2. `--resume` cannot bootstrap a fresh M4.9 plan directory because it requires
   an existing `runs.jsonl`.
3. Memory start-threshold preflight runs only at matrix start and when the
   configuration changes (every 10 cells). Within a configuration,
   `smoke.run_one` collects memory and scans processes, but does not evaluate
   start thresholds before spawning the next cell.

**Do not run `matrix.py --run --approved` now.** It would use the historical
plan and could launch 21 cells that the M4.9 plan correctly classifies as
`context_overflow`.

---

## 2. Checks performed

| # | Check | Result | Evidence |
|---:|---|---|---|
| 1 | Matrix configuration vs M4.9 plan | **PASS** | 12 configs × 10 questions = 120; 0 missing/extra; 10 cells per config; 40 per model; 60 per context; 60 P1 / 60 P2 |
| 2 | 120 cells integrity | **PASS** | 120 unique `run_id`; top-k formula correct in all cells; no duplicates; `prompt_tokens_measured` present |
| 3 | 26 overflow handling | **PASS*** | All 26 have `status=context_overflow`, reason, `prompt_tokens > budget`, `total_required > context`; fresh-run branch skips spawn and journals the overflow row |
| 4 | Model SHA-256 | **PASS** | All 3 GGUF sizes and SHA-256 match config, plan and actual files |
| 5 | Tokenizer SHA-256 | **PASS** | `1df3bd475272f1bb7395ff103616f989fb66346f4a33c1bf39ff32d94799c9ea` matches pinned config and plan |
| 6 | Output reserve / context budget | **PASS** | Reserve 192 everywhere; budget = context − 192; total = prompt + 192; fit max total 977 @1024 and 2000 @2048, no exact-limit cell |
| 7 | Plan / manifest integrity | **PASS** | Plan file SHA matches manifest; all manifest input hashes match current files |
| 8 | Default plan selection by CLI | **FAIL** | `--run` loads historical `results/m3_plan.json`; no plan-path option |
| 9 | Resume bootstrap safety | **FAIL** | Fresh plan dir cannot start via `--resume`; missing `runs.jsonl` raises an error |
| 10 | Resume / checkpoint mechanics | **PARTIAL** | Append-only journal, fsync, atomic progress, summary protection and identity checks pass; row-level plan/prompt hash validation is missing |
| 11 | Memory guard before each launch | **FAIL** | Start preflight is per-config, not per-cell; no start-threshold evaluation before each spawn |
| 12 | Dangerous automatic retries | **PASS** | One pass over cells; break on non-completed/guard/timeout/signal; no retry loop; `demo.sh` does not run matrix |
| 13 | Historical-result conflicts | **PARTIAL** | Historical hashes unchanged; new run dirs are separate; residual hazards listed below |
| 14 | Current fail-closed preflight | **PASS** | exit 0; violations `[]`; available 8212.195 MiB; swap free 934.5 MiB; pressure 1 |
| 15 | Offline tests | **PASS** | 116 tests, `OK`, exit 0 |

\* On resume, previously missing overflow journal rows are intentionally not
synthesized; plan/status counting still classifies all 26 as overflow.

---

## 3. Findings requiring correction

### P1 — M4.9 plan is not wired into the matrix CLI
`matrix.py` has a single hard-coded `PLAN_PATH = results/m3_plan.json`
(`matrix.py:43`). `--run` calls `load_plan()` without an argument
(`matrix.py:1089`, `matrix.py:1124`). The M4.9 plan at
`results/m4.9_plan_20261210T170825Z/plan.json` is never selected.

Consequences:
- `--run --approved` would use the historical plan: 115 planned / 5 overflow.
- 21 cells that M4.9 marks `context_overflow` would be launched by the old
  plan. Their prompts exceed the context budget.
- `--resume` requires `runs.jsonl` (`matrix.py:790-806`), so it cannot
  bootstrap a fresh M4.9 plan directory.
- There is no `--plan-path`, `--plan-file`, or equivalent CLI argument.

Required correction: add an explicit, hash-checked plan path for `--run`, or
an equally explicit bootstrap mechanism that does not overwrite
`results/m3_plan.json`. The selected plan must be the M4.9 plan and its
SHA-256/version must be validated before any launch.

### P1 — Guard is not run before every potential launch
`run_matrix` calls `memory_guard.preflight()` at matrix start
(`matrix.py:822`) and when `config_id` changes (`matrix.py:923`). A
configuration contains 10 cells, so cells 2–10 of each config are not
preflighted.

In `smoke.run_one`:
- before spawn: `collect_memory()` (`smoke.py:450`) and process scan
  (`smoke.py:461`);
- the memory sample is not evaluated against start thresholds before
  `subprocess.Popen` (`smoke.py:566`);
- runtime `memory_guard.evaluate(...)` starts only after spawn
  (`smoke.py:605`).

Required correction: evaluate the start-phase guard immediately before every
cell launch (or explicitly document and approve a per-config policy). A
post-spawn runtime guard is not a substitute for a pre-launch check.

### P2 — Resume does not validate row-level plan/prompt identity
`identity_problem` checks only config/model/context/prompt/question
(`matrix.py:395-411`). It does not compare a row’s `plan_sha256` or
`prompt_sha256` with the current plan. In the CLI resume path, the stored
`plan.json` and the passed plan are read from the same file, so the hash check
at `matrix.py:805` is effectively file-to-itself. Manually replacing
`plan.json` in an existing run dir could let old rows be accepted as valid for
a new plan; prompt-hash inconsistency may only surface later in aggregate.

Required correction: validate row `plan_sha256` (and prompt identity) on
resume, and bind the run dir to an immutable plan digest.

### P2 — Historical-write and run-id hazards
- `--plan` and `--refresh` write the default historical
  `results/m3_plan.json` (`matrix.py:241-247`, `matrix.py:1089-1100`).
  They must not be used as a workaround for plan selection.
- The M4.9 plan reuses historical `run_id`s (`C01_q01…` etc.). A normal fresh
  run uses a new timestamped directory and does not collide, but manual mixing
  with `results/m3_matrix_20261210T140607Z` is not protected at row level.

Required correction: keep the historical plan read-only, make plan selection
explicit, and reject mixed run directories through row-level plan hashes.

---

## 4. What is already correct

- **Plan coverage:** 120/120 expected cells; 12 configs × 10 questions.
- **Overflow:** 26 cells; 94 fit. All 26 have a reason and exceed the actual
  context budget. Largest input is 2129 tokens (`C04_q02_tool_routing`,
  SmolLM2, ctx 2048, P2, top_k 3; budget 1856, total 2321).
- **Model SHA:** qwen q4 `74a4da8c…`, qwen q8 `ca59ca7f…`,
  SmolLM2 `16c7f166…` — all match plan/config/actual files.
- **Tokenizer SHA:** `1df3bd47…` — matches pinned config and plan.
- **Reserve/budget:** 192 output reserve; `context − 192` budget; no fit cell
  is at or above the context limit.
- **Plan/manifest:** plan file `a69ab73f…`, manifest `a38fe88e…`; manifest
  input hashes all match.
- **Offline tests:** 116 tests, `OK`, including matrix accounting, resume,
  fail-closed guard, prompt identity, security and termination modules.
- **Current preflight:** PASS (exit 0), so there is no external memory blocker
  at audit time.

---

## 5. Status and required action

**`NEEDS_CORRECTION`**

Corrections are required before any explicit approval:

1. Wire the M4.9 plan to a sanctioned `--run` path with SHA validation.
2. Provide a safe fresh-start/bootstrap path that does not require an existing
   `runs.jsonl` and does not overwrite `results/m3_plan.json`.
3. Enforce start-phase memory guard before every cell spawn.
4. Validate row-level `plan_sha256`/`prompt_sha256` on resume.
5. Keep `--plan`/`--refresh` away from the historical plan, or make their
   target explicit and non-historical.

No matrix, resume, smoke or inference was run. The experimental matrix remains
unauthorized.

---

## 6. Artifact SHA-256

| Artifact | SHA-256 |
|---|---|
| M4.9 plan file | `a69ab73faf5eaa87a54bb91f602ca256645903f8f606461395eacf901bcba651` |
| M4.9 plan canonical hash | `b5ef957290beab3cc959dd05a2d36bd9eaa57126180c9df11af2b7e35ade544b` |
| M4.9 manifest | `a38fe88e8f0aaf5ae7d10abe9c58763d51156a78de420c55bd64e5276566dc42` |
| Audit checks.json | `1cb39bb2f5c07ee2621f2a0e244ae7329f58c2265f24c9bea84647e1eff7be2c` |
| Audit preflight.json | `e4ebdfd88dd6a57da3c66f0bcaf44340c37ba9f1178d75798ed2973ff704e7f0` |
| Audit offline_tests.stdout | `8194e71656806a30dfc3b43b5372b962a1fa2404d0ab950da38824e7675ec10a` |
| Audit offline_tests.stderr | `4c3cb563e98c9b708aa31856e93a1f9ba260119fe9e96dcd520ecc21b19439e8` |

Historical files (unchanged):

| File | SHA-256 |
|---|---|
| `results/m3_plan.json` | `e6fd61b42f9cfdb9f6eda21578755b1dc26882498902fe3edef92e11a9b08ae8` |
| historical `runs.jsonl` | `e8b4a27d40ae31705a14a8ce82d5af54602e1c0a8cdf67bd5d65da6e47530bab` |
| historical `progress.json` | `ad973b8e4e0f2485a02ac5666806f61c52fd43b5fd3b49600f6612004c3ce584` |
| historical `resume_meta.json` | `50038e5ad978b4b37de4637fa38ede1dedb3d48fa4e7f9553c7aa56e80b8d926` |

No active `matrix.py`, `llama-cli` or `llama-tokenize`; no Git add/commit/push.
