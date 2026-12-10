"""Descriptor-based safe path and file helpers for Day29.

All operations validate one path component at a time through directory file
descriptors (``openat`` semantics) with ``O_NOFOLLOW``.  Security does not
depend on re-resolving a string path after validation.

Writes never modify an existing inode: ``write_text`` and ``atomic_write_json``
write a unique temporary file and ``os.replace`` it; ``append_text`` reads the
old bytes, writes old+new to a temporary file and replaces, serialised by an
exclusive ``flock`` on the parent directory.  Hard-linked targets are rejected
before the replace, so an external inode is never modified.

The helpers are used for plan, journal, checkpoint and artifact I/O.  They do
not import project modules to avoid cycles.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import secrets
import stat
from pathlib import Path


class UnsafePathError(RuntimeError):
    """A critical path is outside its root, contains a symlink, or is unsafe."""


_DIR_FLAGS = (
    os.O_RDONLY
    | getattr(os, "O_DIRECTORY", 0)
    | getattr(os, "O_NOFOLLOW", 0)
    | getattr(os, "O_CLOEXEC", 0)
)
_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)


def _root(root: str | Path) -> Path:
    return Path(root).expanduser().resolve()


def _absolute(path: str | Path) -> Path:
    value = Path(path).expanduser()
    if not value.is_absolute():
        value = Path.cwd() / value
    return value


def _split(path: str | Path, root: str | Path) -> tuple[Path, Path, tuple[str, ...]]:
    """Return (root, lexical target, relative parts) after lexical checks."""

    root_path = _root(root)
    target = _absolute(path)
    try:
        relative = target.relative_to(root_path)
    except ValueError as exc:
        raise UnsafePathError(f"path is outside allowed root: {target}") from exc
    parts = relative.parts
    if any(part in {"", ".", ".."} for part in parts):
        raise UnsafePathError(f"path traversal rejected: {target}")
    return root_path, target, parts


def _open_root(root_path: Path) -> int:
    try:
        return os.open(root_path, _DIR_FLAGS)
    except OSError as exc:
        raise UnsafePathError(f"cannot open allowed root {root_path}: {exc}") from exc


def _open_dir_at(parent_fd: int, name: str, label: Path | str) -> int:
    try:
        return os.open(name, _DIR_FLAGS, dir_fd=parent_fd)
    except OSError as exc:
        raise UnsafePathError(f"symlink or non-directory component rejected: {label}: {exc}") from exc


def _walk_dirs(root_fd: int, parts: tuple[str, ...], *, create: bool = False,
               mode: int = 0o700) -> int:
    """Open/create every directory component relative to *root_fd*.

    The returned descriptor is owned by the caller.  Symlinked components are
    rejected by ``O_NOFOLLOW``; a concurrent swap cannot redirect an already
    opened descriptor.
    """

    fd = os.dup(root_fd)
    try:
        for part in parts:
            if create:
                try:
                    os.mkdir(part, mode, dir_fd=fd)
                except FileExistsError:
                    pass
                except OSError as exc:
                    raise UnsafePathError(f"cannot create directory {part}: {exc}") from exc
            next_fd = _open_dir_at(fd, part, part)
            os.close(fd)
            fd = next_fd
        return fd
    except BaseException:
        os.close(fd)
        raise


def _regular_fd(fd: int, path: Path | str) -> os.stat_result:
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode):
        raise UnsafePathError(f"not a regular file: {path}")
    return info


def _open_file_at(
    parent_fd: int, name: str, flags: int, mode: int = 0o600
) -> int:
    try:
        return os.open(name, flags | _NOFOLLOW, mode, dir_fd=parent_fd)
    except FileNotFoundError:
        raise
    except OSError as exc:
        raise UnsafePathError(f"unsafe file open rejected: {name}: {exc}") from exc


def _close_quietly(fd: int | None) -> None:
    if fd is not None:
        try:
            os.close(fd)
        except OSError:
            pass


def _fsync_dir(fd: int) -> None:
    try:
        os.fsync(fd)
    except OSError:
        pass


def assert_safe_path(
    path: str | Path, root: str | Path, *, reject_hardlink: bool = False
) -> Path:
    """Reject '..', symlink components, outside-root and non-regular targets."""

    root_path, target, parts = _split(path, root)
    if not parts:
        raise UnsafePathError(f"target is the allowed root, not a file: {target}")
    fd = _open_root(root_path)
    try:
        for index, part in enumerate(parts):
            last = index == len(parts) - 1
            try:
                info = os.stat(part, dir_fd=fd, follow_symlinks=False)
            except FileNotFoundError:
                # A missing suffix cannot contain a symlink; creation is done
                # through the descriptor-based ensure/create helpers.
                return target
            except OSError as exc:
                raise UnsafePathError(f"cannot stat component {part}: {exc}") from exc
            if stat.S_ISLNK(info.st_mode):
                raise UnsafePathError(f"symlink component rejected: {part}")
            if last:
                if not stat.S_ISREG(info.st_mode):
                    raise UnsafePathError(f"target is not a regular file: {target}")
                if reject_hardlink and info.st_nlink > 1:
                    raise UnsafePathError(f"hard-linked target rejected: {target}")
                return target
            if not stat.S_ISDIR(info.st_mode):
                raise UnsafePathError(f"non-directory path component: {part}")
            next_fd = _open_dir_at(fd, part, part)
            os.close(fd)
            fd = next_fd
        raise UnsafePathError(f"target is the allowed root, not a file: {target}")
    finally:
        _close_quietly(fd)


def assert_safe_dir(path: str | Path, root: str | Path) -> Path:
    """Reject symlink components and non-directory existing components."""

    root_path, target, parts = _split(path, root)
    if not parts:
        return target
    fd = _open_root(root_path)
    try:
        for index, part in enumerate(parts):
            last = index == len(parts) - 1
            try:
                info = os.stat(part, dir_fd=fd, follow_symlinks=False)
            except FileNotFoundError:
                return target
            except OSError as exc:
                raise UnsafePathError(f"cannot stat directory {part}: {exc}") from exc
            if stat.S_ISLNK(info.st_mode):
                raise UnsafePathError(f"symlink directory rejected: {part}")
            if not stat.S_ISDIR(info.st_mode):
                raise UnsafePathError(f"not a directory: {target}")
            if last:
                return target
            next_fd = _open_dir_at(fd, part, part)
            os.close(fd)
            fd = next_fd
        return target
    finally:
        _close_quietly(fd)


def ensure_dir(path: str | Path, root: str | Path, mode: int = 0o700) -> Path:
    """Create a directory tree without following symlinks."""

    root_path, target, parts = _split(path, root)
    if not parts:
        if not root_path.is_dir():
            raise UnsafePathError(f"allowed root is not a directory: {root_path}")
        return target
    root_fd = _open_root(root_path)
    try:
        fd = _walk_dirs(root_fd, parts, create=True, mode=mode)
        _close_quietly(fd)
    finally:
        _close_quietly(root_fd)
    return target


def read_bytes(path: str | Path, root: str | Path) -> bytes:
    root_path, target, parts = _split(path, root)
    if not parts:
        raise UnsafePathError(f"target is the allowed root, not a file: {target}")
    root_fd = _open_root(root_path)
    try:
        parent_fd = _walk_dirs(root_fd, parts[:-1])
        try:
            fd = _open_file_at(parent_fd, parts[-1], os.O_RDONLY)
            try:
                _regular_fd(fd, target)
                chunks: list[bytes] = []
                while True:
                    chunk = os.read(fd, 1024 * 1024)
                    if not chunk:
                        break
                    chunks.append(chunk)
                return b"".join(chunks)
            finally:
                _close_quietly(fd)
        finally:
            _close_quietly(parent_fd)
    finally:
        _close_quietly(root_fd)


def read_text(path: str | Path, root: str | Path) -> str:
    return read_bytes(path, root).decode("utf-8")


def sha256_file(path: str | Path, root: str | Path) -> str:
    return hashlib.sha256(read_bytes(path, root)).hexdigest()


def _write_all(fd: int, data: bytes) -> None:
    offset = 0
    while offset < len(data):
        offset += os.write(fd, data[offset:])


def _unique_temp_name(name: str) -> str:
    return f".{name}.{secrets.token_hex(16)}.tmp"


def _atomic_replace_at(
    parent_fd: int,
    name: str,
    data: bytes,
    *,
    default_mode: int = 0o600,
    already_locked: bool = False,
) -> None:
    """Replace *name* in *parent_fd* without modifying an existing inode."""

    if not already_locked:
        fcntl.flock(parent_fd, fcntl.LOCK_EX)
    try:
        _atomic_replace_at_locked(
            parent_fd, name, data, default_mode=default_mode
        )
    finally:
        if not already_locked:
            try:
                fcntl.flock(parent_fd, fcntl.LOCK_UN)
            except OSError:
                pass


def _atomic_replace_at_locked(
    parent_fd: int, name: str, data: bytes, *, default_mode: int = 0o600
) -> None:
    existing_mode: int | None = None
    try:
        info = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
    except FileNotFoundError:
        info = None
    except OSError as exc:
        raise UnsafePathError(f"cannot stat target {name}: {exc}") from exc
    if info is not None:
        if stat.S_ISLNK(info.st_mode):
            raise UnsafePathError(f"symlink target rejected: {name}")
        if not stat.S_ISREG(info.st_mode):
            raise UnsafePathError(f"target is not a regular file: {name}")
        if info.st_nlink > 1:
            raise UnsafePathError(f"hard-linked target rejected: {name}")
        existing_mode = stat.S_IMODE(info.st_mode)

    tmp_name = _unique_temp_name(name)
    fd = os.open(
        tmp_name,
        os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NOFOLLOW,
        default_mode,
        dir_fd=parent_fd,
    )
    try:
        if existing_mode is not None:
            try:
                os.fchmod(fd, existing_mode)
            except OSError:
                pass
        _write_all(fd, data)
        os.fsync(fd)
    except BaseException:
        _close_quietly(fd)
        try:
            os.unlink(tmp_name, dir_fd=parent_fd)
        except OSError:
            pass
        raise
    _close_quietly(fd)
    try:
        os.replace(tmp_name, name, src_dir_fd=parent_fd, dst_dir_fd=parent_fd)
    except BaseException:
        try:
            os.unlink(tmp_name, dir_fd=parent_fd)
        except OSError:
            pass
        raise
    _fsync_dir(parent_fd)


def write_text(path: str | Path, text: str, root: str | Path) -> Path:
    root_path, target, parts = _split(path, root)
    if not parts:
        raise UnsafePathError(f"target is the allowed root, not a file: {target}")
    root_fd = _open_root(root_path)
    try:
        parent_fd = _walk_dirs(root_fd, parts[:-1], create=True)
        try:
            _atomic_replace_at(parent_fd, parts[-1], text.encode("utf-8"))
        finally:
            _close_quietly(parent_fd)
    finally:
        _close_quietly(root_fd)
    return target


def append_text(path: str | Path, text: str, root: str | Path) -> Path:
    """Append atomically: read old bytes, replace with old+new under a dir lock."""

    root_path, target, parts = _split(path, root)
    if not parts:
        raise UnsafePathError(f"target is the allowed root, not a file: {target}")
    root_fd = _open_root(root_path)
    try:
        parent_fd = _walk_dirs(root_fd, parts[:-1], create=True)
        try:
            fcntl.flock(parent_fd, fcntl.LOCK_EX)
            try:
                existing = b""
                try:
                    fd = _open_file_at(parent_fd, parts[-1], os.O_RDONLY)
                except FileNotFoundError:
                    fd = None
                if fd is not None:
                    try:
                        info = _regular_fd(fd, target)
                        if info.st_nlink > 1:
                            raise UnsafePathError(f"hard-linked target rejected: {target}")
                        chunks: list[bytes] = []
                        while True:
                            chunk = os.read(fd, 1024 * 1024)
                            if not chunk:
                                break
                            chunks.append(chunk)
                        existing = b"".join(chunks)
                    finally:
                        _close_quietly(fd)
                _atomic_replace_at(
                    parent_fd,
                    parts[-1],
                    existing + text.encode("utf-8"),
                    already_locked=True,
                )
            finally:
                try:
                    fcntl.flock(parent_fd, fcntl.LOCK_UN)
                except OSError:
                    pass
        finally:
            _close_quietly(parent_fd)
    finally:
        _close_quietly(root_fd)
    return target


def atomic_write_json(path: str | Path, payload: dict, root: str | Path) -> Path:
    data = (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    root_path, target, parts = _split(path, root)
    if not parts:
        raise UnsafePathError(f"target is the allowed root, not a file: {target}")
    root_fd = _open_root(root_path)
    try:
        parent_fd = _walk_dirs(root_fd, parts[:-1], create=True)
        try:
            _atomic_replace_at(parent_fd, parts[-1], data)
        finally:
            _close_quietly(parent_fd)
    finally:
        _close_quietly(root_fd)
    return target


def exclusive_write_json(path: str | Path, payload: dict, root: str | Path) -> Path:
    """Create a new JSON file atomically; fail if the target already exists."""

    data = (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    root_path, target, parts = _split(path, root)
    if not parts:
        raise UnsafePathError(f"target is the allowed root, not a file: {target}")
    root_fd = _open_root(root_path)
    try:
        parent_fd = _walk_dirs(root_fd, parts[:-1], create=True)
        try:
            tmp_name = _unique_temp_name(parts[-1])
            fd = os.open(
                tmp_name,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NOFOLLOW,
                0o600,
                dir_fd=parent_fd,
            )
            try:
                _write_all(fd, data)
                os.fsync(fd)
            except BaseException:
                _close_quietly(fd)
                try:
                    os.unlink(tmp_name, dir_fd=parent_fd)
                except OSError:
                    pass
                raise
            _close_quietly(fd)
            try:
                os.link(
                    tmp_name,
                    parts[-1],
                    src_dir_fd=parent_fd,
                    dst_dir_fd=parent_fd,
                    follow_symlinks=False,
                )
            finally:
                try:
                    os.unlink(tmp_name, dir_fd=parent_fd)
                except OSError:
                    pass
            _fsync_dir(parent_fd)
        finally:
            _close_quietly(parent_fd)
    finally:
        _close_quietly(root_fd)
    return target


def open_lock(path: str | Path, root: str | Path) -> int:
    """Open and non-blockingly lock a regular file; never follows symlinks."""

    root_path, target, parts = _split(path, root)
    if not parts:
        raise UnsafePathError(f"target is the allowed root, not a file: {target}")
    root_fd = _open_root(root_path)
    fd: int | None = None
    try:
        parent_fd = _walk_dirs(root_fd, parts[:-1], create=True)
        try:
            fd = os.open(
                parts[-1],
                os.O_RDWR | os.O_CREAT | _NOFOLLOW,
                0o600,
                dir_fd=parent_fd,
            )
            info = _regular_fd(fd, target)
            if info.st_nlink > 1:
                os.close(fd)
                fd = None
                raise UnsafePathError(f"hard-linked lock file rejected: {target}")
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BaseException:
            _close_quietly(fd)
            fd = None
            raise
        finally:
            _close_quietly(parent_fd)
    finally:
        _close_quietly(root_fd)
    return fd


def release_lock(fd: int) -> None:
    try:
        fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)
