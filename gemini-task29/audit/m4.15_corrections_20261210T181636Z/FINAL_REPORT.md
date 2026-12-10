# Day29 — M4.15 Security Corrections

**Status: `CORRECTIONS_COMPLETE`**

Offline/mocked implementation. No matrix run/resume, smoke, `llama-cli`,
`llama-tokenize`, inference, E5, evaluator, aggregate or GGUF load was
executed. M4.9 plan/manifest and historical results were not modified.

Audit directory: `gemini-task29/audit/m4.15_corrections_20261210T181636Z/`

---

## 1. Fixes

### P1 — TOCTOU plan substitution
`load_verified_plan()` now:

1. reads the plan file once into an immutable byte snapshot;
2. verifies the manifest SHA against those exact bytes;
3. parses that same byte snapshot;
4. validates the schema, counts, overflow classification and configuration.

A file swap after hashing or during reading cannot change the parsed plan.
Tests cover swap after hash, altered bytes during read, manifest mismatch,
no-spawn on refusal, and source-file preservation.

### P2 — Concurrent run/resume
- Added `RunLock` using non-blocking `fcntl.flock` on `<run_dir>/.m4.lock`.
- Resume acquires the lock before reading/validating/writing the journal or
  spawning; a second owner is refused with exit code 2.
- Fresh runs create the run directory with exclusive `mkdir` and then acquire
  the same lock. Timestamp collisions are refused, not overwritten.
- Lock is released on normal return, exceptions and guard/error paths.
- The lock file is not auto-unlinked; a crashed owner's `flock` is released by
  the kernel and the next process can safely acquire it.
- Journal append remains exclusive for the lock owner.
- Atomic JSON writes now use `mkstemp()` unique temp names, eliminating shared
  `.tmp` collisions.

Tests cover two resumes, two fresh runs, lock busy/release, crash recovery,
single spawn, no duplicate journal row, and no artifact overwrite.

### P2 — Symlink/path traversal
Added `safeio.py` and routed critical I/O through it:

- `runs.jsonl` — read and append with `O_NOFOLLOW` + `O_APPEND`;
- `progress.json`, `run_meta.json`, `preflight.json`, `stopped.json`,
  `summary.json`, `plan.json` — atomic JSON writes and reads with safe paths;
- `answer.txt`, `metrics.json`, `stdout.txt`, `stderr.txt` — safe artifact
  writes from `smoke.RunArtifacts`;
- all critical paths reject symlinked components, non-regular files and paths
  outside the resolved run directory;
- `..`/outside-root paths are refused;
- refusal happens before spawn and preserves external files byte-for-byte.

Tests cover a symlink for each critical run file, symlinked artifacts,
symlinked config directory, external paths, path traversal, and the smoke
artifact writer.

---

## 2. Test results

| Suite | Result |
|---|---|
| Existing offline tests | **232 passed, OK**, exit 0, 3.756 s |
| M4.11 safety tests | **32 passed, OK**, exit 0, 1.031 s |
| M4.12 regression tests | **32 passed, OK**, exit 0, 5.583 s |
| M4.13 regression tests | **14 passed, OK**, exit 0, 0.466 s |
| M4.14 original suite | **17/18 passed**, exit 1; 1 obsolete concurrency test |
| M4.14 corrected compatibility suite | **18/18 passed, OK**, exit 0, 4.191 s |
| M4.15 security regression tests | **13/13 passed, OK**, exit 0, 0.281 s |

### Known test drift (P3)

The original M4.14 test
`test_concurrent_resume_does_not_double_execute` required both concurrent
resumes to enter the mocked spawn barrier. That assumption is incompatible
with the required single-owner lock: the second process is now safely refused
before spawn. The original test is preserved unchanged in the M4.14 audit
directory; the corrected M4.14-compatible test
(`regression_m414_locked.py`) passes 18/18. This is a test-assumption issue,
not a product failure.

All test logs are in the audit directory:
`all_tests.*`, `m411_tests.*`, `m412_tests.*`, `m413_tests.*`,
`m414_tests.*`, `m414_locked_tests.*`, `regression_tests.*`.

---

## 3. Changed files

