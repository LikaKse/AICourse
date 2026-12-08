"""Privacy-preserving enumeration of GGUF files for the hardware baseline."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Iterable


def _display_path(path: Path, *, home: Path, repo_root: Path) -> str:
    try:
        relative = path.relative_to(home)
        return "~/" + str(relative)
    except ValueError:
        try:
            return str(path.relative_to(repo_root))
        except ValueError:
            return path.name


def scan_gguf_files(
    base_dirs: Iterable[str | Path],
    *,
    home: str | Path,
    repo_root: str | Path,
    limit: int = 50,
) -> list[dict[str, object]]:
    """Scan only allowlisted directories, never following symlinks.

    Every candidate is resolved and must remain inside its allowlisted base.
    This prevents a symlink inside ``models/`` from escaping into the home
    directory or another user location.
    """
    home_path = Path(home)
    repo_path = Path(repo_root)
    results: list[dict[str, object]] = []
    for raw_base in base_dirs:
        base = Path(raw_base)
        if not base.is_dir() or base.is_symlink():
            continue
        base_resolved = base.resolve()
        for root, dirs, files in os.walk(base, followlinks=False):
            root_path = Path(root)
            dirs[:] = [
                name
                for name in dirs
                if not (root_path / name).is_symlink()
            ]
            for name in files:
                if not name.endswith(".gguf"):
                    continue
                candidate = root_path / name
                if candidate.is_symlink():
                    continue
                try:
                    resolved = candidate.resolve()
                    resolved.relative_to(base_resolved)
                except (OSError, ValueError):
                    continue
                if not resolved.is_file():
                    continue
                results.append(
                    {
                        "name": resolved.name,
                        "location": _display_path(
                            resolved,
                            home=home_path,
                            repo_root=repo_path,
                        ),
                        "size_bytes": resolved.stat().st_size,
                    }
                )
                if len(results) >= limit:
                    return results
    return results
