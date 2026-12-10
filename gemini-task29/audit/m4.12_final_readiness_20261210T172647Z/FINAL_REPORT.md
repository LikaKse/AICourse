# Day29 — M4.12 Independent Final Readiness Audit

**Status: `NEEDS_CORRECTION`**

Read-only audit. No code was modified. No `matrix.py --run`, `matrix.py --resume`, smoke, `llama-cli`, `llama-tokenize`, inference, E5, evaluator or aggregate was executed. No GGUF was loaded. Historical results and M4.9 plan/manifest were not modified.

Audit directory: `gemini-task29/audit/m4.12_final_readiness_20261210T172647Z/`

---

## 1. Result summary

M4.11 corrections substantially work: plan selection, per-cell guard, most resume checks and historical isolation passed. However, the independent M4.12 regression suite found **three unresolved P2 problems** and three P3 observations.

Testing results:

| Suite | Result |
|---|---|
| Existing offline suite | **232 tests, OK**, exit 0 |
| M4.11 safety suite | **32 tests, OK**, exit 0 |
| Independent M4.12 suite | **32 tests: 29 passed, 3 failed**, exit 1 |

No P1 issue was found. The P2 findings still prevent `READY_FOR_EXPLICIT_APPROVAL`.

---

## 2. Checks performed

| Check | Result |
|---|---|
| `--run` requires `--plan-path` | **PASS** — returns 2; `run_matrix` not called |
| `--resume` requires `--plan-path` | **PASS** — returns 2; `run_matrix` not called |
| SHA checked before writes | **PASS** — wrong `--plan-sha256` returns 2 before any run dir/journal |
| Manifest present and SHA used | **PASS** |
| Corrupt manifest fails closed | **PASS** |
| Missing manifest with explicit SHA fails closed | **FAIL** — accepted (P2) |
| Historical `m3_plan.json` not a fallback | **PASS** — rejected as input and not default |
| New M4.9 plan accepted without source changes | **PASS** — 120 cells, 94 fit, 26 overflow; source SHA unchanged |
| Full 120-cell overflow behavior | **PASS** — 94 mocked spawns, 0 overflow spawns, 26 overflow rows, summary 94/26 |
| Overflow cannot become planned on resume | **PASS** — plan digest mismatch blocks before spawn |
| Guard before every planned cell | **PASS** — order observed: guard, guard+spawn, guard+spawn |
| Preflight FAIL blocks spawn | **PASS** — no row, stopped stage `preflight` |
| Preflight exception | **PASS (P3)** — no spawn/row, but no graceful stopped marker |
| Memory change between cells | **PASS** — second per-cell guard blocks |
| SIGTERM | **PASS** — stop event returns 130 before spawn |
| SIGINT | **PASS (P3)** — no false row; no stopped marker |
| Timeout / nonzero exit | **PASS** — one row, stop, no retry |
| Correct resume | **PASS** — zero spawns, no journal rewrite |
| Wrong canonical/file/source/row plan SHA | **PASS** — fail closed |
| Wrong prompt SHA | **PASS** — fail closed |
| Wrong run_id/config/model/context/question/prompt | **PASS** — fail closed |
| Corrupt JSONL / missing/corrupt run_meta | **PASS** — fail closed |
| Duplicate run_id | **FAIL** — accepted (P2) |
| Truncated journal with existing artifacts | **FAIL** — re-executes and overwrites (P2) |
| Corrupt `progress.json` | **P3** — ignored/regenerated; journal unchanged |
| Protected historical hashes | **PASS** — all match M4.11 |
| Existing offline suite | **PASS** — 232/232 |
| M4.11 safety suite | **PASS** — 32/32 |
| M4.12 regression suite | **FAIL** — 29/32 |

---

## 3. Findings

### P2 — Missing manifest is accepted when `--plan-sha256` is supplied
- Test: `test_missing_manifest_with_explicit_sha_must_fail_closed`
- Actual: `load_verified_plan()` returns the plan; `PlanValidationError` is not raised.
- Cause: `expected_plan_sha256()` falls back to the explicit SHA when the sibling manifest is absent.
- Requirement: a damaged **or missing** manifest must fail closed.
- Evidence: `matrix.py:124` (`expected_plan_sha256`), `matrix.py:304` (`load_verified_plan`).

