# Day29 — M4.18 Independent Security Re-Audit

**Status: `PASS`**

Read-only audit. No source, test, README/DEMO, manifest, plan, Guard or
historical result was modified. No real model, matrix, smoke, `llama-cli`,
`llama-tokenize`, inference, GGUF, E5, evaluator or aggregate was executed. No
`git add`, `commit` or `push` was performed.

Audit directory:
`gemini-task29/audit/m4.18_independent_security_audit_20261210T185121Z/`

Environment: macOS/APFS, Python 3.12.6. Branch `main`; repository state:
`gemini-task29/` untracked.

---

## 1. Result

| Area | Result |
|---|---|
| F1 hard links | **CONFIRMED FIXED** |
| F2 descriptor/TOCTOU | **CONFIRMED FIXED** |
| F3 lock ordering / crash recovery | **CONFIRMED FIXED** |
| F4 resume evidence uniqueness | **CONFIRMED FIXED** |
| F5 plan creation race | **CONFIRMED FIXED** |
| F6 concurrency flake / runtime ownership | **CONFIRMED FIXED (test-only flake; runtime independently verified)** |
| New P0/P1/P2 | **none** |
| New P3 observations | 8 (residual/durability; see `findings.md`) |
| Full offline regression | **PASS** |
| Historical artifacts | **unchanged** |

`PASS` means: F1/F2 independently confirmed, F3–F6 corrected, no new P1/P2,
regression passes, history preserved, and no unexplained changes. M4.18 does
**not** authorize the matrix.

---

## 2. Baseline and change review

`git status` shows only `?? gemini-task29/` and `git diff --stat` is empty; the
project has no tracked VCS history for this directory. Therefore there is no
literal git diff to inspect. The review used:

- M4.17 `checksums_before.txt`/`checksums_after.txt` and
  `preservation_diff.txt` to identify the M4.17 changed set;
- the current hashes exactly match M4.17's post-state (33/33 code/docs/tests
  entries, 6/6 protected entries);
- line-by-line review of `safeio.py`, `matrix.py`, `smoke.py`, `README.md`,
  `tests/test_m417_security.py`, `tests/test_m417_concurrency.py`, and the two
  corrected audit copies.

M4.17 changed exactly: `safeio.py`, `matrix.py`, `smoke.py`, `README.md`; added
two maintained test files and two corrected audit copies. No other source or
historical file differs.

During M4.18 itself, `checksums_before.txt` and `checksums_after.txt` are
identical for all categories (6 protected, 33 code/docs/tests, 203 previous
audit artifacts). The audit created only files in its own directory; the
`probe_m418.py` temp fixtures were removed by `TemporaryDirectory`.

---

## 3. F1 — hard links

Independently reproduced (44-test probe; 13 F1 tests):

- `write_text`, `append_text`, `atomic_write_json` on hard links: refuse;
  external content, inode and link count unchanged.
- `smoke.RunArtifacts` refuses hard-linked artifacts.
- `matrix.run_matrix(resume=True)` with a hard-linked `runs.jsonl` or
  `answer.txt`: code 2 before spawn, external unchanged.
- Hard link injected between `stat` and `os.replace`: write succeeds, external
  inode untouched (entry replacement).
- Hard link injected during append: refused, external unchanged.
- Mid-write and replace failures: old target preserved, temp cleaned.
- Existing mode 0640 preserved; 10×8 concurrent appends preserve all 80 rows;
  150 atomic replacements never expose partial JSON.

Mechanism: unique `O_EXCL` temp + `os.replace`, hard-linked writable targets
rejected, append under parent-directory `flock`. Details in `f1_hardlink.md`.

## 4. F2 — descriptor traversal / TOCTOU

Independently reproduced (10 F2 tests):

- Every component is opened via `dir_fd` with `O_NOFOLLOW | O_DIRECTORY`.
- Parent-directory swap after validation, before temp creation, before
  `os.replace`, and under 120-write concurrent churn: external directory stays
  empty; data lands in the verified (possibly renamed) directory.
- Final-component symlinks, directories/FIFOs and `..` are rejected.
- Static source check confirms `dir_fd`, `src_dir_fd`, `dst_dir_fd`,
  `follow_symlinks=False`, `O_NOFOLLOW`, `O_DIRECTORY`.
- macOS/APFS native checks: `dir_fd` open/stat/replace/link, directory `flock`,
  blocking append while the lock is held, cross-process lock — all supported.
- Mixed append + atomic write (50+50) finishes without deadlock.

Details in `f2_toctou.md`.

## 5. F3–F6

**F3.** Instrumented lock ordering: every `plan.json`/`run_meta.json`/
`preflight.json` write sees the lock held. Crash states were simulated:

- `.m4.lock` only → adopted;
- `plan.json`+`preflight.json` → adopted, plan rebound;
- `run_meta.json` present → fresh refused, resume completes;
- `runs.jsonl` only / unrelated file → fresh refused, data intact;
- symlinked/hard-linked lock file → refused, external sentinel intact;
- two fresh runs → {0,2}, one spawn, one row;
- resume + fresh → fresh 2, journal unchanged mid-run;
- cross-process lock + SIGKILL → second refused, lock released after kill.

