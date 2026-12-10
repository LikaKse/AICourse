# Day29 — M4.16 Independent Security Re-Audit

**Status: `NEEDS_CORRECTION`**

Read-only audit. No production code, test, README, DEMO, plan, manifest or
historical result was modified. No `matrix --run/--resume`, smoke,
`llama-cli`, `llama-tokenize`, inference, GGUF load, E5, evaluator or aggregate
was executed. All fixtures are offline/mocked in isolated temporary
directories; every experiment spawn site was mocked. No `git add`, `commit` or
`push` was performed.

Audit directory:
`gemini-task29/audit/m4.16_independent_readiness_20261210T182733Z/`

---

## 1. Result summary

M4.15 fixes the issues they claim to fix: plan TOCTOU, single-owner run lock,
symlink/path traversal for all critical run files and smoke artifacts. **No P1
was found.** Independent probing of the two mechanisms the task explicitly asks
about — hard links and directory replacement between check and write — found
**two P2 gaps** and four P3 observations.

| Check | Result |
|---|---|
| Plan snapshot / manifest TOCTOU | **PASS** |
| RunLock single-owner semantics and release paths | **PASS** |
| safeio symlink/traversal/non-regular protection (all 14 critical files) | **PASS** |
| safeio hard links | **FAIL — F1 (P2)** |
| safeio directory swap between check and write | **FAIL — F2 (P2)** |
| smoke.py safeio integration | **PASS** |
| Resume invariants (manifest, duplicates, unbound artifacts, guard, SIGINT, progress, 26 overflow) | **PASS** |
| Old M4.14 concurrency test assessment | **PASS — test assumption was obsolete, not a product defect** |
| Full offline regression | **PASS** |

Because two P2 findings remain, `READY_FOR_EXPLICIT_APPROVAL` is **not**
granted. The experimental matrix remains forbidden.

---

## 2. Findings

### F1 (P2) — Hard links escape the run root

`assert_safe_path()` rejects symlinks, non-regular targets and outside-root
paths, but never checks `st_nlink`. `write_text()` and `append_text()` then open
the validated path and write to the inode. A pre-existing hard link in the run
directory therefore redirects the write to the external file:

- `runs.jsonl -> <external inode>`: a resume append modifies the external file.
  Reproduced end-to-end through `matrix.run_matrix(resume=True)`.
- `answer.txt`/`stdout.txt`/`stderr.txt`/`metrics.json` and the other smoke
  artifacts: `RunArtifacts.write_text` truncates the external inode.
- `atomic_write_json()` is **not** affected, because `os.replace()` swaps the
  directory entry and leaves the external inode untouched.

Reproductions (all in `probe_m416.py`):

- `ObservationResidualRisk.test_f1_hardlink_write_escapes_the_run_root`
- `ObservationResidualRisk.test_f1_hardlink_append_escapes_the_run_root`
- `ObservationResidualRisk.test_f1_matrix_journal_append_escapes_run_root`

Impact: a hard link planted in a run directory (same precondition as the
symlinks M4.15 already rejects) can corrupt protected external/historical
files. Suggested fix (not applied): reject `st_nlink > 1` before and after open,
or require `O_EXCL` for first creation.

### F2 (P2) — Directory swap between validation and open

`assert_safe_path()` validates directory components with path-based checks;
`write_text()`, `append_text()` and `atomic_write_json()` open/mkstemp the same
path later. Only the final component is protected by `O_NOFOLLOW`, so a
directory replaced by a symlink after `ensure_dir()` returns redirects
`os.open()`/`mkstemp()` outside the run root. Reproduced deterministically for
the write, append and atomic paths:

- `ObservationResidualRisk.test_f2_directory_swap_before_open_writes_outside`

Impact: a racing writer can create/overwrite artifact-named files in an
arbitrary directory (for example a historical run directory). Suggested fix
(not applied): dirfd/`openat` traversal with `O_NOFOLLOW | O_DIRECTORY` for
every component.

### F3 (P3) — Fresh run directory created before the lock

