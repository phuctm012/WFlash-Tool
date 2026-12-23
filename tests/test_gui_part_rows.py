"""PartRowsMixin: the Program Files and Symbol Files tables of the Flash tab (spec 2026-12-21, 3.1).

Ruling R7: the window under test is HostWindow + PartRowsMixin + the generated Ui_MainWindow;
MainWindow is composed in Task 13. `open_source_dialog` (Task 12) is stubbed here.
"""
import copy
import json
import logging
import threading
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor

from tests.gui_stubs import GITLAB_URL, PROJECT, FakeGitLabSession, HostWindow, SessionClientFactory
from wflash.core.backups import BackupStore
from wflash.core.fake_adapter import DOWNLOAD_DEFAULTS, INSTANCE_ID, SYMBOL_DEFAULTS, FakeWinIDEAAdapter
from wflash.core.file_list import State
from wflash.core.profile import load_profile
from wflash.core.winidea_adapter import DOWNLOADS, symbols_of
from wflash.core.winidea_files import download_items, symbol_items
from wflash.gui import part_rows
from wflash.gui.part_rows import BUILD, CHOOSE, FILE, OFFSET, PART, SOURCE, TICK, PartRowsMixin
from wflash.gui.theme import current_theme

pytestmark = pytest.mark.gui

ROOT = Path(__file__).resolve().parents[1]
PROFILE_FILE = "suz05.yaml"
URL = f"{GITLAB_URL}/group"
CAL_NAME = "RAD_SUZ05_CAL_T008_X.sre"


class RowsWindow(PartRowsMixin, HostWindow):
    def __init__(self, tmp, adapter, session):
        super().__init__(tmp, adapter=adapter, client_factory=SessionClientFactory(session))
        self.sources_opened: list[str] = []
        self._init_part_rows()

    def open_source_dialog(self, key: str, *_args) -> None:  # Task 12
        self.sources_opened.append(key)


def fake_lists(downloads=(), symbols=()):
    return {
        DOWNLOADS: [{**DOWNLOAD_DEFAULTS, "Path": p, "Enabled": "true" if on else "false"} for p, on in downloads],
        symbols_of("App_M7"): [{**SYMBOL_DEFAULTS, "Path": p, "Load": "true" if on else "false"} for p, on in symbols],
    }


@pytest.fixture
def env(tmp_path):
    profiles = tmp_path / "profiles"
    profiles.mkdir()
    text = (ROOT / "profiles" / PROFILE_FILE).read_text(encoding="utf-8")
    (profiles / PROFILE_FILE).write_text(text.replace("SUZ05_APP_Application_Software-Impl", PROJECT), encoding="utf-8")
    workspace = tmp_path / "ws" / "SAF85xx.xjrf"
    workspace.parent.mkdir()
    workspace.write_text("<xml/>")
    (workspace.parent / CAL_NAME).write_text("S0")
    return {"tmp": tmp_path, "profiles": profiles, "workspace": workspace, "settings": None}


def open_window(qtbot, env, *, ticks=None, lists=None, adapter=None, settings=None, workspace=None):
    """A window with the profile selected and one winIDEA instance; `ticks` pre-saves the ticks
    of the workspace, so no first-ticks worker runs."""
    workspace = workspace or env["workspace"]
    adapter = adapter or FakeWinIDEAAdapter(workspace=str(workspace), lists=lists or fake_lists())
    window = RowsWindow(env["tmp"], adapter, FakeGitLabSession())
    qtbot.addWidget(window)
    if settings is not None:
        window.settings = settings
    else:
        window.settings.profiles_dir = str(env["profiles"])
        window.settings.last_profile = PROFILE_FILE
        window.settings.gitlab_urls = {PROFILE_FILE: URL}
    if ticks is not None:
        window.settings.part_ticks[f"{PROFILE_FILE}#{workspace}"] = json.dumps(ticks)
    window.ui.comboBox_instance.blockSignals(True)
    window.ui.comboBox_instance.addItem(workspace.name, {"instance_id": INSTANCE_ID, "workspace": str(workspace),
                                                         "tcp_port": 5313})
    window.ui.comboBox_instance.blockSignals(False)
    window.profile = load_profile(env["profiles"] / PROFILE_FILE)
    window.configure_part_rows()
    return window


