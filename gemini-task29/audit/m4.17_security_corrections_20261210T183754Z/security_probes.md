# M4.17 security probes — reproduced attacks and results

All probes are offline, use temporary directories inside the project root, and
mock every experiment spawn site. "Before" means the frozen M4.16 probe; "after"
means the M4.17 implementation and the new tests.

## 1. Hard links (F1)

| Attack | Before | After | Test |
|---|---|---|---|
| `os.link(outside, run/answer.txt)`, then `write_text("answer.txt")` | External file overwritten (P2) | `UnsafePathError`; external bytes and inode untouched | `HardLinkF1.test_write_text_rejects_hardlink_and_preserves_external_bytes` |
| `os.link(outside, run/runs.jsonl)`, then `append_text` | External file appended (P2) | `UnsafePathError`; external bytes untouched | `HardLinkF1.test_append_text_rejects_hardlink_and_preserves_external_bytes` |
| Hard-linked `runs.jsonl` + `run_matrix(resume=True)` | Resume appends to the external inode | Returns 2 before spawn; external bytes unchanged | `test_resume_with_hardlinked_journal_refused_before_spawn` |
| Hard-linked `answer.txt` + resume | Matrix may spawn then write through the link | Returns 2 before spawn; external bytes unchanged | `test_resume_with_hardlinked_artifact_refused_before_spawn` |
| Attacker creates the hard link **between the nlink check and `os.replace`** | n/a (old code wrote in place) | Replace swaps the directory entry; external bytes unchanged | `test_hardlink_created_immediately_before_replace_is_harmless` |
| Attacker creates the hard link **during append, before replace** | n/a | `UnsafePathError`; external bytes unchanged | `test_hardlink_created_during_append_is_rejected` |
| `os.write` fails mid-write | Partial target possible | Old target preserved; temp removed | `test_write_exception_preserves_old_bytes_and_leaves_no_temp` |
| 12 threads × 10 concurrent appends | Lost-update risk | 120/120 rows preserved, no duplicates | `test_concurrent_appends_do_not_lose_rows` |

Mechanism: `_atomic_replace_at()` stats the target relative to the verified
parent directory, rejects `st_nlink > 1`, writes a unique `O_EXCL` temp file and
`os.replace()`s it. Appends read under an exclusive `flock` on the parent
directory and replace old+new atomically.

## 2. Directory substitution / TOCTOU (F2)

| Attack | Before | After | Test |
|---|---|---|---|
| Parent directory is a symlink | Rejected | Rejected | `test_parent_directory_symlink_is_rejected` |
| Directory swapped for a symlink **after validation, before `open`** | Write escaped to the external directory (P2) | Parent fd already refers to the verified inode; external dir stays empty; data lands in the moved original directory | `test_directory_swapped_after_walk_cannot_redirect_write` |
| Directory swapped **before temp-file creation** | Escape (P2) | `mkstemp`-equivalent uses the parent fd; no outside write | `test_directory_swapped_before_temp_creation_cannot_redirect` |
| Directory swapped **immediately before `os.replace`** | Escape (P2) | Replace is relative to the parent fd; no outside write | `test_directory_swapped_immediately_before_replace_cannot_redirect` |
| Concurrent rename/symlink churn during 80 writes | Race window (P2) | Outside directory empty; unsafe states fail closed | `test_concurrent_directory_substitution_never_escapes` |
| Final component replaced by a symlink | Rejected by `O_NOFOLLOW` | Rejected by `lstat` + `O_NOFOLLOW`; external bytes unchanged | `SecureResidualRisk.test_final_component_symlink_is_rejected` |
| `..`, outside-root, directory/FIFO target | Rejected | Rejected | `test_non_regular_and_traversal_still_rejected`, existing M4.16 acceptance tests |

Mechanism: every component is opened with `os.open(part, O_NOFOLLOW |
O_DIRECTORY, dir_fd=parent_fd)`. Temp creation, append and replace all use the
opened parent descriptor; security never re-resolves the string path.

Residual: if an attacker **renames** a verified directory after it is opened,
the descriptor follows that inode (data lands in the moved directory). The
attacker cannot redirect the write to a directory of their choosing via a
symlink. This is documented in `limitations.md`.

## 3. Fresh-run lock ordering (F3)

| Scenario | Before | After | Test |
|---|---|---|---|
| Crash between `mkdir` and `plan.json`, leaving `.m4.lock` only | Permanent timestamp wedge | Next fresh run adopts the directory under the lock and succeeds | `FreshLockF3.test_lockonly_leftover_is_adopted` |
| Crash after `plan.json`/`preflight.json`, before `run_meta.json` | Wedge | Adopted and rebound to the new plan | `test_plan_leftover_without_run_meta_is_adopted_and_rebound` |
| Complete/initialised directory | Refused | Refused | `test_initialized_directory_is_still_refused` |
| Lock is held before `plan.json`/`run_meta.json`/`preflight.json` writes | Not guaranteed | Asserted: every init write sees the lock held | `test_lock_is_held_before_initialization_writes` |
| Lock acquisition failure | Directory could be left in any state | Left adoptable; a later run succeeds | `test_failed_lock_leaves_adoptable_directory_and_next_run_succeeds` |

## 4. Resume evidence (F4)

Two resumes in the same frozen second create two distinct
`summary_resume_<UTC>_<pid>_<token>.json` files; the first file is preserved
byte-for-byte. Same for `stopped_resume`. Before, the second overwrote the first.

Tests: `ResumeEvidenceF4.test_same_second_summaries_are_unique_and_preserved`,
`test_same_second_stopped_evidence_is_unique`.

## 5. Plan creation race (F5)

Eight concurrent `write_plan()` calls to the same new path: exactly one wins,
seven get `PermissionError`, the file is valid JSON with the winner's payload,
and no temp files remain. Existing targets are refused without modification.

Tests: `PlanRaceF5.test_concurrent_writers_have_exactly_one_winner`,
`test_existing_plan_is_refused_without_change`.

## 6. Smoke pre-spawn check (regression of F1/F2)

`RunArtifacts.__init__` validates every artifact name with
`reject_hardlink=True` before `run_one` can call `subprocess.Popen`. A hard-linked
`answer.txt` raises and Popen is never called.

Test: `SmokeHardLink.test_run_one_refuses_hardlinked_artifact_before_popen`.
