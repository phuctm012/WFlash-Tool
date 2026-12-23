"""Flash and Load to winIDEA from the part rows (spec 2026-12-21, 4.2 and 4.4), on MainWindow.

The example profile has two parts: FFI from a local file and CAL next to the workspace, both
ticked (tests/gui_stubs.parts_settings). Nothing is rolled back: a failure leaves winIDEA with
the list WFlash wrote, and the error's hint says so (KEPT_HINT).
"""
import csv
import logging
import threading
from types import SimpleNamespace

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMessageBox

from tests.gui_stubs import (
    CAL_FILE,
    FFI_FILE,
    GITLAB_URL,
    TOKEN,
    FakeGitLabSession,
    SessionClientFactory,
    parts_settings,
    parts_workspace,
    patch_keyring,
    winidea_file_list,
)
from wflash.core.errors import CancelledError
from wflash.core.fake_adapter import FakeWinIDEAAdapter
from wflash.core.file_list import DownloadRow, FileList
from wflash.core.flash_history import history_path
from wflash.core.flash_workflow import KEPT_HINT, Step
from wflash.core.progress import IDLE_TEXT
from wflash.gui.flash_mixin import LOADED_TEXT, program_bytes, safe_list_instances
from wflash.gui.main_window import MainWindow
from wflash.gui.part_rows import NOT_LOADED_NOTE

pytestmark = pytest.mark.gui


@pytest.fixture
def env(qtbot, tmp_path, monkeypatch):
    shown = []
    monkeypatch.setattr(QMessageBox, "critical", lambda parent, title, text: shown.append((title, text)))
    monkeypatch.setenv("WFLASH_HISTORY_FILE", str(tmp_path / "history.csv"))
    patch_keyring(monkeypatch, {GITLAB_URL: TOKEN})
    workspace = parts_workspace(tmp_path)
    env = SimpleNamespace(shown=shown, tmp=tmp_path, workspace=workspace)

    def make(adapter=None, wait_ready=True, **kwargs):
        adapter = adapter or FakeWinIDEAAdapter(workspace=str(workspace), **kwargs)
        window = MainWindow(parts_settings(tmp_path, workspace), adapter,
                            client_factory=SessionClientFactory(FakeGitLabSession()),
                            settings_path=tmp_path / "settings.json")
        qtbot.addWidget(window)
        if wait_ready:
            qtbot.waitUntil(lambda: window.ui.comboBox_instance.count() == 1, timeout=3000)
            qtbot.waitUntil(window.ui.pushButton_flash.isEnabled, timeout=3000)
        env.window, env.adapter = window, adapter
        return window

    env.make = make
    return env


def wait_idle(w, qtbot):
    qtbot.waitUntil(lambda: not w.flash_active() and w.ui.pushButton_flash.isEnabled(), timeout=10000)


def wait_working(w, qtbot):
    qtbot.waitUntil(lambda: w.current_step() in (Step.DOWNLOAD.value, Step.PROGRAM.value), timeout=3000)


def history_rows():
    path = history_path()
    if not path.exists():
        return []
    with path.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def test_gui_instance_combo_holds_a_dict(env):
    w = env.make(download_seconds=0.1)
    data = w.ui.comboBox_instance.currentData()
    assert data == {"instance_id": "fake-1", "workspace": str(env.workspace), "tcp_port": 5313}
    assert w.selected_instance()["instance_id"] == "fake-1"


def test_gui_no_instance_keeps_flash_and_load_disabled(env, qtbot):
    w = env.make(fail_on={"list_instances"}, wait_ready=False)
    qtbot.waitUntil(lambda: not w._workers.running_keys(), timeout=3000)
    assert w.ui.comboBox_instance.count() == 0
    assert not w.ui.pushButton_flash.isEnabled() and not w.ui.pushButton_loadWinidea.isEnabled()


def test_gui_list_instances_failure_returns_empty_list():
    class Broken(FakeWinIDEAAdapter):
        def list_instances(self):
            raise OSError("isystem.connect not loadable")

    assert safe_list_instances(Broken()) == []


