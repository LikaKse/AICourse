# M4.18 security probes

All probes are in `probe_m418.py` (44 tests), run offline in temporary
directories inside the project. No source/test/README file is modified by the
probes. Every experiment spawn site is mocked; the only subprocess is a short
Python helper used to test cross-process `flock` and crash release.

## F1 — hard links

| # | Attack | Observed result |
|---|---|---|
| 1 | Hard link `answer.txt` → external, `write_text` | refused; external bytes/inode/nlink unchanged |
| 2 | Hard link `runs.jsonl` → external, `append_text` | refused; external bytes/inode unchanged |
| 3 | Hard link `progress.json`, `atomic_write_json` | refused; external unchanged |
| 4 | Hard link artifact, `RunArtifacts.write_text` | refused; external unchanged |
| 5 | Hard-linked journal + `run_matrix(resume=True)` | code 2, 0 spawns, external unchanged |
| 6 | Hard-linked answer + resume | code 2, 0 spawns, external unchanged |
| 7 | Hard link created between stat and replace | external inode untouched; entry replaced |
| 8 | Hard link created during append | refused; external unchanged |
| 9 | Mid-write `OSError` | old target preserved; no temp |
| 10 | `os.replace` failure | old target preserved; no temp |
| 11 | Mode 0640 | preserved across write and append |
| 12 | 10×8 concurrent appends | 80/80 rows, no loss |
| 13 | Reader during 150 atomic replacements | no partial JSON |

## F2 — TOCTOU / symlinks

| # | Attack | Observed result |
|---|---|---|
| 1 | Parent component symlink | refused; external dir empty |
| 2 | Swap after `_walk_dirs` | data in moved original dir; external empty |
| 3 | Swap before temp creation | external empty; data in moved dir |
| 4 | Swap before `os.replace` | external empty; data in moved dir |
| 5 | Concurrent rename/symlink churn, 120 writes | external empty; unsafe states fail closed |
| 6 | Final component symlink (write/read) | refused |
| 7 | Directory/FIFO target | refused |
| 8 | `..` / outside root | refused |
| 9 | Static source check | `dir_fd`, `src_dir_fd`, `dst_dir_fd`, `O_NOFOLLOW`, `O_DIRECTORY`, `follow_symlinks=False` present |
| 10 | Directory `flock` on macOS | supported; second non-blocking lock raises |
| 11 | Append while another fd holds directory lock | blocks, then completes after unlock |
| 12 | Mixed append/atomic write, 50+50 | finishes, no deadlock |

## F3 — fresh lock ordering / crash

| # | Scenario | Observed result |
|---|---|---|
| 1 | Instrumented init writes | lock held before plan/run_meta/preflight |
| 2 | `.m4.lock` only leftover | adopted, run completes |
| 3 | plan+preflight leftover | adopted, plan rebound |
| 4 | run_meta present | fresh refused; resume succeeds |
| 5 | runs.jsonl only / unrelated file | fresh refused; file intact |
| 6 | Symlink/hardlink lock file | refused; external sentinel intact |
| 7 | Two fresh runs | {0,2}, one spawn, one row |
| 8 | Resume + fresh | fresh 2, journal unchanged mid-run |
| 9 | Cross-process lock + SIGKILL | second refused; after kill lock reacquired |
| 10 | run dir symlink outside project | PermissionError; nothing written |

## F4 — resume evidence

| # | Scenario | Observed result |
|---|---|---|
| 1 | Two resumes at one frozen second | two `summary_resume_<stamp>_<pid>_<token>.json`; first sentinel preserved |
| 2 | Same for `stopped_resume` | two distinct files |

## F5 — plan race

| # | Scenario | Observed result |
|---|---|---|
| 1 | Existing target | `PermissionError`; bytes unchanged |
| 2 | 12 concurrent writers | exactly 1 winner, 11 refusals, valid JSON, no temp |
| 3 | `os.link` failure | target absent, temp cleaned |
| 4 | Symlink target | `PermissionError`; external unchanged |

## F6 — runtime ownership

| # | Scenario | Observed result |
|---|---|---|
| 1 | Two fresh runs, barrier | {0,2}, one spawn, one row |
| 2 | Two resumes | [0,2], one spawn, one row |
| 3 | Cross-process lock | refused while held; released on SIGKILL |
| 4 | 20 independent runs | 20/20 stable |

## Residual observations (characterisation, not fixed by design)

| Probe | Observation |
|---|---|
| `ResidualObservations.test_advisory_lock_can_be_defeated_by_unlinking_the_lock_file` | unlink + recreate `.m4.lock` yields a second owner (advisory lock) |
| `test_rename_of_open_parent_moves_data_but_does_not_escape_to_symlink` | rename of an open directory moves data with the inode; external symlink dir stays empty |
| `test_stale_temp_is_not_auto_cleaned` | an orphan `.tmp` is not removed automatically |

These are the same residual limitations documented by M4.17; they are not new
P1/P2 and require same-user access or a crash.
