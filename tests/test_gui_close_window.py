"""closeEvent while work is running: bounded, no deadlock, the worker finished before close returns.

Nothing is rolled back (user decision 2026-12-21): a cancelled flash or Load leaves winIDEA with
the list WFlash wrote; closing waits for it like for any other worker.
"""
import json
import logging
import threading
import time
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QTimer
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import QMessageBox

from tests.gui_stubs import (
    FAKE_COMMIT_SHA,
    GITLAB_URL,
    PROFILE_FILE,
    TOKEN,
    FakeGitLabSession,
    SessionClientFactory,
    parts_settings,
    parts_workspace,
    patch_keyring,
    winidea_file_list,
)
from wflash.core.errors import WinIDEAError
from wflash.core.fake_adapter import FakeWinIDEAAdapter
from wflash.core.flash_workflow import Step
from wflash.gui import main_window as main_window_module
from wflash.gui.main_window import MainWindow

pytestmark = pytest.mark.gui

THREADING_WARNINGS = ("QThread: Destroyed", "Signal source has been deleted", "QObject::", "Cannot queue")


@pytest.fixture
def make(qtbot, tmp_path, monkeypatch):
    shown, questions = [], []
    monkeypatch.setattr(QMessageBox, "critical", lambda parent, title, text: shown.append((title, text)))

    def question(parent, title, text, *args):
        questions.append(text)
        return env.answer

    monkeypatch.setattr(QMessageBox, "question", question)
    patch_keyring(monkeypatch, {GITLAB_URL: TOKEN})
    workspace = parts_workspace(tmp_path)
    env = SimpleNamespace(shown=shown, questions=questions, answer=QMessageBox.StandardButton.Yes)

    def factory(cls=FakeWinIDEAAdapter, session=None, settings=None, ready=True, **kwargs):
        adapter = cls(workspace=str(workspace), **kwargs)
        window = MainWindow(
            settings or parts_settings(tmp_path, workspace),
            adapter,
            client_factory=SessionClientFactory(session or FakeGitLabSession()),
            settings_path=tmp_path / "settings.json",
        )
        qtbot.addWidget(window)
        qtbot.waitUntil(lambda: window.ui.comboBox_instance.count() == 1, timeout=3000)
        if ready:
            qtbot.waitUntil(window.ui.pushButton_flash.isEnabled, timeout=3000)
        env.window, env.adapter = window, adapter
        return window

    env.factory = factory
    env.settings = lambda: parts_settings(tmp_path, workspace)
    return env


def no_threading_warnings(qtlog):
    return [r.message for r in qtlog.records if any(p in r.message for p in THREADING_WARNINGS)] == []


def wait_working(w, qtbot):
    qtbot.waitUntil(lambda: w.current_step() in (Step.DOWNLOAD.value, Step.PROGRAM.value), timeout=3000)


def test_gui_thread_close_during_flash_cancels_before_returning(make, qtbot, qtlog):
    w = make.factory(download_seconds=10)
    w.start_flash()
    wait_working(w, qtbot)
    t0 = time.monotonic()
    w.close()
    elapsed = time.monotonic() - t0
    assert elapsed < 3.0, f"close took {elapsed:.1f}s (deadlock?)"
    assert make.questions and "in progress" in make.questions[0] and "winIDEA keeps" in make.questions[0]
    assert w._closing
    # The worker finished before close() returned; winIDEA keeps the list WFlash wrote.
    assert winidea_file_list(make.adapter) == w.file_list()
    assert make.adapter.connected_to is None
    assert w._workers.running_keys() == []
    assert make.shown == []  # no dialogs from completion slots while closing
    assert w.log_handler not in logging.getLogger("wflash").handlers
    assert no_threading_warnings(qtlog)


def test_gui_thread_close_declined_keeps_flashing(make, qtbot):
    w = make.factory(download_seconds=0.5)
    make.answer = QMessageBox.StandardButton.No
    w.start_flash()
    wait_working(w, qtbot)
    w.close()
    assert not w._closing and w.flash_active()
    qtbot.waitUntil(lambda: w.current_step() == Step.DONE.value, timeout=5000)
    assert make.adapter.calls.count("download") == 1
    make.answer = QMessageBox.StandardButton.Yes