def test_gui_flash_writes_the_table_into_winidea_and_programs(env, qtbot):
    w = env.make(download_seconds=0.2)
    assert w.ui.label_flashStats.text() == IDLE_TEXT and w.current_step() == "Idle"
    assert w.ui.pushButton_loadWinidea.isEnabled()
    qtbot.mouseClick(w.ui.pushButton_flash, Qt.MouseButton.LeftButton)
    assert w.flash_active()
    # The same button is now a red Cancel; Load cannot start next to it.
    assert w.ui.pushButton_flash.isEnabled() and w.ui.pushButton_flash.text() == "Cancel"
    assert w.ui.pushButton_flash.property("state") == "flashing"
    assert not w.ui.pushButton_loadWinidea.isEnabled()
    assert not w.ui.tableWidget_programFiles.isEnabled() and not w.ui.pushButton_exportBundle.isEnabled()
    assert not w.ui.groupBox_profile.isEnabled() and not w.ui.action_restoreFiles.isEnabled()
    qtbot.waitUntil(lambda: w.current_step() == Step.DONE.value, timeout=5000)
    wait_idle(w, qtbot)
    assert winidea_file_list(env.adapter) == w.file_list()
    assert [row.path for row in w.file_list().downloads] == [
        str(env.tmp / "local" / FFI_FILE), str(env.workspace.parent / CAL_FILE)]
    assert env.adapter.calls.count("download") == 1
    assert env.adapter.target_state == "halted"
    assert w.ui.progressBar_flash.value() == 100 and w.ui.progressBar_flash.property("state") == "done"
    assert w.ui.label_flashStats.text().startswith("100% | Time: ")
    assert w.ui.pushButton_flash.text() == "Flash" and w.ui.pushButton_flash.property("state") == "idle"
    assert w.ui.label_step.text() == "Step: Done"  # winIDEA holds the table: no "not loaded" note
    assert env.shown == []
    assert w.ui.pushButton_loadWinidea.isEnabled()


def test_gui_flash_history_row_names_each_part(env, qtbot):
    w = env.make(download_seconds=0.05)
    w.start_flash()
    wait_idle(w, qtbot)
    row = history_rows()[-1]
    assert row["result"] == "Done" and row["profile"] == "SAF85xx_Radar"
    assert row["app"] == f"FFI: Local {FFI_FILE}" and row["app_mode"] == "Local"
    assert row["cal"] == f"CAL: Workspace {CAL_FILE}"


def test_gui_flash_fills_the_debug_bundle_source(env, qtbot):
    w = env.make(download_seconds=0.05)
    w.start_flash()
    wait_idle(w, qtbot)
    rows = {row["key"]: row for row in w.ctx.source["rows"]}
    assert rows["ffi"]["path"] == str(env.tmp / "local" / FFI_FILE) and rows["ffi"]["ticked"] is True
    assert rows["cal"]["path"] == str(env.workspace.parent / CAL_FILE) and rows["cal"]["offset"] == "0x0"


def test_gui_load_to_winidea_writes_the_list_and_never_programs(env, qtbot):
    w = env.make(download_seconds=0.05)
    assert w.ui.label_step.text().endswith(NOT_LOADED_NOTE)
    assert w.current_step() == "Idle"
    history_before = len(history_rows())
    notified = []
    w.notify = notified.append
    qtbot.mouseClick(w.ui.pushButton_loadWinidea, Qt.MouseButton.LeftButton)
    assert w.flash_active() and w._flash_key.startswith("flash")
    assert w.ui.pushButton_flash.text() == "Cancel" and not w.ui.pushButton_loadWinidea.isEnabled()
    wait_idle(w, qtbot)
    assert "download" not in env.adapter.calls and "reset" not in env.adapter.calls
    assert winidea_file_list(env.adapter) == w.file_list()
    assert w.current_step() == LOADED_TEXT
    assert w.ui.label_step.text() == f"Step: {LOADED_TEXT}"  # the note is gone
    assert len(history_rows()) == history_before and notified == []  # ruling R8
    assert env.shown == []


def test_gui_changing_the_table_after_a_load_shows_the_note_again(env, qtbot):
    w = env.make(download_seconds=0.05)
    w.load_to_winidea()
    wait_idle(w, qtbot)
    assert NOT_LOADED_NOTE not in w.ui.label_step.text()
    w.ui.tableWidget_programFiles.item(1, 0).setCheckState(Qt.CheckState.Unchecked)  # CAL off
    qtbot.waitUntil(lambda: w.ui.label_step.text().endswith(NOT_LOADED_NOTE), timeout=1000)


