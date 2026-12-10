# Day29 — M4.17 Security Corrections and Final Stabilization

**Status: `PASS`**

Offline/mocked implementation only. No real model, matrix, resume of a real
run, smoke, `llama-cli`, `llama-tokenize`, inference, GGUF load, E5, evaluator
or aggregate was executed. No Guard limit was changed. M4.9 plan/manifest,
historical results and previous audit artifacts were not modified. No
`git add`, `commit` or `push` was performed.

Audit directory:
`gemini-task29/audit/m4.17_security_corrections_20261210T183754Z/`

Baseline branch: `main`; repository state: `gemini-task29/` untracked (as in
all previous stages). Environment: macOS/APFS, Python 3.12.6.

---

## 1. Result

All six M4.16 findings are resolved:

| ID | Severity | Status | Short description |
|---|---|---|---|
| F1 | P2 | **RESOLVED** | Hard links can no longer modify an external inode; writes use `O_EXCL` temp + `os.replace`, appends are atomic and locked, hard-linked writable targets are rejected. |
| F2 | P2 | **RESOLVED** | Descriptor-based (`dir_fd`/`openat`) path traversal, temp files, append and replace; no security decision depends on re-resolving a string path. |
| F3 | P3 | **RESOLVED** | Lock is acquired before plan/run-meta/preflight writes; uninitialised crash leftovers are adopted under the lock. |
| F4 | P3 | **RESOLVED** | `summary_resume`/`stopped_resume` names keep the UTC stamp and add PID + random token. |
| F5 | P3 | **RESOLVED** | `write_plan()` uses exclusive hard-link creation; concurrent writers cannot silently overwrite. |
| F6 | P3 | **RESOLVED (test-only)** | Corrected concurrency test with one shared mock context; 20/20 stable. Runtime semantics unchanged. |

No P1/P2 remains open. No BLOCKED item.

---

## 2. What changed

| File | Change |
|---|---|
| `safeio.py` | Rewritten around descriptor-relative traversal. `assert_safe_path(..., reject_hardlink=)`, `ensure_dir`, `read_bytes`, `write_text`, `append_text`, `atomic_write_json`, new `exclusive_write_json`, `open_lock` all use `os.open(..., dir_fd=...)` with `O_NOFOLLOW`. Writes never modify an existing inode. Atomic append + parent-directory `flock`. |
| `matrix.py` | `write_plan()` uses `exclusive_write_json()`. `assert_run_files_safe()` / `assert_cell_artifacts_safe()` reject hard links. Fresh runs acquire the lock before init writes and adopt uninitialised leftovers. Unique resume-evidence names. |
| `smoke.py` | `RunArtifacts.__init__` validates all seven artifact names (`reject_hardlink=True`) before `run_one()` can spawn. |
| `README.md` | M4.15 section marked superseded; new M4.17 section documents the descriptor model, atomic append, lock ordering and exclusive plan creation. |
| `tests/test_m417_security.py` | New F1–F5 regression suite (24 tests). |
| `tests/test_m417_concurrency.py` | New deterministic F6 concurrency suite (2 tests). |
| `audit/.../regression_m415_fixed.py` | Corrected copy of the M4.15 suite (frozen original unchanged). |
| `audit/.../regression_m416_secure.py` | Runs all M4.16 acceptance tests plus inverted secure versions of the characterisation tests (frozen original unchanged). |

No historical or previous-audit file was edited. `checksums_before.txt` /
`checksums_after.txt` prove it; only the four intended code/doc files changed
and the two new test files were added.

---

## 3. Security design after F1/F2

1. **Root**: open the resolved root with `O_RDONLY | O_DIRECTORY`.
2. **Traversal**: each component is opened relative to the previous descriptor
   with `O_NOFOLLOW | O_DIRECTORY | O_CLOEXEC`. Missing components are created
   with `mkdir(..., dir_fd=parent_fd)` and immediately re-opened with
   `O_NOFOLLOW`.
3. **File open**: final component opened/`stat`ed relative to the parent fd with
   `O_NOFOLLOW`; non-regular targets rejected.
4. **Write**: unique `O_CREAT | O_EXCL | O_NOFOLLOW` temp in the verified parent;
   `fsync`; `os.replace(..., src_dir_fd=parent_fd, dst_dir_fd=parent_fd)`.
   Existing mode preserved; hard-linked targets rejected.
5. **Append**: exclusive `flock` on the verified parent directory; read existing
   bytes; write old+new to temp; atomic replace. Concurrent appends do not lose
   rows.
6. **Plan creation**: temp + `os.link()` to the final name (fails `EEXIST`),
   never `exists()`-then-replace.

Probes for all four deterministic swap points, concurrent directory churn,
hard links before/during write, failure injection and 12-writer append are in
`security_probes.md` and `tests/test_m417_security.py`.

---

## 4. Tests

Full detail in `tests.txt`; all logs are beside it.

| Suite | Tests | Exit | Result |
|---|---:|---:|---|
| `unittest discover -s tests -t .` | 259 | 0 | OK |
| `tests.test_m411_safety` | 32 | 0 | OK |
| M4.12 regression | 32 | 0 | OK |
| M4.13 regression | 14 | 0 | OK |
| M4.14 locked regression | 18 | 0 | OK |
| M4.15 regression (corrected copy) | 13 | 0 | OK |
| M4.15 regression (frozen original) | 13 | 1 | 12 pass, 1 known test-only flake (F6 evidence) |
| M4.16 probe (frozen original) | 67 | 1 | 58 pass, 9 expected inversions of old-vulnerability tests |
| M4.16 regression (corrected copy) | 67 | 0 | OK |
| M4.17 security + concurrency | 27 | 0 | OK |
| `tests.test_security` (secrets/env/cloud) | 5 | 0 | OK |

F6 stability: 20/20 runs of the corrected M4.15 fresh-run test and 20/20 runs
of the new concurrency suite (`f6_stability_20x.txt`). The frozen M4.15 suite
failed once in two full-suite runs with the documented `[2, KeyError('q01')]`
symptom, confirming that the failure belongs to the frozen test's per-thread
mock nesting, not to the runtime.

Frozen-artifact policy: neither original was edited or deleted. The corrected
copies leave every other test unchanged; the differences are documented in
`tests.txt` and `findings_resolution.md`.

---

## 5. Preservation

`checksums_before.txt` vs `checksums_after.txt` (`preservation_diff.txt`):

| Section | Before | After | Changed | Added |
|---|---:|---:|---:|---:|
| Protected artifacts | 6 | 6 | **0** | 0 |
| Previous audit artifacts | 156 | 156 | **0** | 0 |
| Code/docs/tests | 31 | 33 | 4 intended (matrix, safeio, smoke, README) | 2 new tests |

Protected unchanged:

- M4.9 `plan.json` / `manifest.json`
- historical `results/m3_plan.json`
- historical `runs.jsonl`, `progress.json`, `resume_meta.json`

No secret patterns, env files or cloud clients (`tests.test_security`, 5/5).
No `tmp*` directories or `.tmp` files remain. `git diff --check` exit 0.

---

## 6. Limitations

See `limitations.md`: advisory locks, directory-`flock` portability, fail-closed
hard-link refusal, rename-after-open semantics, `link(2)` requirement for plan
creation, crash-leftover temp files, append memory use, frozen audit artifacts,
and the fact that M4.17 does **not** authorise the experimental matrix.

---

## 7. Status

`PASS` — F1–F6 resolved, new security tests pass, full regression passes,
historical artifacts unchanged, no real model was run.

The next step is an independent **M4.18** audit and explicit user approval
before any experimental matrix execution.
