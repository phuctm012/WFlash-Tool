"""Program Files and Symbol Files tables of the Flash tab (spec 2026-12-21, 3.1).

One row per part of the profile, in profile order (FFI, CAL, BM, FBL, HPS), then the local files
the user added, in the order added. The parts are PartController objects (no widgets); the CAL
row is built here from the workspace folder. The rows are drawn again from scratch on every
change, so the tables never hold state of their own: ticks, offsets and local files live in
the settings.

Host contract (MainWindow from Task 13; tests use HostWindow): ui, settings, profile, adapter,
_workers, _closing, _save_settings(), flash_active(), selected_instance(), _update_flash_controls(),
open_source_dialog(role) (Task 12), and what PartController needs.

Threading (CLAUDE.md): the one worker here, "tools-ticks", reads winIDEA's lists the first time a
workspace is seen. Its slots are bound methods of the window (rule 8); its result is dropped when
the window closes or the ticks were reloaded or edited meanwhile (rule 4: `_ticks_generation` is
bumped before the worker is cancelled). It is a "tools-" worker, so Flash and the other tools
wait for it.
"""
from __future__ import annotations

import json
from fnmatch import fnmatchcase
from functools import partial
from pathlib import Path, PureWindowsPath

from PySide6.QtCore import QTimer, Qt
from PySide6.QtGui import QColor, QFontMetrics
from PySide6.QtWidgets import QFileDialog, QHeaderView, QMenu, QPushButton, QTableWidgetItem

from wflash.core.backups import BackupStore
from wflash.core.errors import WFlashError
from wflash.core.file_list import (
    FileList, Row, State, block_reason, build_file_list, find_cal_files, mark_missing,
)
from wflash.core.logging_setup import get_logger
from wflash.core.winidea_adapter import DOWNLOADS, symbols_of
from wflash.core.winidea_files import file_list_of
from wflash.gui.part_controller import COMMIT, LOCAL, MANUAL, NO_SYMBOL, PartController, error_text
from wflash.gui.theme import current_theme
from wflash.gui.workers import WorkerContext

log = get_logger("ui.rows")

# Program Files columns, then Symbol Files columns (main_window.ui).
TICK, PART, SOURCE, FILE, BUILD, OFFSET, CHOOSE = range(7)
S_TICK, S_PART, S_FOLLOWS, S_FILE, S_BUILD = range(5)

WORKSPACE = "workspace"  # CAL source: the .sre next to the workspace; LOCAL is shared with the parts
SOURCE_TEXT = {COMMIT: "From checked-out commit", MANUAL: "Manual", LOCAL: "Local", WORKSPACE: "Workspace"}
NOT_SET_SOURCE = "Not set"
CHOOSE_TEXT = "Choose\u2026"
NOT_LOADED_NOTE = " \u00b7 not loaded into winIDEA yet"
# Defaults until winIDEA's lists were read for a workspace: the FFI part (program and App
# symbol) and CAL on, the rest off.
DEFAULT_TICKS = {"ffi": True, "sym:ffi": True, "cal": True}
PROGRAM_FILTER = "Program files (*.s3 *.srec *.s19 *.sre *.mot *.bin *.cara *.hex)"
SYMBOL_FILTER = "Symbol files (*.elf)"
OFFSET_ALPHA = 70
CHOOSE_MARGIN = 16  # px of slack in the Choose… column on top of what the button needs
CHOOSE_PADDING_X = 10  # the stylesheet's padding of a table button, each side
CHOOSE_INSET_X = 4 + 1  # its margin plus its border, each side
# File cell colour by row state (theme tokens): green ready, yellow on its way, grey not set, red a problem.
FILE_TOKEN = {State.READY: "file_ok", State.LOADING: "file_wait", State.WAITING: "file_wait",
              State.NOT_SET: "file_none", State.MISSING: "file_bad", State.FAILED: "file_bad"}


def format_offset(value: int | None) -> str:
    return "" if value is None else f"0x{value:X}"