def test_gui_flash_run_after_reset(env, qtbot):
    w = env.make(download_seconds=0.05)
    w.ui.checkBox_run.setChecked(True)
    w.start_flash()
    qtbot.waitUntil(lambda: w.current_step() == Step.DONE.value, timeout=5000)
    assert env.adapter.target_state == "running"


def test_gui_download_failure_keeps_the_new_list_and_says_so(env, qtbot):
    w = env.make(download_seconds=0.1)
    env.adapter.fail_on = {"download"}
    w.start_flash()
    qtbot.waitUntil(lambda: w.current_step() == "Failed", timeout=5000)
    wait_idle(w, qtbot)
    title, text = env.shown[0]
    assert title == "WFlash error"
    assert "Fake failure" in text and KEPT_HINT.strip() in text
    assert winidea_file_list(env.adapter) == w.file_list()  # not rolled back
    assert w.ui.label_flashStats.text().startswith("Failed | Time: ")
    assert w.ui.progressBar_flash.property("state") == "failed"
    assert any("Fake failure" in e for e in w.ctx.errors)
    assert "after_set" in w.ctx.snapshots and "after_rollback" not in w.ctx.snapshots
    assert history_rows()[-1]["result"] == "Failed"


def test_gui_load_failure_shows_the_hint_and_writes_no_history(env, qtbot):
    w = env.make(download_seconds=0.05)
    env.adapter.fail_on = {"add_item"}
    before = len(history_rows())
    w.load_to_winidea()
    qtbot.waitUntil(lambda: w.current_step() == "Failed", timeout=5000)
    wait_idle(w, qtbot)
    assert "Fake failure injected in 'add_item'" in env.shown[0][1]
    assert KEPT_HINT.strip() in env.shown[0][1]
    assert len(history_rows()) == before


def test_gui_thread_cancel_flash_mid_download_keeps_the_list(env, qtbot):
    w = env.make(download_seconds=5)
    w.start_flash()
    wait_working(w, qtbot)
    qtbot.mouseClick(w.ui.pushButton_flash, Qt.MouseButton.LeftButton)  # "Cancel"
    assert not w.ui.pushButton_flash.isEnabled()  # one cancel; now it waits for the worker
    w.cancel_flash()  # a second cancel is harmless
    qtbot.waitUntil(lambda: w.current_step() == "Cancelled", timeout=3000)
    wait_idle(w, qtbot)
    assert winidea_file_list(env.adapter) == w.file_list()
    assert env.adapter.connected_to is None
    assert env.shown == []
    assert w.ui.label_flashStats.text().startswith("Cancelled | Time: ")
    assert w.ui.pushButton_flash.text() == "Flash"
    assert history_rows()[-1]["result"] == "Cancelled"


def test_gui_thread_cancel_during_write_raises_through_the_normal_error_path(env, qtbot):
    entered, release = threading.Event(), threading.Event()

    class SlowWrite(FakeWinIDEAAdapter):
        def set_field(self, which, index, field, value):
            entered.set()
            release.wait(5)
            super().set_field(which, index, field, value)

    adapter = SlowWrite(workspace=str(env.workspace), download_seconds=0.05)
    w = env.make(adapter)
    w.start_flash()
    assert entered.wait(3)
    qtbot.waitUntil(lambda: w.current_step() == Step.WRITE.value, timeout=3000)
    w.cancel_flash()
    assert w.current_step() == "Cancelling"
    release.set()
    qtbot.waitUntil(lambda: w.current_step() == "Cancelled", timeout=5000)
    wait_idle(w, qtbot)
    assert "download" not in adapter.calls
    assert any("cancel" in e.lower() for e in w.ctx.errors)
    assert env.shown == [] and adapter.connected_to is None
    assert w.ui.progressBar_flash.property("state") == "cancelled"