def test_gui_thread_close_during_load_waits_like_a_flash(make, qtbot, qtlog):
    entered = threading.Event()

    class SlowWrite(FakeWinIDEAAdapter):
        def set_field(self, which, index, field, value):
            entered.set()
            time.sleep(0.2)  # each field: the close has to wait for the Load
            super().set_field(which, index, field, value)

    w = make.factory(SlowWrite, download_seconds=0.05)
    w.load_to_winidea()
    assert entered.wait(3)
    t0 = time.monotonic()
    w.close()
    assert time.monotonic() - t0 < 5.0
    assert make.questions and "Load to winIDEA" in make.questions[0]
    assert w._workers.running_keys() == []
    assert make.adapter.connected_to is None
    assert "download" not in make.adapter.calls
    assert make.shown == []
    assert no_threading_warnings(qtlog)


def test_gui_thread_close_during_a_part_load_before_any_flash(make, qtbot, qtlog):
    settings = make.settings()
    settings.part_modes[f"{PROFILE_FILE}#ffi"] = "manual"
    settings.part_manual[f"{PROFILE_FILE}#ffi"] = json.dumps({"commit": FAKE_COMMIT_SHA, "ref": "main", "files": {}})
    w = make.factory(session=FakeGitLabSession(delay_s=0.5), settings=settings, ready=False)
    qtbot.waitUntil(lambda: w.parts["ffi"].loading(), timeout=3000)
    assert w.source_busy() and not w.flash_active()
    assert not w.ui.pushButton_flash.isEnabled() and not w.ui.pushButton_loadWinidea.isEnabled()
    t0 = time.monotonic()
    w.close()
    assert time.monotonic() - t0 < 3.0
    assert make.questions == []  # nothing to confirm without a flash
    assert w._workers.running_keys() == []
    assert not w.parts["ffi"].loaded  # the late result was settled, not taken
    assert make.shown == []
    assert no_threading_warnings(qtlog)


def test_gui_thread_close_during_a_choose_search(make, qtbot, qtlog):
    w = make.factory(session=FakeGitLabSession(delay_s=0.5))
    w.open_source_dialog("ffi")
    dialog = w._source_dialog
    assert dialog.isVisible()
    dialog.ui.pushButton_choiceManual.click()
    qtbot.waitUntil(dialog.busy, timeout=3000)
    t0 = time.monotonic()
    w.close()
    assert time.monotonic() - t0 < 3.0
    assert w._workers.running_keys() == []
    assert not dialog.isVisible()
    assert make.shown == []
    assert no_threading_warnings(qtlog)


def test_gui_thread_close_wait_is_bounded_when_a_worker_ignores_cancel(make, qtbot, monkeypatch, caplog):
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda parent, title, text: warnings.append((title, text)))
    release = threading.Event()

    class Stuck(FakeWinIDEAAdapter):
        def download(self, progress, cancel, timeout_s, **_kwargs):
            release.wait(5)  # ignores the cancel token on purpose

    monkeypatch.setattr(main_window_module, "CLOSE_TIMEOUT_S", 0.5)
    w = make.factory(Stuck)
    w.start_flash()
    wait_working(w, qtbot)
    worker = w._workers.worker(w._flash_key)
    flash_key = w._flash_key
    t0 = time.monotonic()
    with caplog.at_level(logging.CRITICAL, logger="wflash"):
        w.close()
    assert time.monotonic() - t0 < 2.0
    assert w._workers.running_keys() == []  # parked in workers._ABANDONED, not dropped
    assert any(r.levelno == logging.CRITICAL and flash_key in r.message for r in caplog.records)
    assert len(warnings) == 1 and warnings[0][0] == "WFlash — flash still running"
    assert "winIDEA" in warnings[0][1]
    release.set()
    assert worker.done.wait(5)


