"""Make winIDEA's Download Files and an application's Symbol Files equal to WFlash's file list. No Qt.

Rows are written by position: row i of the list gets row i of WFlash's table. Existing rows are
overwritten field by field (only fields that differ), missing rows are appended (tick first, path
last), extra rows are removed from the highest index down (Round 22). Nothing is rolled back: a
failure leaves winIDEA with what was written so far (user decision 2026-12-21).
"""
from __future__ import annotations

from wflash.core.errors import WinIDEAError
from wflash.core.file_list import DownloadRow, FileList, SymbolFile
from wflash.core.logging_setup import get_logger
from wflash.core.winidea_adapter import DOWNLOADS, symbols_of, tick_field

log = get_logger("winidea_files")

RESTORE_HINT = "Check the list in winIDEA, or use Tools > Restore winIDEA files…."


def _flag(value: bool) -> str:
    return "true" if value else "false"


def _is_true(value: str | None) -> bool:
    return (value or "").strip().casefold() == "true"


def download_items(rows: tuple[DownloadRow, ...]) -> list[dict[str, str]]:
    return [{"Enabled": _flag(r.enabled), "Offset": f"0x{r.offset:X}", "OffsetSub": "0x0",
             "Partition": "0", "Type": "Auto", "Path": r.path} for r in rows]


def symbol_items(files: tuple[SymbolFile, ...]) -> list[dict[str, str]]:
    return [{"Load": _flag(f.load), "Path": f.path} for f in files]


def _ordered(item: dict[str, str], tick: str) -> list[str]:
    """The tick first (a new row is ticked by default, Round 22), the path last."""
    middle = [f for f in item if f not in (tick, "Path")]
    return [f for f in (tick, *middle, "Path") if f in item]


def write_items(adapter, which: str, wanted: list[dict[str, str]], template: dict[str, str] | None = None) -> None:
    current = adapter.read_list(which)
    tick = tick_field(which)
    log.info("Writing %s: %d row(s) in winIDEA, %d wanted", which, len(current), len(wanted))
    for i in range(min(len(wanted), len(current))):
        for field in _ordered(wanted[i], tick):
            if current[i].get(field) != wanted[i][field]:
                adapter.set_field(which, i, field, wanted[i][field])
    for i in range(len(current), len(wanted)):
        index = adapter.add_item(which)
        if index != i:
            raise WinIDEAError(f"winIDEA added row {index}, WFlash expected {i}.", hint=RESTORE_HINT)
        item = {**(template or {}), **wanted[i]}
        fresh = adapter.read_list(which)[index]
        for field in _ordered(item, tick):
            if fresh.get(field) != item[field]:
                adapter.set_field(which, index, field, item[field])
    for i in range(len(current) - 1, len(wanted) - 1, -1):  # highest index first (Round 22)
        adapter.remove_item(which, i)


def snapshot(adapter, symbol_app: str) -> dict:
    return {"symbol_app": symbol_app,
            "downloads": adapter.read_list(DOWNLOADS),
            "symbols": adapter.read_list(symbols_of(symbol_app))}


def file_list_of(snap: dict) -> FileList:
    return FileList(
        tuple(DownloadRow(r.get("Path", ""), _is_true(r.get("Enabled")), int(r.get("Offset") or "0", 16))
              for r in snap["downloads"]),
        tuple(SymbolFile(r.get("Path", ""), _is_true(r.get("Load"))) for r in snap["symbols"]),
    )


def symbol_template(snap: dict) -> dict[str, str] | None:
    """The options of the first symbol file, copied onto new symbol files (e.g. Elf.LoadCodeFrom)."""
    if not snap["symbols"]:
        log.warning("%s has no symbol file to copy options from: new symbol files keep winIDEA's defaults.",
                    snap["symbol_app"])
        return None
    return {k: v for k, v in snap["symbols"][0].items() if k not in ("Path", "Load")}


def write_file_list(adapter, files: FileList, symbol_app: str, template: dict[str, str] | None) -> dict:
    """Write the downloads, then the symbol files; return the lists as winIDEA holds them afterwards."""
    write_items(adapter, DOWNLOADS, download_items(files.downloads))
    write_items(adapter, symbols_of(symbol_app), symbol_items(files.symbols), template)
    return snapshot(adapter, symbol_app)


def _first_difference(kind: str, wanted: tuple, got: tuple) -> str | None:
    for i in range(max(len(wanted), len(got))):
        w = wanted[i] if i < len(wanted) else None
        g = got[i] if i < len(got) else None
        if w != g:
            log.error("winIDEA %s row %d: WFlash wrote %r, winIDEA holds %r", kind, i + 1, w, g)
            if w is None:
                return f"{kind} row {i + 1}: not written by WFlash"
            if g is None:
                return f"{kind} row {i + 1}: missing"
            return f"{kind} row {i + 1}: different"
    return None


def check_written(files: FileList, after: dict) -> None:
    got = file_list_of(after)
    problem = (_first_difference("download", files.downloads, got.downloads)
               or _first_difference("symbol", files.symbols, got.symbols))
    if problem:
        raise WinIDEAError(
            f"winIDEA holds a different file list than WFlash wrote ({problem}).",
            hint="Nothing was programmed. Check the list in winIDEA, then Load again or use "
                 "Tools > Restore winIDEA files….",
        )


def restore_snapshot(adapter, snap: dict) -> None:
    """Put back every field of both lists from a snapshot, then read them back and compare."""
    lists = {DOWNLOADS: snap["downloads"], symbols_of(snap["symbol_app"]): snap["symbols"]}
    for which, rows in lists.items():
        write_items(adapter, which, [dict(r) for r in rows])
    for which, rows in lists.items():
        now = adapter.read_list(which)
        same = len(now) == len(rows) and all(
            all(have.get(k) == v for k, v in want.items()) for have, want in zip(now, rows))
        if not same:
            log.error("Restore of %s: winIDEA holds %r, the backup has %r", which, now, rows)
            raise WinIDEAError(f"winIDEA holds a different list than the backup after the restore ({which}).",
                               hint=RESTORE_HINT)
    log.info("Restored the winIDEA file lists of %s", snap["symbol_app"])