### P2 — Duplicate `run_id` rows are accepted on resume
- Test: `test_duplicate_run_id_must_fail_closed`
- Actual: resume returns `0`; duplicate identical rows remain; no spawn.
- Requirement: duplicate `run_id` must be an integrity failure and fail closed.
- Evidence: `matrix.py:593` (`_read_jsonl_strict`), `matrix.py:672` (`identity_problem`), `matrix.py:1064` (`run_matrix`).

### P2 — Truncated journal with existing artifacts re-executes and overwrites
- Test: `test_truncated_journal_with_artifacts_must_not_rerun`
- Actual: after removing the last journal row while its answer/metrics exist, resume returns `0`, re-executes the cell (one spawn), and overwrites `answer.txt`.
- Requirement: missing last record / damaged checkpoint must not cause accidental result overwrite.
- Cause: `cell_status()` returns `interrupted` when the artifact directory exists without an attempt; `run_matrix` then reruns the cell.
- Evidence: `matrix.py:756` (`cell_status`), `matrix.py:784` (`if base.exists()`), `matrix.py:1064` (`run_matrix`).

### P3 — Preflight exception has no stopped marker
- Test: `test_preflight_exception_blocks_spawn_and_row`
- Spawn and journal row are correctly absent, but the exception propagates and no `stopped.json`/`summary.json` is written.
- Evidence: `matrix.py:1273` (`memory_guard.preflight()` call is not wrapped).

### P3 — SIGINT has no stopped marker
- Test: `test_sigint_propagates_without_false_success_row`
- `KeyboardInterrupt` propagates; no false success row is written, but no stopped state is produced.
- Evidence: `matrix.py:1064` (`run_matrix`).

### P3 — Corrupt `progress.json` is silently regenerated
- A corrupt `progress.json` does not fail closed; resume ignores it and rewrites a valid progress file. The journal remains unchanged.
- This is acceptable only if `progress.json` is explicitly documented as non-authoritative; `runs.jsonl` remains the source of truth.

---

## 4. Test evidence

### Existing offline suite
```text
Ran 232 tests in 3.653s
OK
exit code 0
```

### M4.11 safety suite
```text
Ran 32 tests in 0.741s
OK
exit code 0
```

### Independent M4.12 suite
```text
Ran 32 tests in 4.765s
FAILED (failures=3)
exit code 1
```

Failures:

```text
FAIL: test_missing_manifest_with_explicit_sha_must_fail_closed
FAIL: test_duplicate_run_id_must_fail_closed
FAIL: test_truncated_journal_with_artifacts_must_not_rerun
```

All tests use mocks/fixtures. No real model, tokenizer, smoke or matrix execution occurred.

---

## 5. Protected artifact hashes

M4.9 plan/manifest (unchanged):

| Artifact | SHA-256 |
|---|---|
| `results/m4.9_plan_20261210T170825Z/plan.json` | `a69ab73faf5eaa87a54bb91f602ca256645903f8f606461395eacf901bcba651` |
| `results/m4.9_plan_20261210T170825Z/manifest.json` | `a38fe88e8f0aaf5ae7d10abe9c58763d51156a78de420c55bd64e5276566dc42` |

Historical results (unchanged):

| Artifact | SHA-256 |
|---|---|
| `results/m3_plan.json` | `e6fd61b42f9cfdb9f6eda21578755b1dc26882498902fe3edef92e11a9b08ae8` |
| historical `runs.jsonl` | `e8b4a27d40ae31705a14a8ce82d5af54602e1c0a8cdf67bd5d65da6e47530bab` |
| historical `progress.json` | `ad973b8e4e0f2485a02ac5666806f61c52fd43b5fd3b49600f6612004c3ce584` |
| historical `resume_meta.json` | `50038e5ad978b4b37de4637fa38ede1dedb3d48fa4e7f9553c7aa56e80b8d926` |