def test_gui_thread_double_flash_starts_one_worker(env, qtbot):
    w = env.make(download_seconds=0.3)
    w.start_flash()
    w.start_flash()
    w.load_to_winidea()
    assert [k for k in w._workers.running_keys() if k.startswith("flash")] == [w._flash_key]
    qtbot.waitUntil(lambda: w.current_step() == Step.DONE.value, timeout=5000)
    assert env.adapter.calls.count("download") == 1


def test_gui_blocked_rows_block_flash_and_load(env, qtbot):
    w = env.make(download_seconds=0.1)
    (env.tmp / "local" / FFI_FILE).unlink()
    w.rebuild_part_rows()
    assert w.rows_block_reason()
    assert not w.ui.pushButton_flash.isEnabled() and not w.ui.pushButton_loadWinidea.isEnabled()
    assert w.ui.label_flashBlocked.text() == w.rows_block_reason()
    w.start_flash()
    w.load_to_winidea()
    assert not w.flash_active()


def test_gui_thread_flash_refused_while_instances_worker_runs(env, qtbot):
    gate = threading.Event()

    class Gated(FakeWinIDEAAdapter):
        def list_instances(self):
            gate.wait(5)
            return super().list_instances()

    gate.set()
    adapter = Gated(workspace=str(env.workspace), download_seconds=0.1)
    w = env.make(adapter)
    gate.clear()
    w.refresh_instances()
    assert w._workers.is_running(w._instances_key)
    assert not w.ui.pushButton_flash.isEnabled() and not w.ui.pushButton_loadWinidea.isEnabled()
    w.start_flash()
    w.load_to_winidea()
    assert not w.flash_active()
    assert "download" not in adapter.calls and "read_list" not in adapter.calls
    gate.set()
    qtbot.waitUntil(lambda: not w._workers.is_running(w._instances_key), timeout=3000)
    qtbot.waitUntil(w.ui.pushButton_flash.isEnabled, timeout=3000)


def test_gui_thread_flash_and_load_wait_for_a_tool(env, qtbot):
    release = threading.Event()

    class SlowCores(FakeWinIDEAAdapter):
        def core_states(self):
            release.wait(5)
            return super().core_states()

    w = env.make(SlowCores(workspace=str(env.workspace), download_seconds=0.05))
    w.check_winidea_cores()
    assert w.tools_busy()
    assert not w.ui.pushButton_flash.isEnabled() and not w.ui.pushButton_loadWinidea.isEnabled()
    release.set()
    qtbot.waitUntil(w.ui.pushButton_loadWinidea.isEnabled, timeout=3000)


def test_gui_thread_second_cancel_keeps_label_step(env, qtbot):
    w = env.make(download_seconds=5)
    w.start_flash()
    wait_working(w, qtbot)
    w.cancel_flash()
    w._set_step("sentinel")
    w.cancel_flash()
    assert w.current_step() == "sentinel"
    qtbot.waitUntil(lambda: w.current_step() == "Cancelled", timeout=3000)
    wait_idle(w, qtbot)


def test_gui_thread_eta_and_speed_shown_while_downloading(env, qtbot):
    w = env.make(download_seconds=1.0)
    w.start_flash()
    assert w.ui.label_flashStats.text() == "ETA: calculating\u2026 | Speed: --"
    qtbot.waitUntil(lambda: "ETA: 0" in w.ui.label_flashStats.text(), timeout=3000)
    text = w.ui.label_flashStats.text()
    assert text.split("%")[0].isdigit() and "KB/s" in text
    qtbot.waitUntil(lambda: w.current_step() == Step.DONE.value, timeout=5000)
    wait_idle(w, qtbot)


def test_gui_program_bytes_counts_only_enabled_download_rows(tmp_path):
    a, b = tmp_path / "a.s3", tmp_path / "b.bin"
    a.write_bytes(b"12345")
    b.write_bytes(b"123")
    files = FileList((DownloadRow(str(a), True, 0), DownloadRow(str(b), False, 0),
                      DownloadRow(str(tmp_path / "gone.s3"), True, 0)), ())
    assert program_bytes(files) == 5