`matrix.py:1388` creates the run directory; the lock is acquired at
`matrix.py:1394`. The exclusive `mkdir` prevents double spawn, but a death in
that window leaves an empty timestamp directory that permanently refuses both
fresh and resume. `README.md:506` overstates "lock before fresh-run writes".

### F4 (P3) — Same-second resume evidence collision

`summary_resume_<utc_stamp>.json` and `stopped_resume_<utc_stamp>.json`
(`matrix.py:1634-1638`) use one-second granularity (`utc_stamp()`), so two
sequential resumes in the same second overwrite the first resume summary.
Primary data (`runs.jsonl`, historical `summary.json`) is not affected.
Reproduced by `test_f4_same_second_resume_summary_is_overwritten` with a frozen
stamp.

### F5 (P3) — `write_plan` exists-check is racy

`matrix.py:525-527` checks `target.exists()` and then calls `os.replace()` via
`atomic_write_json()`. A concurrent writer of the same `--plan-out` can be
silently replaced. Historical paths are still refused before this point.

### F6 (P3) — M4.15 fresh-run concurrency test is flaky

`regression_m415.py::test_two_fresh_runs_same_dir_one_owner` starts three
`mock.patch` contexts separately inside each worker thread
(`regression_m415.py:271-279`). If the losing thread exits its patch context
first, it restores the original `smoke.run_one` while the winning thread is
still running; the winner then calls the real `run_one` and fails with
`KeyError: 'q01'`. Twenty isolated runs gave **10 pass / 10 fail**; the same
test passed in the logged single suite run. This is audit-test reliability, not
a runtime locking defect: the corrected M4.14 test and the M4.16 probes use one
shared patch context and were stable (20/20 and 10/10). Evidence:
`m415_flake_probe.txt`.

---

## 3. Independent TOCTOU verification

`load_verified_plan()` was exercised with fresh fixtures (a temp copy of the
frozen 120-cell plan plus a sibling manifest), not only with M4.15 tests:

| Probe | Result |
|---|---|
| Hash and parser consume the same snapshot (file swapped during parse) | **PASS** — parser receives the hashed bytes; loaded plan is the original |
| Swap before read | **PASS** — SHA mismatch, source untouched |
| Swap during read (different bytes returned) | **PASS** — SHA mismatch, one plan read |
| Truncated/mixed snapshot | **PASS** — rejected |
| Swap immediately after read | **PASS** — loaded plan is the snapshot |
| Manifest `plan_path` mismatch | **PASS** — rejected |
| Missing manifest even with explicit SHA | **PASS** — rejected |
| Explicit SHA conflicting with manifest | **PASS** — rejected |
| Wrong manifest SHA | **PASS** — rejected, no side effects |
| Symlinked manifest | **PASS** — rejected by safeio |
| Plan symlink escaping the project | **PASS** — rejected |
| Historical plan as input | **PASS** — rejected |
| Refusal reaches `run_matrix`/spawn | **PASS** — returns 2, no call |
| Schema, version, counts, duplicate/missing/extra cells, overflow/status, top_k, budgets, model SHA, tokenizer | **PASS** — every mutation rejected |

The 120-cell fixture still hashes to
`a69ab73f…bcba651` and counts 120 / 94 planned / 26 overflow.

---

## 4. RunLock and concurrency verification

| Probe | Result |
|---|---|
| Two concurrent resumes | **PASS** — one owner; second returns 2; exactly one spawn and one journal row |
| Two concurrent fresh runs (barrier start) | **PASS** — one owner; second returns 2; one spawn, one row |
| Resume in progress vs fresh attempt | **PASS** — fresh returns 2, journal unchanged while resume is mid-cell |
| Second owner before journal read | **PASS** — corrupt journal reports "locked", not invalid JSON; bytes unchanged |
| Release after normal completion | **PASS** |
| Release after exception | **PASS** |
| Release after Memory Guard failure | **PASS** — code 4, no spawn, lock reacquirable |
| Release after SIGINT | **PASS** — `stopped.json` stage `sigint`, lock reacquirable |
| Simulated process death (all fds closed) | **PASS** — next owner acquires; `.m4.lock` is not unlinked |
| Symlinked `.m4.lock` | **PASS** — resume refused with 2, external sentinel untouched |
| Timestamp collision | **PASS** — refused, no files added |
| Duplicate journal `run_id` | **PASS** — refused before spawn |
| Unbound artifacts without a journal row | **PASS** — refused before spawn |
| Atomic temp-file uniqueness (24 threads) | **PASS** — valid JSON, no `.tmp` leftovers |

