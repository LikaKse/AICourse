# F1 — independent hard-link audit

**Result: CONFIRMED FIXED.** The external inode is never modified in any
reproduced scenario: content, inode number and link count are preserved or the
operation fails closed.

## Implementation reviewed

- `safeio._atomic_replace_at_locked()` (`safeio.py:295-345`): `stat` the target
  relative to the verified parent descriptor, reject `S_ISLNK`, non-regular and
  `st_nlink > 1`, write a unique `O_EXCL` temp, `os.replace()` the entry.
- `safeio.write_text()` (`safeio.py:348-361`), `atomic_write_json()`
  (`safeio.py:413-427`) use that helper.
- `safeio.append_text()` (`safeio.py:364-410`): exclusive `flock` on the verified
  parent directory, read old bytes, reject `st_nlink > 1`, replace with old+new.
- `smoke.RunArtifacts.__init__` (`smoke.py:250-270`) validates all seven
  artifact names with `reject_hardlink=True` before `run_one()` can spawn.
- `matrix.assert_run_files_safe()` / `assert_cell_artifacts_safe()`
  (`matrix.py:780-800`) reject hard-linked critical files before resume/spawn.

## Independent reproductions (`probe_m418.HardLinksF1`)

| Probe | Result |
|---|---|
| `write_text` on `root/answer.txt` hard-linked to external | `UnsafePathError`; external content, inode and nlink unchanged |
| `append_text` on hard-linked `runs.jsonl` | `UnsafePathError`; external bytes/inode unchanged |
| `atomic_write_json` on hard-linked `progress.json` | `UnsafePathError`; external unchanged |
| `RunArtifacts.write_text` on hard-linked artifact | `UnsafePathError`; external unchanged |
| `run_matrix(resume=True)` with hard-linked `runs.jsonl` | code 2, 0 spawns, external bytes unchanged |
| `run_matrix(resume=True)` with hard-linked `answer.txt` | code 2, 0 spawns, external bytes unchanged |
| Hard link created **between stat and replace** | write succeeds, external inode untouched (entry replaced) |
| Hard link created **during append**, before replace | `UnsafePathError`, external unchanged |
| `os.write` fails mid-write | old target preserved, temp removed |
| `os.replace` fails | old target preserved, temp removed |
| Existing mode `0640` | preserved by write and append |
| 10 threads × 8 appends | 80/80 rows, no loss, no duplicates |
| Reader during 150 atomic JSON replacements | 0 invalid JSON observations |

## Notes

- The check is not limited to `st_nlink`: even if a hard link appears after the
  check, the write is an atomic `os.replace` of the directory entry, so the
  external inode is still untouched. This was reproduced by injecting the link
  inside the replace path. In that injected race the replaced entry can
  decrement a link count (metadata), but no bytes are written to the external
  inode; a pre-existing hard link is refused before any replace.
- Hard-linked writable targets are refused rather than silently replaced; this
  is deliberate fail-closed behaviour.
- `atomic_write_json` is also hard-link safe; the old M4.16 test that expected
  write-over-hardlink to succeed now fails by design and is replaced by
  `regression_m416_secure.py::test_atomic_write_over_hardlink_is_rejected`.

## Conclusion

No F1 regression. No new hard-link bypass was found.