def parse_offset(text: str) -> int | None:
    """"" -> None (an empty cell); "1000" or "0x1000" -> 0x1000; ValueError otherwise."""
    text = text.strip()
    if not text:
        return None
    value = int(text, 16)
    if value < 0:
        raise ValueError(f"negative offset {text!r}")
    return value


def build_text(row: Row) -> str:
    """Only \u2713 and \u2717 are symbols; a part on its way shows the commit it is getting."""
    if row.state is State.READY:
        return f"{row.commit} \u2713" if row.commit else NO_SYMBOL
    if row.state in (State.LOADING, State.WAITING):
        return row.commit
    if row.state is State.MISSING and row.path is not None:
        return "\u2717 not found"
    if row.state is State.NOT_SET:
        return NO_SYMBOL
    return "\u2717 \u2026"


def file_text(row: Row) -> tuple[str, str]:
    """(text, tooltip) of the File cell: the file name, else what the row is doing or what is wrong."""
    if row.path is not None:
        tip = f"File not found: {row.path}" if row.state is State.MISSING else str(row.path)
        return row.path.name, tip
    if row.state is State.NOT_SET:
        return NO_SYMBOL, row.problem
    return row.problem, row.problem


def _last_segment(pattern: str) -> str:
    return pattern.replace("\\", "/").rsplit("/", 1)[-1].casefold()


def _names(rows: list[dict[str, str]], tick: str) -> list[str]:
    return [PureWindowsPath(r.get("Path", "")).name.casefold() for r in rows
            if (r.get(tick) or "").strip().casefold() == "true"]


def ticks_from_lists(profile, downloads: list[dict[str, str]], symbols: list[dict[str, str]]) -> dict[str, bool]:
    """A part row is ticked when an enabled download row of winIDEA has a file name matching the
    last segment of its pattern; a symbol row likewise with a loaded symbol file (spec 3.1)."""
    enabled, loaded = _names(downloads, "Enabled"), _names(symbols, "Load")
    ticks: dict[str, bool] = {}
    for spec in profile.parts:
        pattern = _last_segment(spec.program)
        ticks[spec.role] = any(fnmatchcase(name, pattern) for name in enabled)
        if spec.symbol is not None:
            pattern = _last_segment(spec.symbol.pattern)
            ticks[f"sym:{spec.role}"] = any(fnmatchcase(name, pattern) for name in loaded)
    return ticks


def _read_lists(adapter, instance_id: str, symbol_app: str, _ctx: WorkerContext):
    """Worker: winIDEA's download rows and symbol files, read only."""
    adapter.connect(instance_id)
    try:
        return adapter.read_list(DOWNLOADS), adapter.read_list(symbols_of(symbol_app))
    finally:
        adapter.disconnect()


