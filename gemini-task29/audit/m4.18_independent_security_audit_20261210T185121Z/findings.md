# M4.18 findings

## Summary

- New P0/P1/P2: **none**.
- F1–F6: **independently confirmed fixed**.
- New P3 observations: **8** (residual/durability, all with a local same-user
  or crash precondition; none bypass the project/run-root confinement).
- Historical artifacts: unchanged.
- The frozen M4.15/M4.16 test artifacts still fail by design; corrected copies
  and independent probes pass.

## F1–F6 verification

| ID | Claim | Independent result | Evidence |
|---|---|---|---|
| F1 | Hard links cannot modify an external inode | **CONFIRMED** | `probe_m418.HardLinksF1` (13 tests); external bytes and inode unchanged in every scenario |
| F2 | Descriptor-based traversal defeats directory-swap TOCTOU | **CONFIRMED** | `probe_m418.DescriptorF2` (10 tests); all four swap points, concurrent churn, macOS `dir_fd`/`O_NOFOLLOW`/`flock` |
| F3 | Lock ordering and crash adoption | **CONFIRMED** | `probe_m418.FreshLockF3` (9 tests); lock held before init writes; lock-only/plan-only leftovers adopted; run_meta/runs or unrelated files refused |
| F4 | Same-second resume evidence is unique | **CONFIRMED** | `probe_m418.EvidenceF4` (2 tests); two files, first preserved |
| F5 | Exactly one plan writer | **CONFIRMED** | `probe_m418.PlanRaceF5` (4 tests); 12 writers → 1 winner, 11 refusals, no temp |
| F6 | Runtime single-owner; test-only flake fixed | **CONFIRMED** | cross-process lock/crash + 20/20 independent concurrency runs; frozen M4.15 test 11/20 pass (known test-only flake) |

## New P3 observations

### O1 — Advisory lock can be defeated by unlinking `.m4.lock`

- **Severity:** P3 (known advisory limitation).
- **File/line:** `matrix.py:1207` (`RunLock`), `safeio.py:480-511` (`open_lock`).
- **Reproduction:** hold a `RunLock`, unlink `<run>/.m4.lock`, create a second
  `RunLock`; the second acquires successfully.
- **Actual:** two cooperating-ignorant processes can become owners.
- **Expected:** advisory locks protect cooperating processes only; a same-user
  process can always remove/replace the lock file.
- **Impact:** same-user interference; not an external security boundary.
- **Recommendation:** keep the run directory `0700` and treat same-user
  processes as trusted; do not use the lock as an authorization boundary.

### O2 — Renaming an already-open directory moves subsequent writes

- **Severity:** P3.
- **File/line:** `safeio.py:81-106` (`_walk_dirs`), `safeio.py:295-345`,
  `safeio.py:364-410`.
- **Reproduction:** swap the verified `C01_q01` directory for a symlink after
  `_walk_dirs` returns; the write lands in the renamed original directory, the
  attacker's symlink target stays empty.
- **Actual:** data follows the opened inode when the directory is renamed.
- **Expected:** no write to the attacker-chosen symlink directory (satisfied);
  Unix cannot prevent rename of an already-open directory.
- **Impact:** a same-user attacker with rename permission can move the data
  directory; no arbitrary destination via symlink.
- **Recommendation:** accepted residual; keep run directory permissions tight.

### O3 — Stale `.tmp` files are not garbage-collected after a hard kill

- **Severity:** P3.
- **File/line:** `safeio.py:267-269` (`_unique_temp_name`), `safeio.py:314-345`.
- **Reproduction:** create `.answer.txt.deadbeef.tmp`, perform a write; the
  stale temp remains.
- **Actual:** crash-between-temp-write-and-replace can leave a temp file.
- **Expected:** target is always old or new complete content; temp is orphaned.
- **Impact:** disk clutter only; no data loss.
- **Recommendation:** optional startup cleanup of `.name.*.tmp` older than a
  bound under the directory lock.

### O4 — `run_dir` symlinks are resolved before confinement checks