def test_gui_thread_close_records_a_flash_error_without_dialog(make, qtbot):
    w = make.factory()
    w._closing = True
    w._flash_error_during_close = WinIDEAError("boom")
    w.close()
    assert make.shown == []
    assert w._flash_error_during_close is None
    assert any("boom" in e for e in w.ctx.errors)


def test_gui_thread_close_disables_ui_and_ignores_reentrant_close_during_wait(make, qtbot):
    class SlowToStop(FakeWinIDEAAdapter):
        def download(self, progress, cancel, timeout_s, **_kwargs):
            time.sleep(0.5)  # keeps the close wait open long enough for the probe
            super().download(progress, cancel, timeout_s)

    w = make.factory(SlowToStop, download_seconds=10)
    w.start_flash()
    wait_working(w, qtbot)
    seen = {}

    def probe():
        seen["enabled"] = w.centralWidget().isEnabled()
        seen["status"] = w.statusBar().currentMessage()
        nested = QCloseEvent()  # Qt's own close() guard hides re-entry, so call closeEvent directly
        w.closeEvent(nested)
        seen["nested_accepted"] = nested.isAccepted()

    QTimer.singleShot(50, probe)
    w.close()
    assert seen["enabled"] is False
    assert "Closing" in seen["status"]
    assert seen["nested_accepted"] is False
    assert make.questions.count(make.questions[0]) == 1  # the nested close did not ask again


def test_gui_thread_close_after_confirmed_cancel_logs_warning_not_error(make, qtbot, caplog):
    w = make.factory(download_seconds=10)
    w.start_flash()
    wait_working(w, qtbot)
    with caplog.at_level(logging.INFO, logger="wflash"):
        w.close()
    assert any(r.levelno == logging.WARNING and "cancelled by closing" in r.message for r in caplog.records)
    assert [r for r in caplog.records if r.levelno >= logging.ERROR] == []
    assert any("Cancelled" in e for e in w.ctx.errors)
    assert make.shown == []


def test_gui_thread_close_while_locked_warns_and_stays_open_on_no(make, qtbot):
    w = make.factory(download_seconds=1.0, cancellable=False)
    w.start_flash()
    qtbot.waitUntil(w.flash_locked, timeout=3000)
    make.answer = QMessageBox.StandardButton.No
    w.close()
    assert "cannot be interrupted" in make.questions[0]
    assert not w._closing and w.flash_active()
    qtbot.waitUntil(lambda: not w.flash_active(), timeout=5000)


def test_gui_thread_close_keeps_every_menu_action_off_during_and_after_the_wait(make, qtbot, monkeypatch):
    """The menu bar is outside the central widget: its shortcuts must not start anything while
    the close wait pumps events, even after the flash worker finished inside that wait."""
    class SlowToStop(FakeWinIDEAAdapter):
        def download(self, progress, cancel, timeout_s, **_kwargs):
            time.sleep(0.5)
            super().download(progress, cancel, timeout_s)

    from PySide6.QtGui import QAction
    from PySide6.QtWidgets import QFileDialog, QInputDialog

    dialogs = []
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a, **k: dialogs.append(a) or "")
    monkeypatch.setattr(QInputDialog, "getItem", lambda *a, **k: dialogs.append(a) or ("", False))
    w = make.factory(SlowToStop, download_seconds=10)
    w.start_flash()
    wait_working(w, qtbot)
    seen = {}

    def probe():
        seen["on"] = [a.objectName() for a in w.findChildren(QAction) if a.isEnabled()]
        for action in (w.ui.action_exportBundle, w.ui.action_testGitlab, w.ui.action_checkCores,
                       w.ui.action_refreshInstances, w.ui.action_restoreFiles, w.ui.action_about):
            action.trigger()  # disabled: does nothing
        w._on_export_bundle_clicked()  # even called directly, no nested file dialog
        w.restore_winidea_files()
        seen["tools"] = w.tools_busy()

    QTimer.singleShot(50, probe)
    w.close()
    assert seen["on"] == [] and seen["tools"] is False and dialogs == []
    assert [a.objectName() for a in w.findChildren(QAction) if a.isEnabled()] == []
    assert not w.ui.menuBar_main.isEnabled()