**F4.** Two resumes at a frozen second produce two distinct
`summary_resume_<UTC>_<pid>_<token>.json` files; the first sentinel is
preserved. Same for `stopped_resume`.

**F5.** 12 concurrent `write_plan()` writers: exactly one winner, 11
`PermissionError`, valid JSON, no temp files. Existing target unchanged.
`os.link` failure cleans the temp. Symlink target refused.

**F6.** Runtime ownership is independently demonstrated (not via the corrected
test alone): two fresh runs {0,2}, two resumes [0,2], cross-process lock and
SIGKILL release. 20/20 runs of the independent concurrency probe. The frozen
M4.15 test is flaky by construction: 11/20 pass, 9/20 fail with
`[2, 'KeyError']` because of per-thread nested `mock.patch`; the corrected copy
and maintained tests are 20/20. Details in `concurrency.md`.

---

## 6. Regression

All offline/mocked. Full commands and logs in `regression.txt`.

| Suite | Tests | Exit | Result |
|---|---:|---:|---|
| `unittest discover -s tests -t .` | 259 | 0 | OK |
| `tests.test_m411_safety` | 32 | 0 | OK |
| M4.12 regression | 32 | 0 | OK |
| M4.13 regression | 14 | 0 | OK |
| M4.14 locked regression | 18 | 0 | OK |
| M4.14 original (frozen) | 18 | 1 | 17 pass; 1 obsolete concurrency test |
| M4.15 corrected copy | 13 | 0 | OK |
| M4.15 frozen original | 13 | 1 | 12 pass; 1 known test-only flake |
| M4.16 corrected copy | 67 | 0 | OK |
| M4.16 frozen probe | 67 | 1 | 58 pass; 9 expected old-behaviour inversions |
| M4.17 security + concurrency | 27 | 0 | OK |
| `tests.test_security` (secret scan) | 5 | 0 | OK |
| **M4.18 independent probe** | **44** | **0** | **OK** |

`test_no_secrets.py` does not exist in this repository; the equivalent
secret/env/cloud scan is `tests.test_security`, run explicitly (5/5) and inside
discovery. No issue was masked.

20-run concurrency evidence: frozen 11/9, corrected 20/0, M4.17 maintained
20/0, M4.18 independent 20/0 (`concurrency_20x.txt`).

---

## 7. Preservation

`checksums_before.txt` vs `checksums_after.txt` (`preservation.txt`):

| Section | Before | After | Changed | Added |
|---|---:|---:|---:|---:|
| Protected artifacts | 6 | 6 | **0** | 0 |
| Code/docs/tests | 33 | 33 | **0** | 0 |
| Previous audit artifacts | 203 | 203 | **0** | 0 |

Protected unchanged: M4.9 `plan.json`/`manifest.json`, historical
`results/m3_plan.json`, historical `runs.jsonl`, `progress.json`,
`resume_meta.json`. Current code hashes exactly match M4.17's post-state.

`git diff --check` exit 0 (no tracked changes), no secret patterns/env files/
cloud clients, no `tmp*` directories or project-level `.tmp` files. Guard
(`memory_guard.py`) hash unchanged; limits untouched.

---

## 8. New findings

No new P0/P1/P2. Eight P3 observations are documented in `findings.md` with
file/line, reproduction, actual/expected, impact and recommendation:

- O1 advisory lock can be defeated by unlinking `.m4.lock` (same-user);
- O2 renaming an open directory moves data with the inode;
- O3 stale `.tmp` files are not garbage-collected;
- O4 `run_dir` symlinks are resolved before confinement checks (in-project
  redirection only; outside-project refused);
- O5 historical guard applies to plan paths, not `run_dir` (existing history
  remains non-adoptable);
- O6 directory `fsync` errors are swallowed;
- O7 `exclusive_write_json` temp-unlink failure can leave a second link;
- O8 `_write_all` does not handle a theoretical zero-byte write return.

These are residual/durability issues, not confinement bypasses; O1/O2/O3 were
already documented in M4.17. See `limitations.md`.

---

## 9. Matrix admission conditions

M4.18 **does not** authorize the experimental matrix. Before any real run:

1. The user reviews and explicitly accepts the P3 residual risks (advisory
   lock, same-user rename/unlink, best-effort directory durability).
2. The run directory remains `0700` and the same-user trust boundary is
   explicit.
3. An explicit written approval names the exact plan path and SHA-256 and the
   exact `--run --approved` command.
4. A fresh Memory Guard preflight passes at execution time; no Guard limit is
   relaxed.
5. Any further code change invalidates this PASS and requires a new
   independent audit.

---

## 10. Status

`PASS` — F1/F2 independently confirmed fixed; F3–F6 corrected; no new P1/P2;
full offline regression passes; protected and historical artifacts unchanged;
no real model was run.

Matrix execution remains forbidden until the conditions above are met and the
user gives separate explicit approval.