def restart(qtbot, env, window, **kwargs):
    settings = copy.deepcopy(window.settings)
    window.close()
    return open_window(qtbot, env, settings=settings, **kwargs)


def cell(window, row, column, table="program"):
    widget = window.ui.tableWidget_programFiles if table == "program" else window.ui.tableWidget_symbolFiles
    return widget.item(row, column)


def column(window, col, table="program"):
    widget = window.ui.tableWidget_programFiles if table == "program" else window.ui.tableWidget_symbolFiles
    return [widget.item(r, col).text() for r in range(widget.rowCount())]


def set_tick(window, row, on, table="program"):
    cell(window, row, TICK, table).setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)


def wait_rows(qtbot):
    qtbot.wait(20)  # edits redraw the tables on the next event-loop turn


def add_local(window, monkeypatch, path, table="program"):
    monkeypatch.setattr(part_rows.QFileDialog, "getOpenFileName", lambda *a, **k: (str(path), ""))
    button = window.ui.pushButton_addLocalProgram if table == "program" else window.ui.pushButton_addLocalSymbol
    button.click()


def test_gui_rows_parts_in_profile_order(qtbot, env):
    window = open_window(qtbot, env, ticks={})
    assert [r.label for r in window.program_rows()] == ["FFI", "CAL", "BM", "FBL", "HPS"]
    assert column(window, PART) == ["FFI", "CAL", "BM", "FBL", "HPS"]
    assert column(window, SOURCE) == ["Not set", "Workspace", "Not set", "Not set", "Not set"]
    assert column(window, PART, "symbol") == ["App", "BM", "FBL", "HPS"]
    assert window.ui.tableWidget_symbolFiles.item(0, 2).text() == "FFI"  # Follows
    assert window.ui.tableWidget_programFiles.cellWidget(0, CHOOSE).text() == "Choose\u2026"


def test_gui_rows_not_set_part_cannot_be_ticked(qtbot, env):
    window = open_window(qtbot, env, ticks={"ffi": True, "sym:ffi": True})
    tick = cell(window, 0, TICK)
    assert not tick.flags() & Qt.ItemFlag.ItemIsEnabled
    assert tick.checkState() == Qt.CheckState.Unchecked
    assert cell(window, 0, BUILD).text() == "\u2014"
    # Ruling R6: the symbol row of a part without a source is "—".
    symbol = window.symbol_rows()[0]
    assert symbol.state is State.NOT_SET and symbol.problem == "\u2014"
    assert cell(window, 0, BUILD, "symbol").text() == "\u2014"
    assert not cell(window, 0, TICK, "symbol").flags() & Qt.ItemFlag.ItemIsEnabled


def test_gui_rows_local_part_shows_file_name_and_full_path(qtbot, env, tmp_path):
    local = tmp_path / "mine.bin"
    local.write_bytes(b"x")
    window = open_window(qtbot, env, ticks={})
    window.parts["fbl"].set_local_source(str(local))
    assert cell(window, 3, SOURCE).text() == "Local"
    assert cell(window, 3, FILE).text() == "mine.bin" and cell(window, 3, FILE).toolTip() == str(local)
    assert cell(window, 3, TICK).flags() & Qt.ItemFlag.ItemIsEnabled
    assert cell(window, 3, OFFSET).text() == "0xF1000"
    assert window.symbol_rows()[2].state is State.NOT_SET  # R6: nothing follows a Local part


def test_gui_rows_choose_opens_the_source_dialog_of_the_part(qtbot, env):
    window = open_window(qtbot, env, ticks={})
    window.ui.tableWidget_programFiles.cellWidget(1, CHOOSE).click()
    window.ui.tableWidget_programFiles.cellWidget(4, CHOOSE).click()
    assert window.sources_opened == ["cal", "hps"]