def test_gui_thread_cancel_is_locked_while_programming_when_it_cannot_be_stopped(env, qtbot):
    w = env.make(download_seconds=0.5, cancellable=False)
    w.start_flash()
    qtbot.waitUntil(w.flash_locked, timeout=3000)
    assert w.ui.pushButton_flash.text() == "Cancel"
    assert not w.ui.pushButton_flash.isEnabled()
    w.cancel_flash()  # ignored while locked
    assert w.current_step() != "Cancelling"
    qtbot.waitUntil(lambda: not w.flash_active(), timeout=5000)
    assert w.current_step() == Step.DONE.value
    assert not w.flash_locked()


def test_gui_thread_cancellable_adapter_is_not_locked(env, qtbot):
    w = env.make(download_seconds=0.5)
    w.start_flash()
    wait_working(w, qtbot)
    assert not w.flash_locked()
    assert w.ui.pushButton_flash.isEnabled()
    w.cancel_flash()
    qtbot.waitUntil(lambda: not w.flash_active(), timeout=5000)


def test_gui_thread_verify_checkbox_is_off_by_default_and_reaches_the_workflow(env, qtbot):
    w = env.make(download_seconds=0.01)
    assert not w.ui.checkBox_verifyFlash.isChecked()
    w.ui.checkBox_verifyFlash.setChecked(True)
    w.start_flash()
    qtbot.waitUntil(lambda: not w.flash_active(), timeout=5000)
    assert "verify" in env.adapter.calls


def test_gui_thread_retry_unlocks_cancel_and_cancel_keeps_the_list(env, qtbot):
    # User decision (2026-11-12): Cancel works during a retry; it locks only while begin_program runs.
    retry_announced = threading.Event()

    class Retrying(FakeWinIDEAAdapter):
        def download(self, progress, cancel, timeout_s, power_cycle=None, on_program=None):
            self._require_connected()
            on_program(True)  # first try: locked
            cancel.wait(0.2)
            on_program(False)  # quick failure, retry decided: unlocked
            retry_announced.set()
            for _ in range(100):  # the power cycle / reset before the retry
                if cancel.wait(0.05):
                    raise CancelledError("Flash cancelled", hint="Nothing was written to the flash.")
            on_program(True)

    adapter = Retrying(workspace=str(env.workspace), download_seconds=0.01, cancellable=False)
    w = env.make(adapter)
    w.start_flash()
    qtbot.waitUntil(w.flash_locked, timeout=3000)
    assert not w.ui.pushButton_flash.isEnabled()
    qtbot.waitUntil(lambda: retry_announced.is_set() and not w.flash_locked(), timeout=3000)
    assert w.ui.pushButton_flash.isEnabled() and w.ui.pushButton_flash.text() == "Cancel"
    w.cancel_flash()
    qtbot.waitUntil(lambda: not w.flash_active(), timeout=5000)
    assert winidea_file_list(adapter) == w.file_list()


def test_gui_flash_controls_never_redraw_the_rows(env, monkeypatch):
    """rebuild_part_rows calls _update_flash_controls; the other way round would recurse."""
    w = env.make(download_seconds=0.05)
    calls = []
    monkeypatch.setattr(w, "rebuild_part_rows", lambda *a: calls.append(a))
    w._update_flash_controls()
    assert calls == []


def test_gui_failed_flash_shows_the_error_with_its_hint_only(env, qtbot):
    w = env.make(download_seconds=0.05)
    env.adapter.fail_on = {"readback"}
    w.start_flash()
    qtbot.waitUntil(lambda: bool(env.shown), timeout=5000)
    wait_idle(w, qtbot)
    title, text = env.shown[0]
    assert title == "WFlash error" and KEPT_HINT.strip() in text
    assert "download" not in env.adapter.calls  # a wrong read-back is never flashed


def test_gui_check_cores_says_ready_when_m7_cores_are_stopped(env, qtbot, caplog):
    class StoppedCores(FakeWinIDEAAdapter):
        def core_states(self):
            return [("M7_0", "STOP"), ("M7_RFE", "STOP"), ("A53", "RUN"), ("SPT", "IDLE"), ("BBE32EP", "RUN")]

    w = env.make(StoppedCores(workspace=str(env.workspace), download_seconds=0.05))
    with caplog.at_level(logging.INFO):
        w.check_winidea_cores()
        qtbot.waitUntil(lambda: not w.tools_busy(), timeout=3000)
    assert any("M7_0 and M7_RFE STOP: ready to flash." in r.getMessage() for r in caplog.records)
