"""Find the files of an extracted artifact that match a profile pattern."""
from __future__ import annotations

import fnmatch
from pathlib import Path

from wflash.core.artifact_cache import MARKER


def match_pattern(rel_posix: str, pattern: str) -> bool:
    rel = rel_posix.lower()
    pat = pattern.lower()
    if fnmatch.fnmatchcase(rel, pat):
        return True
    return pat.startswith("**/") and fnmatch.fnmatchcase(rel, pat[3:])


def find_files(root: Path, pattern: str) -> list[Path]:
    """Files under root whose relative path matches the pattern; the cache marker is never one."""
    return [p for p in _files(root) if p.name != MARKER and match_pattern(p.relative_to(root).as_posix(), pattern)]


def _files(root: Path) -> list[Path]:
    return sorted(p for p in root.rglob("*") if p.is_file())