def test_gui_rows_offset_edit_turns_orange_and_resets(qtbot, env, caplog):
    window = open_window(qtbot, env, ticks={})
    cell(window, 0, OFFSET).setText("1000")
    wait_rows(qtbot)
    assert window.settings.part_offsets[f"{PROFILE_FILE}#ffi"] == "0x1000"
    item = cell(window, 0, OFFSET)
    assert item.text() == "0x1000"
    assert item.toolTip() == "Profile default 0x0 \u00b7 double-click to reset"
    expected = QColor(current_theme()["log_warn"])
    assert item.background().color().rgb() == expected.rgb() and item.background().color().alpha() < 255
    assert window.program_rows()[0].offset == 0x1000
    # double-click resets
    window.ui.tableWidget_programFiles.cellDoubleClicked.emit(0, OFFSET)
    wait_rows(qtbot)
    assert f"{PROFILE_FILE}#ffi" not in window.settings.part_offsets
    assert cell(window, 0, OFFSET).text() == "0x0" and cell(window, 0, OFFSET).toolTip() == ""
    # context menu resets
    cell(window, 3, OFFSET).setText("0x2000")
    wait_rows(qtbot)
    assert cell(window, 3, OFFSET).toolTip() == "Profile default 0xF1000 \u00b7 double-click to reset"
    assert window.offset_menu(0) is None  # FFI is at its default again
    menu = window.offset_menu(3)
    assert [a.text() for a in menu.actions()] == ["Reset to default"]
    menu.actions()[0].trigger()
    wait_rows(qtbot)
    assert cell(window, 3, OFFSET).text() == "0xF1000"
    # an invalid value puts the previous one back and warns
    with caplog.at_level(logging.WARNING):
        cell(window, 3, OFFSET).setText("zz")
        wait_rows(qtbot)
    assert cell(window, 3, OFFSET).text() == "0xF1000"
    assert f"{PROFILE_FILE}#fbl" not in window.settings.part_offsets
    assert any("zz" in r.getMessage() for r in caplog.records if r.levelno == logging.WARNING)


def test_gui_rows_bin_with_empty_offset_blocks_flash(qtbot, env, tmp_path):
    local = tmp_path / "fbl.bin"
    local.write_bytes(b"x")
    window = open_window(qtbot, env, ticks={"cal": True, "fbl": True})
    window.parts["fbl"].set_local_source(str(local))
    assert window.rows_block_reason() == ""
    assert not window.ui.label_flashBlocked.isVisibleTo(window)
    cell(window, 3, OFFSET).setText("")
    wait_rows(qtbot)
    assert window.settings.part_offsets[f"{PROFILE_FILE}#fbl"] == ""
    assert cell(window, 3, OFFSET).text() == ""
    assert window.rows_block_reason() == "FBL: a .bin file needs an offset."
    assert window.ui.label_flashBlocked.text() == "FBL: a .bin file needs an offset."
    assert window.ui.label_flashBlocked.isVisibleTo(window)


def test_gui_rows_ticks_are_saved_and_build_the_file_list(qtbot, env, tmp_path):
    local = tmp_path / "hps.cara"
    local.write_bytes(b"x")
    window = open_window(qtbot, env, ticks={"cal": True})
    window.parts["hps"].set_local_source(str(local))
    set_tick(window, 4, True)
    wait_rows(qtbot)
    saved = json.loads(window.settings.part_ticks[f"{PROFILE_FILE}#{env['workspace']}"])
    assert saved["hps"] is True and saved["cal"] is True
    files = window.file_list()
    assert [(Path(d.path).name, d.enabled, d.offset) for d in files.downloads] == [
        (CAL_NAME, True, 0), ("hps.cara", True, 0x682000)]
    assert files.symbols == ()


