# M4.18 concurrency audit (F3 / F6)

## F3 — fresh-run lock ordering and crash recovery

Implementation reviewed: `matrix._fresh_dir_adoptable()` (`matrix.py:1167-1187`)
and the fresh branch of `_run_matrix_locked()` (`matrix.py:1428-1475`).

Independent probes (`probe_m418.FreshLockF3`):

| Scenario | Result |
|---|---|
| Instrumented `RunLock.acquire` + `_atomic_write_json` | every init write observes `held=True`; at least plan/run_meta/preflight |
| Crash after `mkdir`, `.m4.lock` only | next fresh run adopts and completes |
| Crash after `plan.json` + `preflight.json`, no `run_meta.json` | adopted; `plan.json` rebound to the new plan digest |
| `run_meta.json` present (initialised) | fresh refused (2); resume completes and writes summary |
| `runs.jsonl` only | fresh refused (2) |
| Unrelated `sentinel.txt` | fresh refused (2), sentinel intact |
| Symlinked/hard-linked lock file | resume refused (2), no spawn, external lock sentinel unchanged |
| Two fresh runs, barrier start | exactly one 0 and one 2; one spawn; one journal row |
| Resume in progress + fresh attempt | fresh 2; journal unchanged while resume mid-cell |
| Cross-process lock + SIGKILL | second owner refused; after kill the lock is reacquirable |
| Symlinked run dir outside the project | `PermissionError`; no outside write |

The only remaining F3 nuance is that `mkdir` itself precedes the run lock
(the lock file must live inside the directory). No critical file is written
before the lock, and an uninitialised leftover is adoptable, so the permanent
timestamp wedge is gone. Documented in M4.17 limitations and in O4/O5.

## F6 — test flake and runtime ownership

The frozen M4.15 test and the M4.17/M4.18 replacements were run independently,
20 times each:

| Suite | Pass | Fail |
|---|---:|---:|
| Frozen `regression_m415.py::test_two_fresh_runs_same_dir_one_owner` | 11 | 9 |
| Corrected `regression_m415_fixed.py` same test | 20 | 0 |
| `tests.test_m417_concurrency` (fresh + resume) | 20 | 0 |
| `probe_m418.py ConcurrencyF6` (independent runtime) | 20 | 0 |

The frozen failure is always the same test-harness defect:
`AssertionError: 0 not found in [2, 'KeyError']`. The worker threads each enter
their own nested `mock.patch`; the loser restores `smoke.run_one` while the
winner is still running. It is not a runtime lock failure.

Independent runtime checks (not relying on the corrected test):

- Two fresh runs with a barrier: `{0, 2}`, one spawn, one journal row.
- Two resumes: `{0, 2}`, one spawn, one journal row.
- Resume + fresh: fresh 2, journal unchanged mid-run.
- Cross-process `safeio.open_lock`: second process refused; after `SIGKILL` the
  kernel releases the `flock` and the next owner succeeds.
- The frozen test was **not** used as proof of runtime correctness.

## Conclusion

F3 and F6 are confirmed. The flake is test-only and already documented; the
runtime single-owner behaviour is independently demonstrated, including across
processes and after a crash.
