"""Rows of the Program Files / Symbol Files tables and the file list WFlash writes into winIDEA. No Qt."""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from wflash.core.errors import MappingError


class State(str, Enum):
    READY = "ready"
    LOADING = "loading"
    WAITING = "waiting"
    FAILED = "failed"
    MISSING = "missing"
    NOT_SET = "not_set"


@dataclass
class Row:
    key: str  # "ffi" | "cal" | ... | "sym:ffi" | "local:<n>" | "symlocal:<n>"
    label: str  # "FFI", "App", "Local"
    path: Path | None  # None: nothing to write for this row
    ticked: bool
    state: State
    offset: int | None = None  # program rows; None = empty cell
    default_offset: int | None = None
    commit: str = ""  # short commit for the Build column
    problem: str = ""  # tooltip / block reason when not READY

    @property
    def offset_changed(self) -> bool:
        return self.default_offset is not None and self.offset != self.default_offset

    @property
    def tickable(self) -> bool:
        return self.state is not State.NOT_SET


@dataclass(frozen=True)
class DownloadRow:
    path: str
    enabled: bool
    offset: int


@dataclass(frozen=True)
class SymbolFile:
    path: str
    load: bool


@dataclass(frozen=True)
class FileList:
    downloads: tuple[DownloadRow, ...]
    symbols: tuple[SymbolFile, ...]


def find_cal_files(workspace_dir: Path, pattern: str) -> list[Path]:
    return sorted(p for p in workspace_dir.glob(pattern) if p.is_file())


def mark_missing(rows: list[Row]) -> None:
    for row in rows:
        if row.path is not None and not row.path.is_file():
            row.state = State.MISSING
            row.problem = f"File not found: {row.path}"


def block_reason(programs: list[Row], symbols: list[Row]) -> str:
    """Why Load/Flash may not run; "" when it may."""
    ticked = [r for r in programs if r.ticked]
    if not ticked:
        return "Tick at least one program file."
    for row in ticked + [r for r in symbols if r.ticked]:
        if row.state is not State.READY:
            return f"{row.label}: {row.problem or 'not ready'}"
        if row.path is None:
            return f"{row.label}: no file chosen."
    for row in ticked:
        if row.path.suffix.lower() == ".bin" and row.offset is None:
            return f"{row.label}: a .bin file needs an offset."
    return ""


def build_file_list(programs: list[Row], symbols: list[Row]) -> FileList:
    reason = block_reason(programs, symbols)
    if reason:
        raise MappingError(reason)
    # offset None (an empty cell) is written as 0
    return FileList(
        downloads=tuple(DownloadRow(str(r.path), r.ticked, r.offset or 0) for r in programs if r.path is not None),
        symbols=tuple(SymbolFile(str(r.path), r.ticked) for r in symbols if r.path is not None),
    )