def test_gui_rows_local_files_keep_their_order_and_survive_a_restart(qtbot, env, tmp_path, monkeypatch):
    a, b, elf = tmp_path / "a.s3", tmp_path / "b.bin", tmp_path / "x.elf"
    for path in (a, b, elf):
        path.write_bytes(b"x")
    window = open_window(qtbot, env, ticks={})
    add_local(window, monkeypatch, a)
    add_local(window, monkeypatch, b)
    add_local(window, monkeypatch, elf, "symbol")
    assert column(window, FILE)[5:] == ["a.s3", "b.bin"]
    assert column(window, PART)[5:] == ["Local", "Local"]
    assert column(window, FILE, "symbol")[4:] == ["x.elf"]
    table = window.ui.tableWidget_programFiles
    table.selectRow(0)
    assert not window.ui.pushButton_removeProgram.isEnabled()  # parts cannot be removed
    table.selectRow(5)
    assert window.ui.pushButton_removeProgram.isEnabled()
    window.ui.pushButton_removeProgram.click()
    assert column(window, FILE)[5:] == ["b.bin"]
    second = restart(qtbot, env, window, ticks=None)
    assert column(second, FILE)[5:] == ["b.bin"]
    assert column(second, FILE, "symbol")[4:] == ["x.elf"]
    assert second.program_rows()[5].ticked and second.program_rows()[5].offset is None


def test_gui_rows_local_offset_is_saved_without_default(qtbot, env, tmp_path, monkeypatch):
    b = tmp_path / "b.bin"
    b.write_bytes(b"x")
    window = open_window(qtbot, env, ticks={"cal": True})
    add_local(window, monkeypatch, b)
    assert window.rows_block_reason() == "Local: a .bin file needs an offset."
    cell(window, 5, OFFSET).setText("0x100")
    wait_rows(qtbot)
    assert window.rows_block_reason() == ""
    data = json.loads(window.settings.local_files[PROFILE_FILE])
    assert data["programs"] == [{"path": str(b), "ticked": True, "offset": "0x100"}]
    assert cell(window, 5, OFFSET).toolTip() == ""  # no profile default: never orange


def test_gui_rows_choose_on_a_local_row_replaces_its_file(qtbot, env, tmp_path, monkeypatch):
    a, c = tmp_path / "a.s3", tmp_path / "c.s3"
    a.write_bytes(b"x")
    c.write_bytes(b"y")
    window = open_window(qtbot, env, ticks={})
    add_local(window, monkeypatch, a)
    monkeypatch.setattr(part_rows.QFileDialog, "getOpenFileName", lambda *a, **k: (str(c), ""))
    window.ui.tableWidget_programFiles.cellWidget(5, CHOOSE).click()
    assert column(window, FILE)[5:] == ["c.s3"]
    assert window.sources_opened == []


def test_gui_rows_deleted_local_file_shows_not_found_after_activation(qtbot, env, tmp_path, monkeypatch):
    a = tmp_path / "a.s3"
    a.write_bytes(b"x")
    window = open_window(qtbot, env, ticks={"cal": True})
    add_local(window, monkeypatch, a)
    assert window.rows_block_reason() == ""
    a.unlink()
    window.part_rows_window_activated()
    assert cell(window, 5, BUILD).text() == "\u2717 not found"
    assert cell(window, 5, BUILD).toolTip() == f"File not found: {a}"
    assert window.rows_block_reason() == f"Local: File not found: {a}"
    assert window.ui.label_flashBlocked.isVisibleTo(window)


def test_gui_rows_cal_next_to_workspace(qtbot, env):
    window = open_window(qtbot, env, ticks={"cal": True})
    cal = window.program_rows()[1]
    assert cal.state is State.READY and cal.path == env["workspace"].parent / CAL_NAME
    assert cell(window, 1, BUILD).text() == "\u2014"  # no build for a file next to the workspace
    (env["workspace"].parent / "RAD_SUZ05_CAL_T008_Y.sre").write_text("S1")
    window.rebuild_part_rows()
    cal = window.program_rows()[1]
    assert cal.state is State.FAILED and cal.problem == "2 CAL files next to the workspace; choose Local."
    assert cell(window, 1, BUILD).text() == "\u2717 \u2026"
    assert cell(window, 1, BUILD).toolTip() == cal.problem
    for path in env["workspace"].parent.glob("*.sre"):
        path.unlink()
    window.rebuild_part_rows()
    cal = window.program_rows()[1]
    assert cal.state is State.FAILED and cal.problem == "No CAL file next to the workspace."
    assert window.rows_block_reason() == "CAL: No CAL file next to the workspace."