| File | SHA-256 |
|---|---|
| `matrix.py` | `741bba2a992369fb5e9da1215ab3bbd8a2bb801e1cf4d30735073a49faba7b8a` |
| `smoke.py` | `08e494a568e9c9ed8d613b9dc58e0fa98d5cd20fcecb9da8964408ca58ad9004` |
| `safeio.py` (new) | `1fbc22823436f66b8e1947250d5f8393941f32c9c95e695bad2d7abe3408c545` |
| `README.md` | `2145d39b1d82f81197b4ce6d450ba26127cfcdc6fbb655617a90aea742f9cf09` |
| `audit/.../regression_m415.py` (new) | `e841b4d63b2ba3612cd221bc20945d8297235391cef983119176d28e9a9268d3` |
| `audit/.../regression_m414_locked.py` (new) | `a4b8c68619ab8f8c989c5ac17aea5e1d0efad7e2d2f76a811d2fed5593b92c25` |

`tests/test_matrix_accounting.py`, `tests/test_m411_safety.py`, `DEMO.md` and
the original M4.14 test are unchanged.

---

## 4. Protected hashes

Baseline was taken from the pre-M4.15 M4.14 checksums before edits; final
values are identical.

| Artifact | SHA-256 |
|---|---|
| M4.9 plan.json | `a69ab73faf5eaa87a54bb91f602ca256645903f8f606461395eacf901bcba651` |
| M4.9 manifest.json | `a38fe88e8f0aaf5ae7d10abe9c58763d51156a78de420c55bd64e5276566dc42` |
| `results/m3_plan.json` | `e6fd61b42f9cfdb9f6eda21578755b1dc26882498902fe3edef92e11a9b08ae8` |
| historical `runs.jsonl` | `e8b4a27d40ae31705a14a8ce82d5af54602e1c0a8cdf67bd5d65da6e47530bab` |
| historical `progress.json` | `ad973b8e4e0f2485a02ac5666806f61c52fd43b5fd3b49600f6612004c3ce584` |
| historical `resume_meta.json` | `50038e5ad978b4b37de4637fa38ede1dedb3d48fa4e7f9553c7aa56e80b8d926` |

---

## 5. New audit artifacts

| Artifact | SHA-256 |
|---|---|
| `findings.json` | `2ea57a6091ad41e93fa274427672490787a09e26e0615a04779a44b0569493bc` |
| `checksums_before.txt` | `c410392df32cecc823a67371bc95c9819edeef3db92be86aefe62515b4682efb` |
| `checksums_after.txt` | `8c892ad4b16ab427f988edc8235d4e83920c3012fe00b8924ac2ffeaf86e372c` |
| `regression_m415.py` | `e841b4d63b2ba3612cd221bc20945d8297235391cef983119176d28e9a9268d3` |
| `regression_m414_locked.py` | `a4b8c68619ab8f8c989c5ac17aea5e1d0efad7e2d2f76a811d2fed5593b92c25` |
| `all_tests.stdout` | `b0b0c71b41ce7e44f988fdfe2d2939c27a4d7cc246ac43714ce2b4398d6eacf1` |
| `m414_locked_tests.stdout` | `ee4572cc89efdff92dca3bea67cdf5bb37762035a8739b3c22d676203c7974a1` |
| `regression_tests.stdout` | `f30367233b579890f3ade9c2c3f492d31df8b08b312c9ea9a636c89334314a4a` |
| `SHA256SUMS` | see final answer |

---

## 6. Known limitations / residual risks

- The run lock is advisory (`flock`). It protects cooperating Day29 processes,
  not an unrelated process that deliberately ignores the lock file.
- `.m4.lock` remains on disk after normal completion by design; an inactive
  lock file is harmless and avoids deleting another owner's lock.
- `--plan`/`--refresh` still do not emit a sibling manifest; a generated plan
  requires a separate manifest before it can be run. This is fail-closed
  workflow friction.
- The original M4.14 concurrency test retains its obsolete barrier assumption;
  the corrected compatibility copy is the authoritative lock-behavior test.

---

## 7. Confirmation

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

The experimental matrix remains forbidden until an independent M4.16 audit and
explicit user approval.