The lock covers the whole locked body: journal reads, binding checks, model and
guard checks, preflight/resume_meta writes, per-cell spawn, journal append,
progress, summary and stopped writes. The fresh-run `mkdir` is the one write
outside the lock (F3).

---

## 5. safeio verification

Every critical name was probed directly and, for artifacts, through
`RunArtifacts`:

`runs.jsonl`, `progress.json`, `run_meta.json`, `preflight.json`,
`stopped.json`, `summary.json`, `plan.json`, `answer.txt`, `metrics.json`,
`stdout.txt`, `stderr.txt` (plus `system.txt`, `prompt_user.txt`,
`command.txt`).

| Attack | Result |
|---|---|
| Symlink to external file (write/append/atomic) | **PASS** — all rejected; sentinel preserved |
| Symlink to external directory | **PASS** — rejected; external dir empty |
| Nested symlink component | **PASS** — rejected |
| `..` traversal and outside-root path | **PASS** — rejected |
| Non-regular target (directory, FIFO) | **PASS** — rejected before open |
| Final component swapped to symlink before open | **PASS** — `O_NOFOLLOW` blocks it |
| Atomic replace and append ordering | **PASS** |
| Hard link | **FAIL — F1** |
| Directory swapped after check, before write | **FAIL — F2** |

`atomic_write_json()` over a hard link was verified safe (entry replaced,
external inode unchanged), which narrows F1 to `write_text`/`append_text`
(the journal and smoke artifacts).

---

## 6. smoke.py verification

- Every artifact write goes through `safeio.write_text`
  (`smoke.RunArtifacts.write_text`).
- Symlinks for all seven artifact names are rejected; external sentinels keep
  their bytes.
- A symlinked cell directory is rejected at `RunArtifacts` construction.
- An artifact path that escapes the run root is rejected.
- `run_one()` raises on the unsafe path **before** `subprocess.Popen`; the mock
  Popen was never called and the external directory stayed empty.
- Existing regular artifacts are replaced only on an explicit write (intended
  retry behaviour); refusal paths never touch existing data.

---

## 7. Old M4.14 concurrency test assessment

Original `regression_m414.py::test_concurrent_resume_does_not_double_execute`
used a two-party `threading.Barrier` inside the mocked spawn, requiring **both**
resumes to reach the spawn barrier at the same time. With single-owner locking
that is precisely the unsafe behaviour that must not happen: the second resume
is refused before spawn (returns 2), so the barrier never opens. In the observed
run the failure was `[2, KeyError('q01')]`: one owner was correctly refused, and
the winner then hit the real `run_one` because the losing thread had restored
its own nested `mock.patch` context. The original assumption was obsolete, not a
product defect.

The corrected `regression_m414_locked.py::test_concurrent_resume_is_single_owner`
uses an `entered`/`release` pair: the first owner blocks inside the mocked
spawn, the second must return 2, then the first is released. It asserts one
spawn and one journal row. This does **not** lose the double-spawn check; it
strengthens it by asserting the exact single-owner outcome, and it is stable
(20/20 isolated runs). The two-fresh-run barrier probe in M4.16 covers
simultaneously-started acquisition and avoids the per-thread patch nesting that
makes the M4.15 fresh-run test flaky (F6). The original file is preserved
unchanged and was re-run: 17/18 pass, only the obsolete test fails.

---

## 8. Test commands and results

Executed from `gemini-task29`. All suites are offline/mocked.

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover -s tests -t .
# Ran 232 tests — OK — exit 0

PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest -v tests.test_m411_safety
# Ran 32 tests — OK — exit 0

PYTHONPATH="$PWD" PYTHONDONTWRITEBYTECODE=1 python3 -B \
  audit/m4.12_final_readiness_20261210T172647Z/regression_m412.py
# Ran 32 tests — OK — exit 0