def test_gui_rows_cal_local(qtbot, env, tmp_path):
    mine = tmp_path / "my_cal.sre"
    mine.write_text("S")
    window = open_window(qtbot, env, ticks={"cal": True})
    window.settings.part_modes[f"{PROFILE_FILE}#cal"] = "local"
    window.settings.part_local[f"{PROFILE_FILE}#cal"] = str(mine)
    window.rebuild_part_rows()
    assert cell(window, 1, SOURCE).text() == "Local"
    assert window.program_rows()[1].path == mine and window.program_rows()[1].state is State.READY


def test_gui_rows_first_ticks_come_from_winidea(qtbot, env):
    lists = fake_lists(
        downloads=[(r"D:\build\RAD_SUZ05_FFI.s3", True), (r"D:\x\RADAR_SUZ05_GEN7_FBL.BIN", True),
                   (r"D:\x\Radar_Platform_Gen7_Hps_SUZ05.cara", False)],
        symbols=[(r"D:\build\Radar_SUZ05_Gen7.elf", True), (r"D:\x\Radar_SUZ05_Gen7_BM.elf", False)],
    )
    window = open_window(qtbot, env, lists=lists)
    key = f"{PROFILE_FILE}#{env['workspace']}"
    qtbot.waitUntil(lambda: key in window.settings.part_ticks, timeout=5000)
    ticks = json.loads(window.settings.part_ticks[key])
    assert ticks == {"ffi": True, "sym:ffi": True, "cal": False, "bm": False, "sym:bm": False,
                     "fbl": True, "sym:fbl": False, "hps": False, "sym:hps": False}
    assert window._ticks == ticks
    assert window.adapter.connected_to is None  # disconnected again
    assert not window._workers.has_running("tools-")


def test_gui_rows_first_ticks_failure_keeps_the_defaults(qtbot, env, caplog):
    adapter = FakeWinIDEAAdapter(workspace=str(env["workspace"]), lists=fake_lists(), fail_on=["connect"])
    with caplog.at_level(logging.WARNING):
        window = open_window(qtbot, env, adapter=adapter)
        qtbot.waitUntil(lambda: not window._workers.has_running("tools-"), timeout=5000)
        qtbot.wait(20)
    assert window._ticks == {"ffi": True, "sym:ffi": True, "cal": True}
    assert f"{PROFILE_FILE}#{env['workspace']}" not in window.settings.part_ticks
    assert any("winIDEA" in r.getMessage() for r in caplog.records if r.levelno == logging.WARNING)
    assert window.program_rows()[1].ticked  # CAL on


def test_gui_rows_ticks_per_workspace_survive_a_restart(qtbot, env, tmp_path):
    window = open_window(qtbot, env, ticks={"cal": True})
    set_tick(window, 1, False)
    wait_rows(qtbot)
    other = tmp_path / "ws2" / "Other.xjrf"
    other.parent.mkdir()
    other.write_text("x")
    window.settings.part_ticks[f"{PROFILE_FILE}#{other}"] = json.dumps({"cal": True})
    second = restart(qtbot, env, window)
    assert not second.program_rows()[1].ticked
    third = restart(qtbot, env, second, workspace=other)
    assert third._ticks == {"cal": True}


