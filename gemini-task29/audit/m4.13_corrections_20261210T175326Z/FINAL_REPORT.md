# Day29 — M4.13 Resume Integrity and Fail-Closed Corrections

**Status: `CORRECTIONS_COMPLETE`**

Offline implementation. No `matrix.py --run`, `matrix.py --resume`, smoke,
`llama-cli`, `llama-tokenize`, inference, E5, evaluator or aggregate was
executed. No GGUF was loaded. Historical results and the M4.9 plan/manifest
were not modified.

Audit directory: `gemini-task29/audit/m4.13_corrections_20261210T175326Z/`

---

## 1. Baseline and final protected hashes

Baseline was recorded before any edit in `baseline_sha256.txt`; final hashes
are in `final_sha256.txt`. They are identical.

| Artifact | SHA-256 |
|---|---|
| `results/m4.9_plan_20261210T170825Z/plan.json` | `a69ab73faf5eaa87a54bb91f602ca256645903f8f606461395eacf901bcba651` |
| `results/m4.9_plan_20261210T170825Z/manifest.json` | `a38fe88e8f0aaf5ae7d10abe9c58763d51156a78de420c55bd64e5276566dc42` |
| `results/m3_plan.json` | `e6fd61b42f9cfdb9f6eda21578755b1dc26882498902fe3edef92e11a9b08ae8` |
| historical `runs.jsonl` | `e8b4a27d40ae31705a14a8ce82d5af54602e1c0a8cdf67bd5d65da6e47530bab` |
| historical `progress.json` | `ad973b8e4e0f2485a02ac5666806f61c52fd43b5fd3b49600f6612004c3ce584` |
| historical `resume_meta.json` | `50038e5ad978b4b37de4637fa38ede1dedb3d48fa4e7f9553c7aa56e80b8d926` |

---

## 2. Corrections implemented

### P2 — Mandatory manifest
`expected_plan_sha256()` now always requires a valid sibling `manifest.json`.
An explicit `--plan-sha256` is optional but must equal the manifest SHA.
Missing, corrupt or mismatched manifests raise `PlanValidationError` before a
run directory or any journal write. `load_verified_plan()` still checks the
actual plan file SHA before loading.

### P2 — Duplicate `run_id`
`_read_jsonl_strict()` now tracks every `run_id` and raises on a duplicate
before `run_matrix()` can validate, write or spawn. Duplicate rows are never
auto-cleaned or rewritten.

### P2 — Unbound artifacts
`unbound_artifact_problem()` detects `answer.txt` and/or `metrics.json` for a
cell with no journal row. On resume this is an integrity failure before model
verification, preflight or any write. The journal and existing artifacts remain
byte-identical; no spawn occurs.

### P3 — Preflight exception and SIGINT
- Per-cell preflight exceptions are caught, recorded in
  `stopped.json` as `stage=preflight_exception` with error type/reason, no row
  is written, no spawn occurs, and the original exception is re-raised.
- Simulated SIGINT during a cell records `stopped.json` `stage=sigint`, writes
  no false success row, does not retry, and re-raises `KeyboardInterrupt`.
- `main` installs a SIGINT stop handler in addition to SIGTERM, using the
  normal stop/checkpoint path.

### P3 — `progress.json`
`progress.json` is explicitly a **derived cache**, not an authoritative
checkpoint. `runs.jsonl` plus validated artifacts are authoritative. Resume
never trusts progress; a corrupt progress file is regenerated from the
validated journal without changing the journal.

---

## 3. Test results

All suites passed:

| Suite | Result |
|---|---|
| Existing offline tests | **232 tests, OK**, exit 0, 3.795 s |
| M4.11 safety tests | **32 tests, OK**, exit 0, 0.751 s |
| M4.12 regression tests (original suite) | **32 tests, OK**, exit 0, 5.211 s |
| New M4.13 regression tests | **14 tests, OK**, exit 0, 0.306 s |

M4.12's three previous failures now pass:

```text
test_missing_manifest_with_explicit_sha_must_fail_closed
test_duplicate_run_id_must_fail_closed
test_truncated_journal_with_artifacts_must_not_rerun
```

