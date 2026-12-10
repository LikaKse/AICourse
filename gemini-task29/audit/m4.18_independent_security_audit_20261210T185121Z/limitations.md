# M4.18 remaining limitations

These are accepted residual limitations, not open P1/P2 findings.

1. **Advisory locking.** `.m4.lock` and the append directory `flock` protect
   cooperating Day29 processes only. A same-user process can unlink
   `.m4.lock` and become a second owner (O1). The lock is not an authorization
   boundary.
2. **Directory `flock` portability.** Atomic append requires directory
   `flock()`, verified on macOS/APFS and Linux. Filesystems without directory
   locks fail closed rather than silently losing data.
3. **Rename after open.** If an attacker with rename permission moves a
   verified directory, subsequent descriptor-based writes follow the inode into
   the moved directory (O2). A symlink substitution cannot choose the
   destination; this is a same-user residual.
4. **`mkdir` before the run lock.** The lock file must live inside the run
   directory, so the exclusive `mkdir` precedes `RunLock`. No critical file is
   written before the lock, and an uninitialised leftover is adopted, so there
   is no permanent timestamp wedge.
5. **`run_dir` symlink resolution.** `config.ensure_writable()` resolves a
   symlinked run directory before confinement checks. In-project targets are
   accepted; outside-project targets raise `PermissionError`. Existing
   historical directories are non-adoptable (they contain `runs.jsonl`,
   `summary.json` or `run_meta.json`) (O4).
6. **Historical guard scope.** `is_historical_result_path()` is applied to plan
   paths, not to `run_dir`. A new, empty historical-looking directory can be
   used as a fresh target; existing historical artifacts cannot (O5).
7. **Directory `fsync` is best-effort.** `_fsync_dir()` swallows errors (O6);
   file content is fsynced, directory-entry durability depends on the
   filesystem/power-loss behaviour.
8. **Hard-link rejection is fail-closed.** A writable hard-linked target is
   refused, not repaired. A legitimate hard link must be replaced with a normal
   file before a run.
9. **Temp leftovers.** A hard kill between temp creation and replace can leave
   an orphan `.name.<token>.tmp`; the target remains old or new complete
   content (O3/O7). No automatic GC.
10. **Plan creation uses `link(2)`.** `write_plan()` requires hard-link support
    (APFS/ext4 support it). A filesystem without hard links fails closed.
11. **Append/read memory.** Append reads the current journal into memory before
    the atomic replace; the historical journal is ~1 MB. `read_bytes` is
    unbounded for plan/manifest reads (trusted local inputs).
12. **Frozen audit artifacts.** The M4.14/M4.15/M4.16 originals remain
    unchanged and contain obsolete/flaky test assumptions or vulnerability
    characterisation tests. Corrected copies and independent probes are
    authoritative.
13. **No matrix authorisation.** M4.18 is an audit only. It does not authorize
    the experimental matrix. See `report.md` for the remaining conditions.