def test_gui_rows_note_when_the_table_is_not_in_winidea(qtbot, env):
    window = open_window(qtbot, env, ticks={"cal": True})
    assert window.winidea_note() == " \u00b7 not loaded into winIDEA yet"
    files = window.file_list()
    store = BackupStore(window.settings.resolved_cache_dir() / "winidea_backups")
    store.record_written(str(env["workspace"]), {"symbol_app": "App_M7", "downloads": download_items(files.downloads),
                                                 "symbols": symbol_items(files.symbols)})
    assert window.winidea_note() == ""
    set_tick(window, 1, False)
    wait_rows(qtbot)
    assert window.winidea_note() == ""  # blocked: the block reason says why instead


def test_gui_rows_profile_change_aborts_old_parts(qtbot, env, tmp_path):
    window = open_window(qtbot, env, ticks={})
    old = window.parts["ffi"]
    window.configure_part_rows()
    assert window.parts["ffi"] is not old
    assert old.parent() is window  # kept until the window closes
    assert set(window.parts) == {"ffi", "bm", "fbl", "hps"}


def test_gui_rows_thread_close_during_first_ticks_drops_the_result(qtbot, env):
    adapter = FakeWinIDEAAdapter(workspace=str(env["workspace"]), lists=fake_lists(downloads=[("RAD_SUZ05_FFI.s3", True)]))
    gate = threading.Event()
    read = adapter.read_list

    def slow_read(which):
        gate.wait(5)
        return read(which)

    adapter.read_list = slow_read
    window = open_window(qtbot, env, adapter=adapter)
    assert window._workers.has_running("tools-ticks")
    window._closing = True
    gate.set()
    qtbot.waitUntil(lambda: not window._workers.has_running("tools-"), timeout=5000)
    qtbot.wait(20)
    assert f"{PROFILE_FILE}#{env['workspace']}" not in window.settings.part_ticks


def test_gui_rows_thread_instance_change_during_first_ticks_drops_the_result(qtbot, env, tmp_path):
    adapter = FakeWinIDEAAdapter(workspace=str(env["workspace"]), lists=fake_lists(downloads=[("RAD_SUZ05_FFI.s3", True)]))
    gate = threading.Event()
    read = adapter.read_list

    def slow_read(which):
        gate.wait(5)
        return read(which)

    adapter.read_list = slow_read
    window = open_window(qtbot, env, adapter=adapter)
    set_tick(window, 1, False)  # the user's tick wins over the lists still being read
    wait_rows(qtbot)
    gate.set()
    qtbot.waitUntil(lambda: not window._workers.has_running("tools-"), timeout=5000)
    qtbot.wait(20)
    assert json.loads(window.settings.part_ticks[f"{PROFILE_FILE}#{env['workspace']}"]) == {
        "ffi": True, "sym:ffi": True, "cal": False}


def test_gui_rows_locked_while_flashing(qtbot, env):
    window = open_window(qtbot, env, ticks={"cal": True})
    window.flashing = True
    window.rebuild_part_rows()
    assert not window.ui.tableWidget_programFiles.cellWidget(0, CHOOSE).isEnabled()
    assert not window.ui.pushButton_addLocalProgram.isEnabled()
    assert not cell(window, 1, TICK).flags() & Qt.ItemFlag.ItemIsUserCheckable
    assert not cell(window, 1, OFFSET).flags() & Qt.ItemFlag.ItemIsEditable


# -- polish of 2026-12-23: File cell colour and text, no icons but \u2713 and \u2717, Choose… width ----------
def file_colour(window, row, table="program"):
    return cell(window, row, FILE if table == "program" else 3, table).background().color().name()


def test_gui_rows_file_cell_colour_follows_the_state(qtbot, env, tmp_path, monkeypatch):
    gone = tmp_path / "gone.s3"
    gone.write_bytes(b"x")
    window = open_window(qtbot, env, ticks={"cal": True})
    add_local(window, monkeypatch, gone)
    gone.unlink()
    window.part_rows_window_activated()
    theme = current_theme()
    assert file_colour(window, 1) == theme["file_ok"]  # CAL next to the workspace
    assert file_colour(window, 0) == theme["file_none"] and cell(window, 0, FILE).text() == "\u2014"  # FFI not set
    assert file_colour(window, 5) == theme["file_bad"]
    assert cell(window, 5, FILE).text() == "gone.s3" and cell(window, 5, FILE).toolTip() == f"File not found: {gone}"


