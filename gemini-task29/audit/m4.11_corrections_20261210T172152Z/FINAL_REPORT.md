# Day29 — M4.11 Matrix Execution Safety Corrections

**Status: `CORRECTIONS_COMPLETE`**

Offline-only implementation. No `llama-cli`, `llama-tokenize`, inference,
smoke, matrix execution, E5, evaluator or aggregate was run. No model was
loaded. Historical results and the M4.9 plan/manifest were not modified.

Audit directory: `gemini-task29/audit/m4.11_corrections_20261210T172152Z/`

---

## 1. Summary of corrections

### P1 — Explicit plan selection and SHA binding

Implemented in `matrix.py`:

- `--plan-path` is now mandatory for `--run` and `--resume`.
- `--plan-sha256` can provide the expected file SHA; otherwise a sibling
  `manifest.json` must provide `plan_sha256`.
- Explicit SHA and manifest SHA must agree; missing or conflicting values fail
  closed.
- `validate_plan()` verifies schema, `plan_version=day29-m4.9`, 120-cell
  configuration compatibility, 12 configs × 10 questions, model/context/
  prompt/question/top-k mapping, 192-token reserve, budgets, totals,
  overflow reasons, prompt SHA format, model SHA values and tokenizer SHA/
  build/commit.
- The historical `results/m3_plan.json` is rejected as a run input and is
  never a fallback.
- `--run` creates a fresh timestamped run directory without requiring a
  pre-existing `runs.jsonl`.
- Fresh runs write `run_meta.json` binding the run to:
  - canonical plan SHA-256;
  - run `plan.json` file SHA-256;
  - source plan file SHA-256;
  - plan version.

### P1 — Per-cell memory guard

- A full `memory_guard.preflight()` now runs immediately before **every**
  planned cell, not only at matrix start/config change.
- A failed preflight prevents `smoke.run_one` / spawn.
- Runtime guard remains active after spawn.
- Guard failure stops the matrix; no automatic retry.

### P2 — Resume integrity

- Resume requires `run_meta.json` and validates canonical plan SHA, run plan
  file SHA, source plan SHA and plan version before writing anything.
- Every restored row is checked for `run_id`, `config_id`, `model_key`,
  `context_size`, `prompt_id`, `question_id`, `plan_sha256` and
  `prompt_sha256`.
- Any mismatch, corrupt journal or corrupt/missing `run_meta.json` returns
  fail-closed before modifying the journal.
- Historical runs without `run_meta.json` cannot be resumed.

### P2 — Historical isolation

- `is_historical_result_path()` protects the legacy plan and artifacts under
  `m3_matrix_*`, `m3_smoke_*` and `emergency_*`.
- `write_plan()` refuses historical targets and refuses to overwrite any
  existing plan.
- `--plan` and `--refresh` require an explicit `--plan-out`; they cannot use
  the historical plan as input/output.
- `--plan-out` is checked before tokenizer work begins.
- Existing run directories are never overwritten; new runs use a new
  timestamped directory.

### Overflow behavior

All 26 M4.9 overflow cells remain classified as `context_overflow`. A fresh
run journals them with `plan_sha256` and `prompt_sha256` and never calls
`smoke.run_one` for them. On resume, missing overflow journal rows are still
not synthesized; plan/status counting remains authoritative.

---

## 2. Changed files

| File | SHA-256 |
|---|---|
| `matrix.py` | `e2fae5e7153d44e32750cd3b7e252e86830bdd53c9363cc3a8ea6112007ac540` |
| `tests/test_matrix_accounting.py` | `ddf3597e6797fe18dd0f6c03edc527428f42178c7b9156e156ce2bce56fa0f5e` |
| `tests/test_m411_safety.py` (new) | `02d24dfdc023db70bfc852bd77f9554c9f76e8b2b12a1e1ca087d70b753bf5ab` |
| `README.md` | `df9e86833ff2b00cb253a8b0c74c3a6b102df9340db564c526efa1987745dd28` |
| `DEMO.md` | `fe897ad9ddcc80a6d80a3bc9e4736d75e0e049336decacc621f060f631696158` |

`tests/test_matrix_accounting.py` was updated only to add `run_meta.json` and
row-level plan hashes to its resume fixtures.

---

## 3. Test results

Full offline suite:

```text
Ran 232 tests in 3.399s
OK
exit code 0
```

New M4.11 safety suite: **32 tests**, all passing. It covers:

- explicit plan selection (`--plan-path`);
- plan file SHA / manifest SHA / conflict rejection;
- plan structure, version and configuration compatibility;
- all 26 overflow cells excluded from spawn;
- safe fresh-run bootstrap without prior `runs.jsonl`;
- resume with correct hashes;
- resume with wrong plan/file/source/prompt hashes;
- corrupted/missing `run_meta.json` and corrupt journal;
- per-cell preflight before first and second cells;
- no spawn when preflight fails;
- no automatic retry after a failed cell;
- refusal to overwrite historical plans/artifacts.

All tests use mocks/fixtures. No real model, tokenizer, smoke, inference or
matrix run was invoked.

---

## 4. Protected artifact confirmation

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

No active `matrix.py`, `llama-cli` or `llama-tokenize`. No temp test dirs
remain. No Git add/commit/push.

---

## 5. New audit artifacts

| Artifact | SHA-256 |
|---|---|
| `checks.json` | `b1efb43f9d735e08fd96738eecad8d960ec4e02ca53d20419b8851f98aba0de4` |
| `changed_files.txt` | `017312baa5e4a04e0cf78c3425d8f7d0f43eb1801be204813753e71e5b0837ed` |
| `offline_tests.stdout` | `46a81e672855eb29d76ee0d420a458543ac1268f659341d7fb2ac5c690631f28` |
| `offline_tests.stderr` | `d524d542c87bfcb7aad0ed23945d3aaa295dcb99543a6a6a11eeca845e742acc` |
| `offline_tests.exit_code` | `9a271f2a916b0b6ee6cecb2426f0b3206ef074578be55d9bc94f6f3fe3ab86aa` |

---

## 6. Confirmation and status

- Model inference: **not started**
- Matrix execution/resume: **not started**
- Smoke: **not started**
- `llama-cli` / `llama-tokenize`: **not started**
- E5/evaluator/aggregate: **not run**
- Memory thresholds: **unchanged**
- Historical files: **unchanged**
- M4.9 plan/manifest: **unchanged**

**`CORRECTIONS_COMPLETE`**

The experimental matrix remains forbidden until a separate M4.12 audit and
explicit user approval.
