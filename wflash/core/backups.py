"""JSON backups of the winIDEA file lists, taken before WFlash writes them. No Qt.

<root>/<YYYYmmdd_HHMMSS_ffffff>_<workspace stem>.json holds {"workspace", "saved_at", "snapshot"};
<root>/last_written/<key>.json holds what WFlash wrote last into a workspace, so a list WFlash
wrote itself is not backed up again. Only the workspace path and the file lists are written.
"""
from __future__ import annotations

import datetime
import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath

from wflash.core.artifact_cache import safe_segment
from wflash.core.errors import ArtifactError
from wflash.core.logging_setup import get_logger

KEEP = 20
log = get_logger("backups")


@dataclass(frozen=True)
class Backup:
    path: Path
    workspace: str
    saved_at: str
    downloads: int
    symbols: int


def _key(workspace: str) -> str:
    # Ruling R3: list_instances and get_info may spell the same workspace with other slashes or case.
    normalized = workspace.strip().casefold().replace("\\", "/")
    return hashlib.sha1(normalized.encode("utf-8")).hexdigest()[:12]


def _rows_ok(rows) -> bool:
    return isinstance(rows, list) and all(
        isinstance(r, dict) and all(isinstance(k, str) and isinstance(v, str) for k, v in r.items()) for r in rows)


def _parse(path: Path) -> tuple[str, str, dict]:
    """(workspace, saved_at, snapshot); ValueError/OSError on anything unexpected."""
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("not an object")
    workspace, saved_at, snap = data.get("workspace"), data.get("saved_at"), data.get("snapshot")
    if not (isinstance(workspace, str) and isinstance(saved_at, str) and isinstance(snap, dict)
            and isinstance(snap.get("symbol_app"), str) and _rows_ok(snap.get("downloads"))
            and _rows_ok(snap.get("symbols"))):
        raise ValueError("missing or wrong fields")
    return workspace, saved_at, snap


def _write(path: Path, workspace: str, snap: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    content = {"workspace": workspace, "saved_at": datetime.datetime.now().isoformat(timespec="seconds"),
               "snapshot": snap}
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(content, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


class BackupStore:
    def __init__(self, root: Path, keep: int = KEEP) -> None:
        self.root = root  # <download dir>/winidea_backups
        self.keep = keep

    def _record(self, workspace: str) -> Path:
        return self.root / "last_written" / f"{_key(workspace)}.json"

    def save_if_new(self, workspace: str, snap: dict) -> Path | None:
        """Back up the lists unless they are exactly what WFlash wrote last into this workspace."""
        if snap == self.last_written(workspace):
            log.info("winIDEA file lists unchanged since WFlash wrote them: no new backup")
            return None
        stem = safe_segment(PureWindowsPath(workspace.strip()).stem)
        now = datetime.datetime.now()
        path = self.root / f"{now:%Y%m%d_%H%M%S_%f}_{stem}.json"
        while path.exists():  # a coarse clock must not overwrite an older backup
            now += datetime.timedelta(microseconds=1)
            path = self.root / f"{now:%Y%m%d_%H%M%S_%f}_{stem}.json"
        try:
            _write(path, workspace, snap)
        except OSError as exc:
            log.error("Cannot write backup %s: %s", path, exc)
            raise ArtifactError("Cannot back up the winIDEA file lists.",
                                hint="Check free disk space and that the download folder is writable.") from exc
        log.info("Backed up the winIDEA file lists to %s", path)
        self._prune()
        return path

    def record_written(self, workspace: str, snap: dict) -> None:
        try:
            _write(self._record(workspace), workspace, snap)
        except OSError as exc:  # only costs a redundant backup next time
            log.warning("Cannot record the file lists written into %s: %s", workspace, exc)

    def last_written(self, workspace: str) -> dict | None:
        path = self._record(workspace)
        if not path.is_file():
            return None
        try:
            return _parse(path)[2]
        except (OSError, ValueError) as exc:
            log.warning("Ignoring unreadable record %s: %s", path, exc)
            return None

    def _files(self) -> list[Path]:
        if not self.root.is_dir():
            return []
        return sorted((p for p in self.root.glob("*.json") if p.is_file()), key=lambda p: p.name, reverse=True)

    def list(self) -> list[Backup]:
        """Newest first; unreadable files are skipped with a warning."""
        backups = []
        for path in self._files():
            try:
                workspace, saved_at, snap = _parse(path)
            except (OSError, ValueError) as exc:
                log.warning("Skipping unreadable backup %s: %s", path, exc)
                continue
            backups.append(Backup(path, workspace, saved_at, len(snap["downloads"]), len(snap["symbols"])))
        return backups

    def load(self, path: Path) -> tuple[str, dict]:
        try:
            workspace, _, snap = _parse(path)
        except (OSError, ValueError) as exc:
            log.error("Cannot read backup %s: %s", path, exc)
            raise ArtifactError(f"Cannot read the backup {path.name}.",
                                hint="Choose another backup; this file is missing or damaged.") from exc
        return workspace, snap

    def _prune(self) -> None:
        for old in self._files()[self.keep:]:
            try:
                old.unlink()
                log.info("Pruned old backup %s", old)
            except OSError as exc:
                log.warning("Cannot remove old backup %s: %s", old, exc)
