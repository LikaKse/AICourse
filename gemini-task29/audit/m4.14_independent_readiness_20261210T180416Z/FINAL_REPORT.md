# Day29 — M4.14 Independent Final Readiness Audit

**Status: `NEEDS_CORRECTION`**

Read-only audit. No source code, README, DEMO, plan, manifest or historical result was modified. No `matrix.py --run`, `matrix.py --resume`, smoke, `llama-cli`, `llama-tokenize`, inference, E5, evaluator, aggregate or GGUF load was executed. All runner checks used isolated temporary fixtures and mocks.

Audit directory: `gemini-task29/audit/m4.14_independent_readiness_20261210T180416Z/`

---

## 1. Executive summary

M4.13's repaired paths pass: mandatory manifest, duplicate `run_id`, unbound artifacts, per-cell guard, SIGINT/preflight checkpoints and derived `progress.json`. The existing 232 offline tests, 32 M4.11 tests, 32 M4.12 tests and 14 M4.13 tests all pass.

The independent M4.14 suite found **one P1 and two P2 security problems** not covered previously:

1. **P1 — TOCTOU plan substitution**: the plan file is hashed, then separately read/parsed; a swap between those operations is accepted. An overflow cell can be changed to planned and loaded while the original SHA/run_meta are retained.
2. **P2 — concurrent resume is unsafe**: no run-directory lock or lease. Two resumes race; one crashed on the shared `preflight.json.tmp`, while the other completed.
3. **P2 — symlinked `runs.jsonl` is followed**: resume appended to an external file through a symlink, resulting in a write outside the run directory.

Because unresolved P1/P2 exist, the result is **NEEDS_CORRECTION**, not READY.

---

## 2. Findings

### P1 — TOCTOU between plan SHA and plan parsing
- Test: `test_plan_hash_toctou_does_not_accept_swapped_plan` (failed)
- Evidence: a modified plan with 95 planned / 25 overflow was accepted after the original file was swapped following the hash check; expected 94/26.
- Cause: `load_verified_plan()` calls `models.sha256_file()` at `matrix.py:317`, then separately reads/parses the file at `matrix.py:323` without re-hashing the bytes actually parsed.
- Impact: a local race can replace a validated plan; an overflow cell can be reclassified as planned and potentially launched while the source SHA/run_meta still bind the original bytes.
- Required fix: hash and parse the same immutable byte snapshot, or read once and verify SHA on those exact bytes before validation/use.

### P2 — Concurrent resume/run is not locked
- Test: `test_concurrent_resume_does_not_double_execute` (failed)
- Evidence: two resume threads produced `[FileNotFoundError, 0]`. One process crashed on `preflight.json.tmp`; the other completed. There is no run-directory lock or lease.
- Cause: `_atomic_write_json()` uses a shared `<target>.tmp` name (`matrix.py:576-583`); `run_matrix()` has no lock around validation, metadata/checkpoint writes, journal append or spawn. `runs.jsonl` append is also unlocked (`matrix.py:1308`, `matrix.py:1391`).
- Additional risk: fresh runs use second-resolution `utc_stamp()` with an `exists`/`mkdir` race (`matrix.py:1116`, `matrix.py:1244`).
- Impact: concurrent `--resume`/`--run` can crash, leave partial metadata, or race toward duplicate journal rows and double execution.
- Required fix: exclusive run-dir/lease lock acquired before validation, held through journal/checkpoint writes and spawn; use unique temp files per writer.

### P2 — Symlinked journal escapes the run directory
- Test: `test_symlinked_journal_cannot_write_outside_run_dir` (failed)
- Evidence: resume returned `0` and the external target of `runs.jsonl` grew from 0 to 609 bytes.
- Cause: symlinked `runs.jsonl` is not rejected; ordinary append mode follows it.
- Impact: a crafted run directory can redirect journal writes outside the allowed directory.
- Required fix: reject symlinks for journal/artifact/checkpoint paths, use `O_NOFOLLOW` and verify each path is inside the resolved run directory.

### P3 — Initial preflight exception has no stopped marker
- An exception in the initial preflight returns 4 before the run directory exists, so no `stopped.json` is written. No spawn or false success row occurs; this is a diagnostics/checkpoint gap only.

### P3 — `--plan`/`--refresh` output has no manifest
- M4.13 requires a sibling manifest for `--run`/`--resume`, but generator/refresh paths only write plan JSON. A newly generated plan cannot be run until a manifest is created separately. This is fail-closed workflow friction, not a launch bypass.

---

## 3. Checks performed

| Check | Result |
|---|---|
| Manifest missing with explicit SHA | PASS — fails closed |
| Corrupt/mismatched manifest | PASS — fails closed |
| Valid manifest/plan | PASS |
| `--plan`/`--refresh` explicit outputs | PASS |
| `--run`/`--resume` require `--plan-path` | PASS |
| Historical plan rejected | PASS |
| Duplicate `run_id` before writes | PASS — 40-line journal duplicate rejected |
| Artifacts without journal row | PASS — no spawn, bytes unchanged |
| Per-cell guard order | PASS |
| Preflight exception stopped marker | PASS |
| SIGINT stopped marker / no false row | PASS |
| Corrupt `progress.json` derived | PASS — journal unchanged, regenerated |
| Path outside project | PASS — refused |
| Overflow full 120 cells | PASS — 94 spawns, 26 overflow never spawned |
| TOCTOU plan substitution | **FAIL (P1)** |
| Concurrent resume | **FAIL (P2)** |
| Symlinked journal | **FAIL (P2)** |
| Protected file hashes | PASS — identical before/after |
| All required existing suites | PASS |

