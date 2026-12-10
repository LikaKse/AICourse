# F2 — independent descriptor/TOCTOU audit

**Result: CONFIRMED FIXED.** No symlink substitution at any tested point
redirected a write outside the verified run root.

## Implementation reviewed

- `_DIR_FLAGS = O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC`
  (`safeio.py:32-38`).
- `_open_root()` / `_open_dir_at()` (`safeio.py:67-78`): every component is
  opened relative to the previous descriptor.
- `_walk_dirs()` (`safeio.py:81-106`): `mkdir(..., dir_fd=parent)` then reopen
  with `O_NOFOLLOW | O_DIRECTORY`.
- `_atomic_replace_at_locked()` (`safeio.py:295-345`): temp `O_CREAT | O_EXCL |
  O_NOFOLLOW` in the verified parent; `os.replace(src_dir_fd=..., dst_dir_fd=...)`.
- `append_text()` (`safeio.py:364-410`): same descriptor, plus directory `flock`.
- `exclusive_write_json()` (`safeio.py:430-477`): temp + `os.link(src_dir_fd=...,
  dst_dir_fd=..., follow_symlinks=False)`.
- `open_lock()` (`safeio.py:480-511`): `O_NOFOLLOW`, regular-file check, `flock`.
- Static source audit confirmed the presence of `dir_fd=`, `src_dir_fd=`,
  `dst_dir_fd=`, `follow_symlinks=False`, `O_NOFOLLOW`, `O_DIRECTORY`.

## Independent reproductions (`probe_m418.DescriptorF2`)

| Attack | Result |
|---|---|
| Parent component is a symlink | `UnsafePathError`; external dir empty |
| Directory swapped **after `_walk_dirs`**, before temp | Write lands in the moved original directory; external dir empty |
| Directory swapped immediately **before temp-file creation** | External dir empty; data in moved directory |
| Directory swapped immediately **before `os.replace`** | External dir empty; data in moved directory |
| 120 writes during concurrent rename/symlink churn | External dir empty; unsafe states fail closed |
| Final component is a symlink (write) | `UnsafePathError`; external bytes unchanged |
| Final component is a symlink (read) | `UnsafePathError` |
| Target is a directory | `UnsafePathError` |
| `..` / outside-root path | `UnsafePathError` |
| `probe_m418` static token check | All required primitives present |

## macOS platform checks

The audit ran on macOS (Darwin), Python 3.12.6, APFS. Explicit checks:

| Primitive | Result |
|---|---|
| `os.open(..., dir_fd=...)` | supported |
| `os.stat(..., dir_fd=..., follow_symlinks=False)` | supported |
| `os.replace(..., src_dir_fd=..., dst_dir_fd=...)` | supported |
| `os.link(..., src_dir_fd=..., dst_dir_fd=...)` | supported |
| Directory `flock(LOCK_EX | LOCK_NB)` | supported |
| Blocking append while another fd holds the directory lock | observed (append waits, then completes) |
| Cross-process `flock` | observed (subprocess holds; parent refused; kill → parent succeeds) |

No unsupported filesystem primitive was found on the target macOS/APFS.

## Residual (P3)

- If the verified directory is **renamed** after its fd is opened, writes follow
  the inode into the renamed directory. The attacker cannot choose the
  destination path via a symlink; this requires same-user rename permission.
  Documented as O2.
- Directory `fsync` errors are ignored (`_fsync_dir`, `safeio.py:135-139`),
  making directory-entry durability best-effort on power loss. Documented as
  O6.
- `_walk_dirs(create=True)` uses `mkdir` + reopen; a concurrent creator is
  handled by `FileExistsError` + `O_NOFOLLOW` reopen. No escape observed.

## Conclusion

F2 is fixed on the target platform. No new symlink/path-traversal bypass was
found.