PYTHONPATH="$PWD" PYTHONDONTWRITEBYTECODE=1 python3 -B \
  audit/m4.13_corrections_20261210T175326Z/regression_m413.py
# Ran 14 tests — OK — exit 0

PYTHONPATH="$PWD" PYTHONDONTWRITEBYTECODE=1 python3 -B \
  audit/m4.15_corrections_20261210T181636Z/regression_m414_locked.py
# Ran 18 tests — OK — exit 0

PYTHONPATH="$PWD" PYTHONDONTWRITEBYTECODE=1 python3 -B \
  audit/m4.15_corrections_20261210T181636Z/regression_m415.py
# Ran 13 tests — OK — exit 0 (single run; see F6 for the flaky fresh-run test)
# 20 isolated runs of LockAndConcurrency.test_two_fresh_runs_same_dir_one_owner:
#   10 pass / 10 fail — evidence in m415_flake_probe.txt

PYTHONPATH="$PWD" PYTHONDONTWRITEBYTECODE=1 python3 -B \
  audit/m4.16_independent_readiness_20261210T182733Z/probe_m416.py
# Ran 67 tests — OK — exit 0
# 62 acceptance probes + 5 characterisation probes that reproduce F1/F2/F4

PYTHONPATH="$PWD" PYTHONDONTWRITEBYTECODE=1 python3 -B \
  audit/m4.14_independent_readiness_20261210T180416Z/regression_m414.py
# Ran 18 tests — 17 passed, 1 failed (obsolete test) — exit 1
```

Logs and exit codes: `all_tests.*`, `m411_tests.*`, `m412_tests.*`,
`m413_tests.*`, `m414_locked_tests.*`, `m415_tests.*`, `m416_probe.*`,
`m414_original_tests.*` in the audit directory.

### Preservation checks in the full-plan probe

Full 120-cell mocked run: **94 spawns, 26 overflow rows, 0 overflow spawns**,
summary `completed_valid=94`, `context_overflow=26`; mandatory manifest, plan
SHA, duplicate run_id, unbound artifacts, per-cell guard, SIGINT/stopped.json
and derived progress.json all passed.

---

## 9. Preservation

`checksums_before.txt` and `checksums_after.txt` are identical (excluding the
timestamp header): **CHECKSUMS_MATCH**.

Protected files unchanged:

| Artifact | SHA-256 |
|---|---|
| M4.9 plan.json | `a69ab73faf5eaa87a54bb91f602ca256645903f8f606461395eacf901bcba651` |
| M4.9 manifest.json | `a38fe88e8f0aaf5ae7d10abe9c58763d51156a78de420c55bd64e5276566dc42` |
| `results/m3_plan.json` | `e6fd61b42f9cfdb9f6eda21578755b1dc26882498902fe3edef92e11a9b08ae8` |
| historical `runs.jsonl` | `e8b4a27d40ae31705a14a8ce82d5af54602e1c0a8cdf67bd5d65da6e47530bab` |
| historical `progress.json` | `ad973b8e4e0f2485a02ac5666806f61c52fd43b5fd3b49600f6612004c3ce584` |
| historical `resume_meta.json` | `50038e5ad978b4b37de4637fa38ede1dedb3d48fa4e7f9553c7aa56e80b8d926` |

All M4.15 code, tests, README and DEMO hashes also match before/after.

---

## 10. Residual risk / limitations

- The run lock is advisory (`flock`); it protects cooperating Day29 processes,
  not an unrelated process that ignores the lock file.
- Crash recovery was simulated by closing the lock fd; no experiment process
  was spawned.
- F2 was reproduced by deterministically swapping the directory in the
  validation-to-open window; no live racing attacker process was used.
- `.m4.lock` intentionally remains on disk after completion.
- No fix was applied; F1/F2/F3/F4/F5 are reported for a future correction stage.

---

## 11. Status

`NEEDS_CORRECTION` — no P1; two P2 findings (F1 hard links, F2 directory-swap
TOCTOU) and four P3 observations prevent `READY_FOR_EXPLICIT_APPROVAL`.

The experimental matrix remains forbidden until the findings are addressed and
a further independent audit plus explicit user approval are obtained.