---

## 4. Test commands and results

Executed from `gemini-task29`:

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover -s tests -t .
# Ran 232 tests in 3.842s — OK — exit 0

PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest -v tests.test_m411_safety
# Ran 32 tests in 0.867s — OK — exit 0

PYTHONPATH="$PWD" PYTHONDONTWRITEBYTECODE=1 python3 -B \
  audit/m4.12_final_readiness_20261210T172647Z/regression_m412.py
# Ran 32 tests in 5.037s — OK — exit 0

PYTHONPATH="$PWD" PYTHONDONTWRITEBYTECODE=1 python3 -B \
  audit/m4.13_corrections_20261210T175326Z/regression_m413.py
# Ran 14 tests in 0.458s — OK — exit 0

PYTHONPATH="$PWD" PYTHONDONTWRITEBYTECODE=1 python3 -B \
  audit/m4.14_independent_readiness_20261210T180416Z/regression_m414.py
# Ran 18 tests in 3.898s — 15 passed, 3 failed — exit 1
```

M4.14 failures:

```text
test_plan_hash_toctou_does_not_accept_swapped_plan
test_concurrent_resume_does_not_double_execute
test_symlinked_journal_cannot_write_outside_run_dir
```

All tests are offline/mocked. No model, tokenizer, smoke, matrix CLI or Popen was used.

---

## 5. Protected hashes (before and after)

Identical; `checksums_before.txt` vs `checksums_after.txt`.

| Artifact | SHA-256 |
|---|---|
| M4.9 plan.json | `a69ab73faf5eaa87a54bb91f602ca256645903f8f606461395eacf901bcba651` |
| M4.9 manifest.json | `a38fe88e8f0aaf5ae7d10abe9c58763d51156a78de420c55bd64e5276566dc42` |
| `results/m3_plan.json` | `e6fd61b42f9cfdb9f6eda21578755b1dc26882498902fe3edef92e11a9b08ae8` |
| historical `runs.jsonl` | `e8b4a27d40ae31705a14a8ce82d5af54602e1c0a8cdf67bd5d65da6e47530bab` |
| historical `progress.json` | `ad973b8e4e0f2485a02ac5666806f61c52fd43b5fd3b49600f6612004c3ce584` |
| historical `resume_meta.json` | `50038e5ad978b4b37de4637fa38ede1dedb3d48fa4e7f9553c7aa56e80b8d926` |

No source file changed during M4.14. `matrix.py` remains `e09005ec…`, README `f7ee3e1e…`, DEMO `fe897ad9…`, task tests unchanged.

---

## 6. No real runs

- `matrix.py --run`: not executed
- `matrix.py --resume`: not executed
- smoke: not executed
- `llama-cli` / `llama-tokenize`: not executed
- inference / GGUF loads: not performed
- E5 / evaluator / aggregate: not executed
- Memory thresholds: unchanged
- Git add/commit/push: not performed

No active `matrix.py`, `llama-cli` or `llama-tokenize`; no temporary test directories remain.

---

## 7. New audit artifacts

| Artifact | SHA-256 |
|---|---|
| `findings.json` | `1473a62eb23169ce250e9d20e8c926888fcf87209d4427747ce4cb295783629e` |
| `checksums_before.txt` | `5720660d1b7b6106e4a15e6fd6465f31fe6cca8997b9c410cdfa35edc069863f` |
| `checksums_after.txt` | `a6b348308a8c6168b902dd2e4b8b9b49f4bf8a2ef82d73c5631aeec21b0b16a1` |
| `regression_m414.py` | `3ed9ef0ca2c1e17f8e78e67318fa9e122950f96252d732aa5b915e97123113f7` |
| `regression_tests.stdout` | `802d673583b08ed04854187ce5999469528b4a35843af09dc7cf8b0fd1a0c03f` |
| `regression_tests.stderr` | `29b1f1178b35ade6408a6fdc426814e5eb13e88face9dd2a456f946f6e54c738` |
| `all_tests.stdout` | `dfd51fb90c24d02db882588cdfdf3f063322d06948abd6dc9ebc82b047475f93` |
| `all_tests.stderr` | `3a75c1eddca66c3d4d067489263fd121d2a8c2c7445bc2fdd9d8b719719ce6f5` |
| `m411_tests.stdout` | `f0d059e7d5b9c24c9a4d567ff3d3638e2104f07300e646ce103a475e8fa074da` |
| `m412_tests.stdout` | `a5f84c7bb37ce6b4d5a0371a786b3540ace58ce0113a17c3962a55021ef9a4ec` |
| `m413_tests.stdout` | `c8be3cf59537c5db16b7d1e89b9adf623b6bf2ab4c0643656f41e430b3a537f9` |
| `SHA256SUMS` | see final answer |

---

## 8. Required corrections (not implemented in this audit)

1. Make plan hashing and parsing use the same immutable bytes; re-hash parsed content before validation/use.
2. Add an exclusive run-directory/lease lock around validation, checkpoint/journal writes and spawn; use per-writer unique temp files; make fresh run-dir creation atomic.
3. Reject symlinked journal/artifact/checkpoint paths and verify resolved paths remain inside the run directory; use `O_NOFOLLOW`.
4. Optional P3: write a stopped marker for initial-preflight exceptions and emit a manifest with `--plan`/`--refresh`.

Per M4.14 rules, no code was modified.

---

## 9. Status

**`NEEDS_CORRECTION`**

The experimental matrix must not be started. A separate correction stage and a new independent audit are required before explicit approval.
