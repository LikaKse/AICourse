# M4.17 remaining limitations

These are accepted residual limitations, not open M4.16 findings.

1. **Advisory locking.** `.m4.lock` and the append `flock` only coordinate
   cooperating Day29 processes. A process that deliberately ignores the lock
   file is not prevented from touching the run directory.
2. **Directory `flock` portability.** The atomic append path uses
   `flock()` on the verified parent directory. It works on the target macOS
   APFS volume (verified) and on Linux; some network filesystems do not
   support directory locks. Append would then fail closed (exception) rather
   than silently lose data. The matrix always runs on the local APFS volume.
3. **Hard links are refused, not repaired.** A writable target with
   `st_nlink > 1` raises `UnsafePathError`. This is intentional fail-closed
   behaviour: a legitimate hard-linked artifact must be replaced with a normal
   file before a run. `atomic_write_json()`/`write_text()` now replace the
   directory entry, so the external inode is never modified.
4. **Renamed verified directory.** Descriptor-based traversal prevents symlink
   redirection. If an attacker with write access renames an already-opened
   directory, the descriptor follows the original inode and data lands in the
   moved directory. The attacker cannot choose the destination path via a
   symlink, but Unix cannot freeze a directory against rename. This requires
   the same local write access as the fixed attacks.
5. **`mkdir` precedes the run lock.** The lock file must live inside the run
   directory, so the exclusive `mkdir` happens first. No critical artifact
   (`plan.json`, `run_meta.json`, `preflight.json`) is written before the lock;
   a crash in the `mkdir`→lock window leaves only `.m4.lock`, which the next
   fresh run adopts. The permanent timestamp wedge is gone even though the
   `mkdir` itself is not lock-protected.
6. **Exclusive plan creation uses `link(2)`.** `write_plan()` requires
   hard-link support in the output filesystem (APFS/ext4 support it). A
   filesystem without hard links returns an `OSError`; the plan is not written.
7. **Crash leftovers.** A hard kill during a write can leave a unique
   `.name.<token>.tmp` file. The target itself is always the old or the new
   complete file. Stale temps are not garbage-collected automatically.
   Uninitialised run directories (no `run_meta.json`) are adopted safely.
8. **Append memory use.** Append reads the current journal into memory before
   the atomic replace. The historical journal is ~1 MB, so this is acceptable;
   a multi-gigabyte journal would need a different append strategy.
9. **Frozen audit artifacts.** `audit/m4.15_.../regression_m415.py` and
   `audit/m4.16_.../probe_m416.py` are intentionally unchanged. The former
   still contains the flaky per-thread mock test; the latter still contains
   characterisation tests that assert the old vulnerable behaviour. Corrected
   copies (`regression_m415_fixed.py`, `regression_m416_secure.py`) are the
   authoritative regression suites.
10. **No matrix authorisation.** M4.17 is offline-only. It does not authorize
   the experimental matrix; an independent M4.18 audit and explicit user
   approval are still required.