M4.13 tests cover:

- missing manifest with explicit SHA;
- corrupt manifest;
- mismatched manifest;
- explicit SHA/manifest mismatch;
- duplicate run_id;
- duplicate run_id at the end of a 50-line journal;
- missing journal row with `answer.txt`;
- missing journal row with `metrics.json`;
- missing journal row with both files;
- byte-identical journal/artifacts after refusal;
- preflight exception with `stopped.json` and no false row;
- simulated SIGINT with `stopped.json` and no false row;
- corrupt `progress.json` regeneration;
- protected-file hashes.

No real model, tokenizer, smoke or matrix execution occurred; all runner paths
were mocked.

---

## 4. Changed files

| File | SHA-256 |
|---|---|
| `matrix.py` | `e09005ec93deac2ce5a278b2ddda6a2d0a605170a824691208490982dfc0a3ae` |
| `README.md` | `f7ee3e1e5c132475684586d65779bb18ec5c16e11065d6b19d2ded240ec06778` |
| `audit/m4.13_corrections_20261210T175326Z/regression_m413.py` (new audit test) | `bd81bbe023fbb130a57fac3b5a8bf030d88e2773146ed053a69c42e30b98f133` |

`tests/test_matrix_accounting.py`, `tests/test_m411_safety.py` and `DEMO.md`
were not modified in M4.13.

---

## 5. New audit artifacts

| Artifact | SHA-256 |
|---|---|
| `FINAL_REPORT.md` | see final answer / `SHA256SUMS.txt` |
| `checks.json` | `e6a6b33ccbe440aa5618e9c44784762e779dd94fb6638a1f04be2f041472fab9` |
| `regression_m413.py` | `bd81bbe023fbb130a57fac3b5a8bf030d88e2773146ed053a69c42e30b98f133` |
| `m413_tests.stdout` | `963d9550dff3b4f1b1c8f06a8ce3f413b6481acac7aff11788735a8a4c3f9b64` |
| `m413_tests.stderr` | `36541c2001f2128789875f66f2ec54f5eb304aca3a1b8e3aec739c2d4ddf8b36` |
| `m413_tests.exit_code` | `9a271f2a916b0b6ee6cecb2426f0b3206ef074578be55d9bc94f6f3fe3ab86aa` |
| `all_tests.stdout` | `02a5293de5dcbaeafd9c8ad719de8e010ee909f28dc508be7c9b01e54204b059` |
| `all_tests.stderr` | `81b43fa2bc82f980f8fde6da866abe57ee18d9ff6a30fe314562a2d2091f3244` |
| `m411_tests.stdout` | `a4e27bf10025e11b8adefa27339c5052a492a16dc2a81f3de36cb3bf518efdca` |
| `m411_tests.stderr` | `40b6527a1998e5e795078a297b9174ce61874b7df6cda3959b48a2e7255a82b8` |
| `m412_tests.stdout` | `3738395f22b5b9c215679f91097a9bfcd85b6d2e8856b061b0f0a0387dfdafeb` |
| `m412_tests.stderr` | `6cff75fb5c0e1bd0ab2424500c4f3aa2a00421e21cdca3ee6d88eb11ea614f2e` |
| `baseline_sha256.txt` | `c0f1c1204dc54587b157274df11cc619bd3240541a5f1be7bbaf42260aaf56b8` |
| `final_sha256.txt` | `fb7556c8f61f78f852fd6ee4c2eaa93202ebfd88877f8b104d85729ee12ad81f` |

`SHA256SUMS.txt` contains the complete list and self-verification.

---

## 6. Confirmation

- Matrix execution/resume: **not started**
- Smoke: **not started**
- `llama-cli` / `llama-tokenize`: **not started**
- Inference / GGUF loads: **not performed**
- E5/evaluator/aggregate: **not run**
- Memory thresholds: **unchanged**
- Historical results: **unchanged**
- M4.9 plan/manifest: **unchanged**
- Git add/commit/push: **not performed**

**`CORRECTIONS_COMPLETE`**

The experimental matrix remains forbidden until an independent M4.14 audit and
explicit user approval.