class PartRowsMixin:
    """Both tables of the Flash tab, their ticks, offsets and local files."""

    # -- set-up -------------------------------------------------------------------------
    def _init_part_rows(self) -> None:
        """Once, in the window's __init__ (GUI thread, rule 6)."""
        self.parts: dict[str, PartController] = {}
        self._retired_parts: list[PartController] = []  # aborted, kept parented until the window closes
        self._rows_profile_file = ""
        self._shown_programs: list[Row] = []
        self._shown_symbols: list[Row] = []
        self._ticks: dict[str, bool] = {}
        self._ticks_workspace: str | None = None
        self._ticks_generation = 0
        self._ticks_starts: dict[str, tuple[int, str]] = {}  # worker key -> (generation, settings key)
        self._ticks_worker: str | None = None
        # Edits arrive inside the table's own itemChanged: redraw on the next loop turn, not in it.
        self._rows_timer = QTimer(self)
        self._rows_timer.setSingleShot(True)
        self._rows_timer.setInterval(0)
        self._rows_timer.timeout.connect(self.rebuild_part_rows)

        programs, symbols = self.ui.tableWidget_programFiles, self.ui.tableWidget_symbolFiles
        for table, stretch in ((programs, FILE), (symbols, S_FILE)):
            table.setTextElideMode(Qt.TextElideMode.ElideMiddle)  # a long path keeps both ends
            header = table.horizontalHeader()
            for col in range(table.columnCount()):
                mode = QHeaderView.ResizeMode.Stretch if col == stretch else QHeaderView.ResizeMode.ResizeToContents
                header.setSectionResizeMode(col, mode)
        programs.itemChanged.connect(self._on_program_item_changed)
        symbols.itemChanged.connect(self._on_symbol_item_changed)
        programs.cellDoubleClicked.connect(self._on_program_double_clicked)
        programs.customContextMenuRequested.connect(self._on_program_context_menu)
        programs.itemSelectionChanged.connect(self._update_remove_buttons)
        symbols.itemSelectionChanged.connect(self._update_remove_buttons)
        self.ui.pushButton_addLocalProgram.clicked.connect(self.add_local_program)
        self.ui.pushButton_addLocalSymbol.clicked.connect(self.add_local_symbol)
        self.ui.pushButton_removeProgram.clicked.connect(self.remove_local_program)
        self.ui.pushButton_removeSymbol.clicked.connect(self.remove_local_symbol)
        self.ui.comboBox_instance.currentIndexChanged.connect(self.part_rows_instance_changed)
        self._update_remove_buttons()

    def configure_part_rows(self) -> None:
        """A profile was selected (or none): one PartController per GitLab part, CAL built here."""
        for part in self.parts.values():
            part.abort()  # never deleted: a worker of it may still report (parented to the window)
            self._retired_parts.append(part)
        self.parts = {}
        profile = self.profile
        self._rows_profile_file = self.settings.last_profile if profile is not None else ""
        if profile is not None:
            for spec in profile.parts:
                if spec.role == "cal":
                    continue
                part = PartController(self, spec)
                part.firmwareChanged.connect(self.rebuild_part_rows)
                part.busyChanged.connect(self.rebuild_part_rows)
                self.parts[spec.role] = part
            for part in self.parts.values():
                part.configure(profile, self._rows_profile_file)
        self._ticks_workspace = None
        self._load_ticks()
        self.rebuild_part_rows()

    def part_rows_instance_changed(self, *_args) -> None:
        """Another winIDEA instance: its workspace has its own ticks and its own CAL file."""
        if self._closing:
            return
        if self._workspace() != self._ticks_workspace:
            self._load_ticks()
        self.rebuild_part_rows()

    def part_rows_window_activated(self) -> None:
        """Back to the window: files may have gone, repositories may have moved."""
        if self._closing or self.flash_active():
            return
        for part in self.parts.values():
            part.on_window_activated()
        self.rebuild_part_rows()

    # -- keys and settings --------------------------------------------------------------
    def _workspace(self) -> str:
        instance = self.selected_instance()
        return str(instance.get("workspace") or "").strip() if instance else ""

    def _part_key(self, role: str) -> str:
        return f"{self._rows_profile_file}#{role}"

    def _ticks_key(self) -> str | None:
        workspace = self._ticks_workspace
        if not self._rows_profile_file or not workspace:
            return None
        return f"{self._rows_profile_file}#{workspace}"

    def _save_ticks(self, key: str | None = None) -> None:
        key = key or self._ticks_key()
        if key is None:
            return  # no workspace yet: kept for this session only
        self.settings.part_ticks[key] = json.dumps(self._ticks)
        self._save_settings()

    def _load_ticks(self) -> None:
        """Saved ticks of the selected workspace, or the defaults and a read of winIDEA's lists."""
        self._ticks_generation += 1  # rule 4: before cancelling
        self._workers.cancel(self._ticks_worker)
        self._ticks_workspace = self._workspace()
        key = self._ticks_key()
        saved = None
        if key is not None and key in self.settings.part_ticks:
            try:
                saved = json.loads(self.settings.part_ticks[key])
            except ValueError:
                log.warning("Ignoring unreadable ticks saved for %s", self._ticks_workspace)
        if isinstance(saved, dict):
            self._ticks = {str(k): bool(v) for k, v in saved.items()}
            return
        self._ticks = dict(DEFAULT_TICKS)
        if key is not None and self.profile is not None:
            self._start_first_ticks(key)

    def _offset_of(self, spec) -> int | None:
        text = self.settings.part_offsets.get(self._part_key(spec.role))
        if text is None:
            return spec.offset
        try:
            return parse_offset(text)
        except ValueError:
            log.warning("Ignoring the saved offset %r of %s", text, spec.display_label)
            return spec.offset

    def _local_data(self) -> dict:
        try:
            data = json.loads(self.settings.local_files.get(self._rows_profile_file, "") or "{}")
        except ValueError:
            data = {}
        if not isinstance(data, dict):
            data = {}
        result = {}
        for kind in ("programs", "symbols"):
            entries = data.get(kind)
            result[kind] = [e for e in entries if isinstance(e, dict) and e.get("path")] if isinstance(entries, list) else []
        return result

    def _save_local_data(self, data: dict) -> None:
        if not self._rows_profile_file:
            return
        self.settings.local_files[self._rows_profile_file] = json.dumps(data)
        self._save_settings()

    # -- rows ---------------------------------------------------------------------------
    def program_rows(self) -> list[Row]:
        rows: list[Row] = []
        if self.profile is None:
            return rows
        for spec in self.profile.parts:
            ticked = self._ticks.get(spec.role, False)
            if spec.role == "cal":
                rows.append(self._cal_row(spec, ticked))
            elif spec.role in self.parts:
                rows.append(self.parts[spec.role].program_row(ticked, self._offset_of(spec)))
        for n, entry in enumerate(self._local_data()["programs"]):
            try:
                offset = parse_offset(str(entry.get("offset") or ""))
            except ValueError:
                offset = None
            rows.append(Row(f"local:{n}", "Local", Path(entry["path"]), bool(entry.get("ticked")), State.READY, offset))
        mark_missing(rows)
        return rows

    def symbol_rows(self) -> list[Row]:
        rows: list[Row] = []
        if self.profile is None:
            return rows
        for spec in self.profile.parts:
            part = self.parts.get(spec.role)
            if part is None:
                continue
            row = part.symbol_row(self._ticks.get(f"sym:{spec.role}", False))
            if row is not None:
                rows.append(row)
        for n, entry in enumerate(self._local_data()["symbols"]):
            rows.append(Row(f"symlocal:{n}", "Local", Path(entry["path"]), bool(entry.get("ticked")), State.READY))
        mark_missing(rows)
        return rows

    def _cal_mode(self) -> str:
        return LOCAL if self.settings.part_modes.get(self._part_key("cal")) == LOCAL else WORKSPACE

    def _cal_row(self, spec, ticked: bool) -> Row:
        offset = self._offset_of(spec)

        def row(state: State, path: Path | None = None, problem: str = "") -> Row:
            return Row("cal", spec.display_label, path, ticked, state, offset, spec.offset, problem=problem)

        if self._cal_mode() == LOCAL:
            path = self.settings.part_local.get(self._part_key("cal"), "")
            if not path:
                return row(State.MISSING, None, "No file chosen. Click Choose\u2026")
            return row(State.READY, Path(path))
        instance = self.selected_instance()
        if not instance or not instance.get("workspace"):
            return row(State.FAILED, None, "Select a winIDEA instance.")
        found = find_cal_files(Path(instance["workspace"]).parent, spec.program)
        if len(found) == 1:
            return row(State.READY, found[0])
        if not found:
            return row(State.FAILED, None, "No CAL file next to the workspace.")
        return row(State.FAILED, None, f"{len(found)} CAL files next to the workspace; choose Local.")

    def _source_text(self, row: Row) -> str:
        if row.key == "cal":
            return SOURCE_TEXT[self._cal_mode()]
        if row.key.startswith("local:"):
            return SOURCE_TEXT[LOCAL]
        part = self.parts.get(row.key)
        return SOURCE_TEXT.get(part.source, NOT_SET_SOURCE) if part is not None else NOT_SET_SOURCE

    def _build_tooltip(self, row: Row) -> str:
        if row.problem:
            return row.problem
        part = self.parts.get(row.key.removeprefix("sym:"))
        return part.status if part is not None and row.state is State.READY else ""

    # -- drawing ------------------------------------------------------------------------
    def schedule_part_rows(self) -> None:
        self._rows_timer.start()

    def rebuild_part_rows(self, *_args) -> None:
        if self._closing:
            return
        programs, symbols = self.program_rows(), self.symbol_rows()
        self._shown_programs, self._shown_symbols = programs, symbols
        locked = self.flash_active()
        self._fill_table(self.ui.tableWidget_programFiles, programs, self._fill_program_row, locked)
        self._fill_table(self.ui.tableWidget_symbolFiles, symbols, self._fill_symbol_row, locked)
        self._fit_choose_column()
        for button in (self.ui.pushButton_addLocalProgram, self.ui.pushButton_addLocalSymbol):
            button.setEnabled(not locked and self.profile is not None)
        reason = block_reason(programs, symbols) if self.profile is not None else ""
        self.ui.label_flashBlocked.setText(reason)
        self.ui.label_flashBlocked.setVisible(bool(reason))
        self._update_remove_buttons()
        self._update_flash_controls()

    def refit_choose_column(self, *_args) -> None:
        """On the next loop turn: the window was shown or moved to another screen (fonts, scaling)."""
        QTimer.singleShot(0, self, self._fit_choose_column)  # dropped if the window is gone

    def _fit_choose_column(self) -> None:
        """ResizeToContents measures the Choose… buttons before the stylesheet pads them, which cut
        their text on Windows: size the column from a polished button and its text instead. Also run
        when the window is shown and when it moves to a screen with another scaling."""
        table = self.ui.tableWidget_programFiles
        button = table.cellWidget(0, CHOOSE) if table.rowCount() else None
        if button is None:
            return
        button.ensurePolished()
        # The text measured with the button's own font as well: on Windows the hint alone was short.
        text = QFontMetrics(button.font()).horizontalAdvance(button.text())
        need = max(button.sizeHint().width(), text + 2 * (CHOOSE_PADDING_X + CHOOSE_INSET_X))
        width = need + CHOOSE_MARGIN
        header = table.horizontalHeader()
        if header.sectionResizeMode(CHOOSE) is not QHeaderView.ResizeMode.Fixed:
            header.setSectionResizeMode(CHOOSE, QHeaderView.ResizeMode.Fixed)
        if header.sectionSize(CHOOSE) != width:
            table.setColumnWidth(CHOOSE, width)

    def refresh_loading_cells(self, *_args) -> None:
        """A part's download moved on: only the File cells of loading rows change (no redraw)."""
        if self._closing:
            return
        for table, shown, column in ((self.ui.tableWidget_programFiles, self._shown_programs, FILE),
                                     (self.ui.tableWidget_symbolFiles, self._shown_symbols, S_FILE)):
            table.blockSignals(True)  # itemChanged would schedule a whole redraw
            try:
                for i, row in enumerate(shown):
                    part = self.parts.get(row.key.removeprefix("sym:"))
                    item = table.item(i, column)
                    if row.state is State.LOADING and part is not None and item is not None and part.loading():
                        text = part.loading_text()
                        item.setText(text)
                        item.setToolTip(text)
            finally:
                table.blockSignals(False)

    def _fill_table(self, table, rows: list[Row], fill, locked: bool) -> None:
        selected = self._selected_key(table)
        table.blockSignals(True)
        try:
            table.setRowCount(0)  # drops the old Choose… buttons too
            table.setRowCount(len(rows))
            for i, row in enumerate(rows):
                fill(table, i, row, locked)
        finally:
            table.blockSignals(False)
        if selected is not None:
            for i, row in enumerate(rows):
                if row.key == selected:
                    table.selectRow(i)

    @staticmethod
    def _selected_key(table) -> str | None:
        rows = table.selectionModel().selectedRows() if table.selectionModel() else []
        if not rows:
            return None
        key = table.item(rows[0].row(), PART)
        return key.data(Qt.ItemDataRole.UserRole) if key is not None else None

    @staticmethod
    def _text_item(text: str, tooltip: str = "") -> QTableWidgetItem:
        item = QTableWidgetItem(text)
        item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
        if tooltip:
            item.setToolTip(tooltip)
        return item

    @staticmethod
    def _tick_item(row: Row, locked: bool) -> QTableWidgetItem:
        item = QTableWidgetItem()
        flags = Qt.ItemFlag.ItemIsSelectable
        if row.tickable:
            flags |= Qt.ItemFlag.ItemIsEnabled
            if not locked:
                flags |= Qt.ItemFlag.ItemIsUserCheckable
        item.setFlags(flags)
        item.setCheckState(Qt.CheckState.Checked if row.ticked else Qt.CheckState.Unchecked)
        return item

    def _common_cells(self, table, i: int, row: Row, locked: bool, columns: tuple[int, int, int, int]) -> None:
        tick, part, file, build = columns
        table.setItem(i, tick, self._tick_item(row, locked))
        label = self._text_item(row.label)
        label.setData(Qt.ItemDataRole.UserRole, row.key)  # the selection survives a redraw
        table.setItem(i, part, label)
        text, tooltip = file_text(row)
        file_item = self._text_item(text, tooltip)
        file_item.setBackground(QColor(current_theme()[FILE_TOKEN[row.state]]))
        table.setItem(i, file, file_item)
        table.setItem(i, build, self._text_item(build_text(row), self._build_tooltip(row)))

    def _fill_program_row(self, table, i: int, row: Row, locked: bool) -> None:
        self._common_cells(table, i, row, locked, (TICK, PART, FILE, BUILD))
        table.setItem(i, SOURCE, self._text_item(self._source_text(row)))
        offset = QTableWidgetItem(format_offset(row.offset))
        flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        if not locked:
            flags |= Qt.ItemFlag.ItemIsEditable
        offset.setFlags(flags)
        if row.offset_changed:
            colour = QColor(current_theme()["log_warn"])
            colour.setAlpha(OFFSET_ALPHA)
            offset.setBackground(colour)
            offset.setToolTip(f"Profile default {format_offset(row.default_offset)} \u00b7 double-click to reset")
        table.setItem(i, OFFSET, offset)
        button = QPushButton(CHOOSE_TEXT)
        button.setEnabled(not locked)
        if row.key.startswith("local:"):
            button.clicked.connect(partial(self._choose_local_file, "programs", int(row.key.split(":")[1])))
        else:
            button.clicked.connect(partial(self.open_source_dialog, row.key))
        table.setCellWidget(i, CHOOSE, button)

    def _fill_symbol_row(self, table, i: int, row: Row, locked: bool) -> None:
        self._common_cells(table, i, row, locked, (S_TICK, S_PART, S_FILE, S_BUILD))
        part = self.parts.get(row.key.removeprefix("sym:")) if row.key.startswith("sym:") else None
        table.setItem(i, S_FOLLOWS, self._text_item(part.label if part is not None else NO_SYMBOL))

    def _update_remove_buttons(self, *_args) -> None:
        locked = self.flash_active()
        for table, button, shown, prefix in (
            (self.ui.tableWidget_programFiles, self.ui.pushButton_removeProgram, self._shown_programs, "local:"),
            (self.ui.tableWidget_symbolFiles, self.ui.pushButton_removeSymbol, self._shown_symbols, "symlocal:"),
        ):
            row = self._selected_row(table, shown)
            button.setEnabled(not locked and row is not None and row.key.startswith(prefix))

    @staticmethod
    def _selected_row(table, shown: list[Row]) -> Row | None:
        model = table.selectionModel()
        rows = model.selectedRows() if model is not None else []
        if not rows or not 0 <= rows[0].row() < len(shown):
            return None
        return shown[rows[0].row()]

    # -- edits --------------------------------------------------------------------------
    def _on_program_item_changed(self, item: QTableWidgetItem) -> None:
        i = item.row()
        if self._closing or self.flash_active() or not 0 <= i < len(self._shown_programs):
            return
        row = self._shown_programs[i]
        if item.column() == TICK:
            self._set_ticked(row, "programs", item.checkState() == Qt.CheckState.Checked)
        elif item.column() == OFFSET:
            self._set_offset(row, item.text())
        self.schedule_part_rows()

    def _on_symbol_item_changed(self, item: QTableWidgetItem) -> None:
        i = item.row()
        if self._closing or self.flash_active() or not 0 <= i < len(self._shown_symbols):
            return
        if item.column() == S_TICK:
            self._set_ticked(self._shown_symbols[i], "symbols", item.checkState() == Qt.CheckState.Checked)
        self.schedule_part_rows()

    def _set_ticked(self, row: Row, kind: str, ticked: bool) -> None:
        if row.key.startswith(("local:", "symlocal:")):
            data = self._local_data()
            data[kind][int(row.key.split(":")[1])]["ticked"] = ticked
            self._save_local_data(data)
            return
        # The user's tick wins over winIDEA's lists still being read (rule 4: bump, then cancel).
        self._ticks_generation += 1
        self._workers.cancel(self._ticks_worker)
        self._ticks[row.key] = ticked
        self._save_ticks()

    def _set_offset(self, row: Row, text: str) -> None:
        try:
            value = parse_offset(text)
        except ValueError:
            log.warning("%s: %r is not a hexadecimal offset; kept %s.", row.label, text.strip(),
                        format_offset(row.offset) or "an empty offset")
            return
        if row.key.startswith("local:"):
            data = self._local_data()
            data["programs"][int(row.key.split(":")[1])]["offset"] = format_offset(value)
            self._save_local_data(data)
            return
        offsets = self.settings.part_offsets
        if value == row.default_offset:
            offsets.pop(self._part_key(row.key), None)
        else:
            offsets[self._part_key(row.key)] = format_offset(value)
        self._save_settings()

    def reset_offset(self, i: int, *_args) -> None:
        """Back to the profile's offset (double-click, or Reset to default)."""
        if self.flash_active() or not 0 <= i < len(self._shown_programs):
            return
        row = self._shown_programs[i]
        if not row.offset_changed:
            return
        self.settings.part_offsets.pop(self._part_key(row.key), None)
        self._save_settings()
        self.schedule_part_rows()

    def _on_program_double_clicked(self, i: int, col: int) -> None:
        if col == OFFSET:
            self.reset_offset(i)

    def offset_menu(self, i: int) -> QMenu | None:
        """The context menu of a changed offset; None when there is nothing to reset."""
        if self.flash_active() or not 0 <= i < len(self._shown_programs) or not self._shown_programs[i].offset_changed:
            return None
        menu = QMenu(self)
        menu.addAction("Reset to default").triggered.connect(partial(self.reset_offset, i))
        return menu

    def _on_program_context_menu(self, pos) -> None:
        table = self.ui.tableWidget_programFiles
        index = table.indexAt(pos)
        if not index.isValid() or index.column() != OFFSET:
            return
        menu = self.offset_menu(index.row())
        if menu is not None:
            menu.exec(table.viewport().mapToGlobal(pos))
            menu.deleteLater()

    # -- local files --------------------------------------------------------------------
    def _ask_file(self, kind: str) -> str:
        title = "Add local program file" if kind == "programs" else "Add local symbol file"
        path, _filter = QFileDialog.getOpenFileName(self, title, "", PROGRAM_FILTER if kind == "programs" else SYMBOL_FILTER)
        return path

    def _add_local(self, kind: str) -> None:
        if self.flash_active() or self.profile is None:
            return
        path = self._ask_file(kind)
        if not path:
            return
        data = self._local_data()
        entry = {"path": path, "ticked": True}
        if kind == "programs":
            entry["offset"] = ""
        data[kind].append(entry)
        self._save_local_data(data)
        log.info("Local file added: %s", path)
        self.rebuild_part_rows()

    def add_local_program(self, *_args) -> None:
        self._add_local("programs")

    def add_local_symbol(self, *_args) -> None:
        self._add_local("symbols")

    def _choose_local_file(self, kind: str, n: int, *_args) -> None:
        if self.flash_active():
            return
        path = self._ask_file(kind)
        data = self._local_data()
        if not path or not 0 <= n < len(data[kind]):
            return
        data[kind][n]["path"] = path
        self._save_local_data(data)
        self.rebuild_part_rows()

    def _remove_local(self, kind: str, table, shown: list[Row], prefix: str) -> None:
        row = self._selected_row(table, shown)
        if self.flash_active() or row is None or not row.key.startswith(prefix):
            return
        data = self._local_data()
        n = int(row.key.split(":")[1])
        if 0 <= n < len(data[kind]):
            removed = data[kind].pop(n)
            self._save_local_data(data)
            log.info("Local file removed: %s", removed["path"])
        self.rebuild_part_rows()

    def remove_local_program(self, *_args) -> None:
        self._remove_local("programs", self.ui.tableWidget_programFiles, self._shown_programs, "local:")

    def remove_local_symbol(self, *_args) -> None:
        self._remove_local("symbols", self.ui.tableWidget_symbolFiles, self._shown_symbols, "symlocal:")

    # -- what Flash and Load write ------------------------------------------------------
    def rows_block_reason(self) -> str:
        if self.profile is None:
            return "Select a profile."
        return block_reason(self.program_rows(), self.symbol_rows())

    def file_list(self) -> FileList:
        """The lists WFlash writes into winIDEA; MappingError when rows_block_reason() is not empty."""
        return build_file_list(self.program_rows(), self.symbol_rows())

    def winidea_note(self) -> str:
        """" · not loaded into winIDEA yet" when the table differs from what WFlash wrote last
        into the selected workspace (for the Step line); "" when it matches or cannot be built."""
        workspace = self._workspace()
        if not workspace or self.rows_block_reason():
            return ""
        try:
            files = self.file_list()
        except WFlashError:
            return ""
        written = BackupStore(self.settings.resolved_cache_dir() / "winidea_backups").last_written(workspace)
        try:
            same = written is not None and file_list_of(written) == files
        except (KeyError, ValueError):
            same = False
        return "" if same else NOT_LOADED_NOTE

    # -- first ticks from winIDEA ---------------------------------------------------------
    def _start_first_ticks(self, key: str) -> None:
        instance = self.selected_instance()
        if (instance is None or self.adapter is None or self._closing or self.flash_active()
                or self._workers.has_running("tools-")):
            log.info("Ticks not read from winIDEA now; FFI and CAL stay ticked.")
            return
        self._ticks_worker = self._workers.start(
            "tools-ticks", partial(_read_lists, self.adapter, instance["instance_id"], self.profile.symbol_app),
            on_succeeded=self._on_first_ticks, on_failed=self._on_first_ticks_failed,
            on_finished=self._on_first_ticks_finished,
        )
        self._ticks_starts[self._ticks_worker] = (self._ticks_generation, key)

    def _first_ticks_start(self, worker: str) -> tuple[int, str] | None:
        start = self._ticks_starts.pop(worker, None)
        if self._closing or start is None or start[0] != self._ticks_generation:
            return None
        return start

    def _on_first_ticks(self, worker: str, lists) -> None:
        start = self._first_ticks_start(worker)
        if start is None or self.profile is None:
            return
        downloads, symbols = lists
        self._ticks = ticks_from_lists(self.profile, downloads, symbols)
        self._save_ticks(start[1])
        log.info("Ticks taken from winIDEA: %s",
                 ", ".join(key for key, on in self._ticks.items() if on) or "none")
        self.rebuild_part_rows()

    def _on_first_ticks_failed(self, worker: str, exc: BaseException) -> None:
        if self._first_ticks_start(worker) is None:
            return
        log.warning("Cannot read the ticks from winIDEA (%s); FFI and CAL stay ticked.", error_text(exc))

    def _on_first_ticks_finished(self, worker: str) -> None:
        self._ticks_starts.pop(worker, None)
        if not self._closing:
            self._update_flash_controls()  # Flash waits for "tools-" workers