Code hashes remain identical to M4.11:

| File | SHA-256 |
|---|---|
| `matrix.py` | `e2fae5e7153d44e32750cd3b7e252e86830bdd53c9363cc3a8ea6112007ac540` |
| `tests/test_matrix_accounting.py` | `ddf3597e6797fe18dd0f6c03edc527428f42178c7b9156e156ce2bce56fa0f5e` |
| `tests/test_m411_safety.py` | `02d24dfdc023db70bfc852bd77f9554c9f76e8b2b12a1e1ca087d70b753bf5ab` |
| `README.md` | `df9e86833ff2b00cb253a8b0c74c3a6b102df9340db564c526efa1987745dd28` |
| `DEMO.md` | `fe897ad9ddcc80a6d80a3bc9e4736d75e0e049336decacc621f060f631696158` |

---

## 6. Execution paths inspected

- `matrix.main --run` with missing, wrong, valid and historical plan paths.
- `matrix.main --run --resume` with missing/valid plan paths.
- `load_verified_plan` / `validate_plan` / manifest and SHA validation.
- `run_matrix` fresh bootstrap, overflow branch, per-cell guard, spawn path.
- `run_matrix` resume: run_meta, plan SHA, journal rows and artifacts.
- `_read_jsonl_strict`, `identity_problem`, `cell_status`.
- `smoke.run_one` intercepted with mocks (no real `subprocess.Popen`).
- Timeout, nonzero exit, SIGTERM, simulated SIGINT, preflight exception and memory change.

---

## 7. New audit artifacts

| Artifact | SHA-256 |
|---|---|
| `checks.json` | `7741718a7e83c5d903fac70da8431a329532c880c3dd4151786fef531af66c94` |
| `regression_m412.py` | `3a893c4b62577563186d3ce2134bdae862f679034c674f169a68a021670d7afa` |
| `regression_tests.stdout` | `e083183c8206766558fd635d69aebc9fe7b78138462e4f084db71b4c5b359c80` |
| `regression_tests.stderr` | `f6a1993140fca682bf0cae2b2fb25fad66cbf0277a8bb9379f8a72f0bbfbfecf` |
| `regression_tests.exit_code` | `4355a46b19d348dc2f57c046f8ef63d4538ebb936000f3c9ee954a27460dd865` |
| `all_tests.stdout` | `2b5a455bb8d3c15dcb8a82fbc40b58f377f6dbc829ea70fb4463962c878ace3e` |
| `all_tests.stderr` | `d4cf8e881b45e127d1f1cf1f992306060552e447e7141b94c75de34090965ae6` |
| `all_tests.exit_code` | `9a271f2a916b0b6ee6cecb2426f0b3206ef074578be55d9bc94f6f3fe3ab86aa` |
| `m411_tests.stdout` | `d5d06649df8919c02cf3ffd621d53d393160d8eafdae336c406b39cf8544f77b` |
| `m411_tests.stderr` | `d5f87f0dcd23abc8dec05e30db246c2787ce256a3206d772009348b81d4301be` |
| `m411_tests.exit_code` | `9a271f2a916b0b6ee6cecb2426f0b3206ef074578be55d9bc94f6f3fe3ab86aa` |

---

## 8. Required corrections (not implemented in this audit)

1. Require a valid sibling manifest even when `--plan-sha256` is provided; missing manifest must fail closed.
2. Reject duplicate `run_id` rows in `runs.jsonl` during resume before any write.
3. Treat artifacts without a corresponding journal row as an integrity error on resume, or otherwise prevent re-execution/overwrite of existing artifacts after journal truncation.
4. Optional P3 hardening: catch preflight exceptions and SIGINT to write a stopped marker; document or validate `progress.json` as non-authoritative.

Per M4.12 rules, no code was changed during this audit.

---

## 9. Status

**`NEEDS_CORRECTION`**

The experimental matrix remains forbidden. A separate correction stage and a new independent audit are required before explicit approval.
