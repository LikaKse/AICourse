# M4.19 P3 risk acceptance

**Status: NOT YET ACCEPTED.** These risks are documented for explicit user
decision. M4.19 does not accept them on the user's behalf, and accepting them
does not authorize the matrix by itself.

Source: M4.18 `findings.md` / `limitations.md` (O1–O8). No P1/P2 remains.

| ID | Risk | Impact | Exploitation constraints | Mitigation | Residual risk | User decision |
|---|---|---|---|---|---|---|
| O1 | Advisory lock can be bypassed by unlinking `.m4.lock` | A second same-user process can become owner | Requires write access to the run dir and deliberate unlink; locks are advisory | Run dir `0700`, same-user trust boundary; do not run unrelated writers | Same-user interference remains possible | ☐ accept ☐ reject |
| O2 | Renaming an already-open directory moves subsequent writes with the inode | Data can land in a renamed directory outside the original path | Requires same-user rename permission and a race against the process | `0700`, trusted user; no symlink destination possible | Directory rename cannot be prevented portably | ☐ accept ☐ reject |
| O3 | Stale `.tmp` files are not garbage-collected | Disk clutter after a hard kill; no target corruption | Requires SIGKILL/power loss in the narrow temp window | Unique names, old target preserved; optional manual cleanup | Orphan temp may remain | ☐ accept ☐ reject |
| O4 | Symlinked `run_dir` is resolved by `config.ensure_writable` | An in-project symlink target is used as the run dir; outside-project target is refused | Same-user control of the run path; no outside-project write | Use the fixed prepared path; no symlinks; `0700` | In-project redirection possible if the user passes a symlink | ☐ accept ☐ reject |
| O5 | Historical guard is not applied to `run_dir` | A new empty historical-looking directory can be used as a fresh target | Existing historical dirs are non-adoptable; requires same-user creating an empty dir | Use the fixed non-historical prepared path `results/m419_ready_...` | Naming/consistency only; existing history safe | ☐ accept ☐ reject |
| O6 | Directory `fsync` errors are swallowed | A power loss immediately after replace could lose the directory rename | Power-loss/crash timing | File content is fsynced; local APFS; completed run can be re-derived/restarted | Best-effort directory durability | ☐ accept ☐ reject |
| O7 | `exclusive_write_json` can leave a second link if temp unlink fails | Plan file may have `st_nlink=2`; later write would be refused | Requires an OS error at unlink after a successful link | Plan is created once and read-only afterwards; fail-closed | Cosmetic/cleanup only | ☐ accept ☐ reject |
| O8 | `_write_all` does not handle a theoretical zero-byte `os.write` return | Theoretical infinite loop under an abnormal OS/mock | Regular-file `os.write` returns >0 or raises in practice | No observed occurrence; test/mock fault injection only | Theoretical DoS | ☐ accept ☐ reject |

## Risk-by-risk notes

### O1 — advisory lock

`RunLock` uses `flock` on `.m4.lock`. A cooperating process is refused. A
same-user process that deliberately unlinks and recreates the lock file can
become a second owner. This is inherent to advisory locking and was already
documented in M4.15/M4.17; it is not a new finding.

### O2 — rename after open

Descriptor-based writes follow the opened directory inode. A rename of that
directory moves subsequent writes with it. A symlink substitution cannot
redirect to an attacker-chosen directory (F2 verified). Same-user rename
permission is required.

### O3 — stale temp

The target is always the old or the new complete file. A hard kill can leave
`.name.<token>.tmp`. No automatic GC; the audit found one can persist.

### O4 — symlinked run dir

`config.ensure_writable()` resolves symlinks before `safeio` checks. A symlink
to an in-project empty directory can be adopted; a symlink outside the project
raises `PermissionError`. M4.19 uses a real, non-symlink prepared path.

### O5 — historical guard scope

`is_historical_result_path()` protects plan paths, not `run_dir`. Existing
historical directories contain `runs.jsonl`/`summary.json`/`run_meta.json` and
are refused by `_fresh_dir_adoptable`. A new empty directory with a historical
prefix can be used. The prepared path deliberately does not use a historical
prefix.

### O6 — directory fsync

`_fsync_dir()` ignores `OSError`. File data is fsynced. Directory-entry
durability after a power loss is best-effort.

### O7 — second hard link

If `os.link(tmp, final)` succeeds and the subsequent unlink of `tmp` fails, the
plan has two links. The plan is read-only afterwards; a later writable
operation on it would be refused by the hard-link guard.

### O8 — zero-byte write

`_write_all` loops while `offset < len(data)` and does not special-case a
zero-byte `os.write`. Regular files return >0 or raise; no observed issue.

## Explicit acceptance form

I have read O1–O8, understand that they require same-user access or a crash
window, and accept them for the Day29 matrix run:

```
Name: ______________________________
Date (UTC): ________________________
Plan SHA-256: a69ab73faf5eaa87a54bb91f602ca256645903f8f606461395eacf901bcba651
Prepared run directory: results/m419_ready_20261210T190107Z
Decision: [ ] ACCEPT all P3   [ ] REJECT / defer
Comments: ____________________________________________________________
```

**Not accepted until this form is completed by the user.** M4.19 is not an
authorization.
