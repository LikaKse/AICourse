# M4.17 findings resolution

| ID | M4.16 severity | Status | What changed | Files | Confirming tests |
|---|---|---|---|---|---|
| F1 | P2 | **RESOLVED** | Writes never modify an existing inode: unique `O_EXCL` temp + `os.replace`; `st_nlink > 1` writable targets rejected before and during the replace; append reads old bytes and atomically replaces old+new under a parent-directory `flock`; smoke pre-validates all artifact names before spawn. | `safeio.py`, `matrix.py`, `smoke.py` | `tests/test_m417_security.py::HardLinkF1` (9 tests), `SmokeHardLink`, frozen M4.16 inversions |
| F2 | P2 | **RESOLVED** | Descriptor-based traversal: each component opened `O_NOFOLLOW \| O_DIRECTORY` relative to the previous fd; temp files, append, write and replace operate on the verified parent fd; no security decision depends on re-resolving a path. Existing symlink/`..`/non-regular checks preserved. | `safeio.py` | `tests/test_m417_security.py::DescriptorF2` (6 tests), `regression_m416_secure.py` |
| F3 | P3 | **RESOLVED** | The lock is acquired before `plan.json`/`run_meta.json`/`preflight.json` writes; a directory without `run_meta.json` (crash before any cell can run) is adopted under the lock instead of permanently refusing the timestamp; initialised directories are still refused. | `matrix.py`, `README.md` | `tests/test_m417_security.py::FreshLockF3` (5 tests) |
| F4 | P3 | **RESOLVED** | Resume evidence names keep the UTC stamp and add PID + 128-bit random token; two same-second resumes never overwrite each other. | `matrix.py` | `ResumeEvidenceF4` (2 tests) |
| F5 | P3 | **RESOLVED** | `write_plan()` writes a temp file and `link()`s it to the final name; exactly one concurrent writer wins, existing targets fail with `PermissionError`, no temp files remain. | `safeio.py`, `matrix.py` | `PlanRaceF5` (2 tests) |
| F6 | P3 | **RESOLVED (test-only)** | Maintained concurrency tests use one shared mock context outside worker threads; the frozen M4.15 test is preserved unchanged as historical evidence, and a corrected copy is authoritative. Runtime semantics were not changed for the test. | `tests/test_m417_concurrency.py`, `audit/.../regression_m415_fixed.py` | 20/20 fresh-run runs, 20/20 full concurrency runs, 13/13 corrected M4.15 |

## Details

### F1 — hard links

Old path: `assert_safe_path()` only checked symlinks/non-regular files;
`write_text()`/`append_text()` opened the target and wrote to its inode, so a
hard link redirected the write to the external file.

New path:

1. The parent directory is opened descriptor-relative.
2. The target is `lstat`ed through that fd; `st_nlink > 1` is refused.
3. Data is written to `.name.<random>.tmp` (`O_CREAT | O_EXCL | O_NOFOLLOW`).
4. `os.replace()` swaps the directory entry; the old inode (including an
   external hard-linked inode) is never written.
5. Append takes an exclusive `flock` on the parent directory, reads the old
   bytes, then performs the same atomic replace with old+new.

`matrix.assert_run_files_safe()` / `assert_cell_artifacts_safe()` pass
`reject_hardlink=True`, so a resume refuses before any spawn.
`smoke.RunArtifacts.__init__` checks all seven artifact names before
`run_one()` can spawn.

### F2 — directory-swap TOCTOU

All operations use `os.open(name, flags, dir_fd=parent_fd)` and
`os.replace(src, dst, src_dir_fd=parent_fd, dst_dir_fd=parent_fd)`. A directory
substituted with a symlink either fails at `O_NOFOLLOW` or is irrelevant
because the already-open fd still refers to the verified inode. The four
deterministic swap points (after validation, before temp creation, before
replace, and under concurrent churn) were reproduced and no longer write into
the attacker's directory.

### F3 — fresh-run ordering

Fresh initialisation is now:

1. early adoptability check;
2. exclusive `mkdir` or adoption of an uninitialised leftover;
3. lock acquisition;
4. post-lock adoptability re-check;
5. `assert_run_files_safe`;
6. `plan.json`, `run_meta.json`, `preflight.json`.

`_fresh_dir_adoptable()` accepts only `.m4.lock`, `plan.json`,
`preflight.json`; the presence of `run_meta.json` or `runs.jsonl` makes the
directory non-adoptable. Because `run_meta.json` is written before any cell can
run, adoption can never discard executed work.

### F4 — resume evidence

`_resume_evidence_path()` = `f"{stem}_{utc_stamp()}_{pid}_{token}.json"`.

### F5 — plan creation

`safeio.exclusive_write_json()` writes a temp file, then `os.link()` to the
final name (fails with `EEXIST`), then unlinks the temp. `matrix.write_plan()`
maps `FileExistsError` to `PermissionError`.

### F6 — flaky test

The frozen test's worker threads each entered their own nested
`mock.patch` contexts. Whichever thread exited first could restore
`smoke.run_one` while the winner was still running. The corrected tests keep
all patches in the test thread. Evidence:
`f6_stability_20x.txt` (20/20 + 20/20) and `m415_frozen_tests.*` (the frozen
copy still fails intermittently by design).