- **Severity:** P3.
- **File/line:** `matrix.py:1207` (`config.ensure_writable`), `config.py:165-179`.
- **Reproduction:** pass a symlinked run directory pointing to an empty
  directory inside the project; `run_matrix` adopts and writes to the resolved
  target. A symlink to a directory outside the project raises `PermissionError`.
- **Actual:** the symlink is silently dereferenced for in-project targets.
- **Expected:** either refuse symlinked run directories or explicitly document
  the resolve semantics. No existing historical directory is adoptable
  (`run_meta.json`/`runs.jsonl`/other files present), so history is safe.
- **Impact:** same-user redirection between in-project directories; no
  outside-project write.
- **Recommendation:** add an explicit `lstat`-based symlink refusal for run
  directories if strict path identity is required.

### O5 — Historical-path guard is not applied to `run_dir`

- **Severity:** P3.
- **File/line:** `matrix.py:1198-1214` (`run_matrix`), `matrix.py:80-85`
  (`is_historical_result_path` used only for plan paths).
- **Reproduction:** a fresh, empty directory named with a historical prefix
  (a `TemporaryDirectory(dir=results, prefix="m3_matrix_m418_probe_")`) was
  adopted and written by `run_matrix` (code 0; plan/run_meta/runs/summary
  created), then removed. Existing historical directories are refused because
  they contain `runs.jsonl`/`summary.json`/`run_meta.json`.
- **Actual:** no existing historical artifact can be overwritten; a new
  historical-looking empty directory is accepted.
- **Expected:** optionally apply `is_historical_result_path` to `run_dir`.
- **Impact:** naming/consistency, not data loss.
- **Recommendation:** extend the guard in a future hardening pass.

### O6 — Directory `fsync` errors are swallowed

- **Severity:** P3 (durability).
- **File/line:** `safeio.py:135-139` (`_fsync_dir`).
- **Reproduction:** static review; errors are ignored.
- **Actual:** best-effort directory durability on power loss.
- **Expected:** file content is fsynced; directory entry durability depends on
  the platform/filesystem.
- **Impact:** a power loss immediately after replace could theoretically lose
  the rename.
- **Recommendation:** log/raise on unexpected `fsync` failures if strict
  durability is required.

### O7 — `exclusive_write_json` can leave a second link if temp unlink fails

- **Severity:** P3.
- **File/line:** `safeio.py:459-471`.
- **Reproduction:** static; after a successful `os.link`, the temp unlink is
  best-effort.
- **Actual:** if unlink fails, the final plan has `st_nlink == 2` plus a
  `.tmp` name. The plan is read-only afterwards; a later writable operation on
  it would be refused by the hard-link guard.
- **Expected:** no external modification; atomic creation still holds.
- **Impact:** cosmetic/cleanup; no data loss.
- **Recommendation:** treat unlink failure as a warning or clean on next start.

### O8 — `_write_all` does not handle a zero-byte `os.write` return

- **Severity:** P3 (theoretical).
- **File/line:** `safeio.py:261-264`.
- **Reproduction:** a mocked `os.write` returning 0 would loop forever.
- **Actual:** regular-file `os.write` returns >0 or raises; no observed issue.
- **Expected:** defensive `if written == 0: raise OSError`.
- **Impact:** theoretical DoS only under an abnormal OS/mock.
- **Recommendation:** add a defensive zero-return check.

## Non-findings (expected frozen-artifact behaviour)

- Frozen M4.15 `test_two_fresh_runs_same_dir_one_owner`: 11/20 pass, 9/20 fail
  with `[2, 'KeyError']`; cause is per-thread nested `mock.patch` in the frozen
  test, not runtime. Corrected copy and two independent suites are 20/20.
- Frozen M4.16 probe: 9 failures = 5 characterisation tests that encode the old
  vulnerable behaviour + 2 old implementation tests; the corrected M4.16 copy
  passes 67/67.
- Frozen M4.14 original: 1 obsolete concurrency test fails; the locked version
  passes 18/18.