def test_gui_rows_failed_row_says_why_in_the_file_cell(qtbot, env):
    (env["workspace"].parent / "RAD_SUZ05_CAL_T008_Y.sre").write_text("S1")
    window = open_window(qtbot, env, ticks={"cal": True})
    assert cell(window, 1, FILE).text() == "2 CAL files next to the workspace; choose Local."
    assert file_colour(window, 1) == current_theme()["file_bad"]


def test_gui_rows_loading_row_shows_its_download_and_the_commit_without_icons(qtbot, env, tmp_path):
    from wflash.core.file_list import Row
    loading = Row("bm", "BM", None, False, State.LOADING, commit="bf968420", problem="Downloading build artifact (bf968420)\u2026 42 %")
    waiting = Row("fbl", "FBL", None, False, State.WAITING, commit="7b6a743f", problem="Waiting for pipeline: build is running\u2026")
    assert part_rows.build_text(loading) == "bf968420" and part_rows.build_text(waiting) == "7b6a743f"
    assert part_rows.file_text(loading)[0] == loading.problem and part_rows.file_text(waiting)[0] == waiting.problem
    for state in State:
        text = part_rows.build_text(Row("x", "X", tmp_path / "f.bin", False, state, commit="abc"))
        assert "\u23f3" not in text and "\u2b07" not in text

    window = open_window(qtbot, env, ticks={})
    part = window.parts["ffi"]
    part._on_progress(42, "Downloading build artifact (bf968420)")
    assert part.loading_text() == "Downloading build artifact (bf968420)\u2026 42 %"
    part._on_progress(None, "Downloading build artifact (bf968420)")
    assert part.loading_text() == "Downloading build artifact (bf968420)\u2026"


def test_gui_rows_refresh_loading_cells_changes_only_loading_rows(qtbot, env, monkeypatch):
    window = open_window(qtbot, env, ticks={})
    part = window.parts["ffi"]
    monkeypatch.setattr(part, "source", "manual")
    monkeypatch.setattr(part, "loading", lambda: True)
    window.rebuild_part_rows()
    assert window._shown_programs[0].state is State.LOADING
    assert file_colour(window, 0) == current_theme()["file_wait"]
    redraws = []
    monkeypatch.setattr(window, "schedule_part_rows", lambda: redraws.append(1))
    part._on_progress(7, "Downloading build artifact (26c454e7)")
    window.refresh_loading_cells()
    assert cell(window, 0, FILE).text() == "Downloading build artifact (26c454e7)\u2026 7 %"
    assert cell(window, 1, FILE).text() == CAL_NAME  # CAL untouched
    assert redraws == []  # no itemChanged round trip


def test_gui_rows_choose_column_fits_its_button(qtbot, env):
    window = open_window(qtbot, env, ticks={})
    table = window.ui.tableWidget_programFiles
    button = table.cellWidget(0, CHOOSE)
    button.ensurePolished()
    assert table.columnWidth(CHOOSE) >= button.sizeHint().width()
    assert table.textElideMode() == Qt.TextElideMode.ElideMiddle


def test_gui_rows_choose_column_has_room_for_its_text(qtbot, env):
    from PySide6.QtGui import QFontMetrics
    from wflash.gui.part_rows import CHOOSE_INSET_X, CHOOSE_PADDING_X

    window = open_window(qtbot, env, ticks={})
    table = window.ui.tableWidget_programFiles
    button = table.cellWidget(0, CHOOSE)
    text = QFontMetrics(button.font()).horizontalAdvance(button.text())
    assert table.columnWidth(CHOOSE) >= text + 2 * (CHOOSE_PADDING_X + CHOOSE_INSET_X)
    table.setColumnWidth(CHOOSE, 20)  # as if measured before the fonts were final
    window.refit_choose_column()
    qtbot.waitUntil(lambda: table.columnWidth(CHOOSE) > 20, timeout=2000)
