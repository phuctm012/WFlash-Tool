"""Tools > Restore winIDEA files… (spec 2026-12-21, 3.4 and 4.3): a backup back into winIDEA, never a flash."""
import threading
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QInputDialog, QMessageBox

from tests.gui_stubs import (
    GITLAB_URL,
    TOKEN,
    FakeGitLabSession,
    SessionClientFactory,
    parts_settings,
    parts_workspace,
    patch_keyring,
    winidea_file_list,
)
from wflash.core.fake_adapter import FakeWinIDEAAdapter
from wflash.core.flash_workflow import MIXED_HINT, Step
from wflash.gui.main_window import MainWindow
from wflash.gui.menu_actions import RESTORE_QUESTION
from wflash.gui.part_rows import NOT_LOADED_NOTE

pytestmark = pytest.mark.gui


@pytest.fixture
def env(qtbot, tmp_path, monkeypatch):
    env = SimpleNamespace(shown=[], items=[], questions=[], pick=0, answer=QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(QMessageBox, "critical", lambda parent, title, text: env.shown.append((title, text)))

    def get_item(parent, title, label, items, current, editable):
        env.items.append(list(items))
        if env.pick is None:
            return "", False
        return items[env.pick], True

    def question(parent, title, text, *args):
        env.questions.append(text)
        return env.answer

    monkeypatch.setattr(QInputDialog, "getItem", get_item)
    monkeypatch.setattr(QMessageBox, "question", question)
    patch_keyring(monkeypatch, {GITLAB_URL: TOKEN})
    env.workspace = parts_workspace(tmp_path)

    def make(cls=FakeWinIDEAAdapter, **kwargs):
        env.adapter = cls(workspace=str(env.workspace), **kwargs)
        window = MainWindow(parts_settings(tmp_path, env.workspace), env.adapter,
                            client_factory=SessionClientFactory(FakeGitLabSession()),
                            settings_path=tmp_path / "settings.json")
        qtbot.addWidget(window)
        qtbot.waitUntil(window.ui.pushButton_loadWinidea.isEnabled, timeout=3000)
        env.window = window
        return window

    env.make = make
    return env


def wait_idle(w, qtbot):
    qtbot.waitUntil(lambda: not w._workers.running_keys() and w.ui.pushButton_flash.isEnabled(), timeout=5000)


def test_gui_restore_round_trip_on_the_fake_adapter(env, qtbot):
    w = env.make(download_seconds=0.05)
    original = winidea_file_list(env.adapter)
    w.load_to_winidea()  # backs up winIDEA's lists before the first write
    wait_idle(w, qtbot)
    assert winidea_file_list(env.adapter) == w.file_list() != original
    env.adapter.calls.clear()
    w.ui.action_restoreFiles.trigger()
    assert env.items and env.items[0][0].endswith("\u00b7 SAF85xx.xjrf \u00b7 1 download rows")
    assert env.questions == [RESTORE_QUESTION]
    wait_idle(w, qtbot)
    assert winidea_file_list(env.adapter) == original
    assert "download" not in env.adapter.calls  # never programs
    assert env.shown == []
    assert "Restored the winIDEA file lists of SAF85xx.xjrf" in w.log_visible_text()
    assert w.ui.label_step.text().endswith(NOT_LOADED_NOTE)  # winIDEA holds the backup, not the table


def test_gui_restore_cancelled_at_the_question_writes_nothing(env, qtbot):
    w = env.make(download_seconds=0.05)
    w.load_to_winidea()
    wait_idle(w, qtbot)
    env.answer = QMessageBox.StandardButton.No
    env.adapter.calls.clear()
    w.restore_winidea_files()
    assert env.questions and not w.tools_busy()
    assert env.adapter.calls == []


def test_gui_restore_without_backups_says_so_and_asks_nothing(env, qtbot):
    w = env.make(download_seconds=0.05)
    w.restore_winidea_files()
    assert env.items == [] and env.questions == []
    assert "No backup of the winIDEA file lists yet" in w.log_visible_text()


def test_gui_thread_restore_refused_while_flashing(env, qtbot):
    w = env.make(download_seconds=5)
    w.load_to_winidea()
    wait_idle(w, qtbot)
    w.start_flash()
    qtbot.waitUntil(lambda: w.current_step() in (Step.DOWNLOAD.value, Step.PROGRAM.value), timeout=3000)
    assert not w.ui.action_restoreFiles.isEnabled()
    w.restore_winidea_files()
    assert env.items == [] and not w.tools_busy()
    w.cancel_flash()
    qtbot.waitUntil(lambda: not w.flash_active(), timeout=5000)


def test_gui_thread_restore_blocks_flash_while_it_runs(env, qtbot):
    release = threading.Event()

    class SlowRestore(FakeWinIDEAAdapter):
        def get_info(self):
            if "restoring" in self.fail_on:
                release.wait(5)
            return super().get_info()

    w = env.make(SlowRestore, download_seconds=0.05)
    adapter = env.adapter
    w.load_to_winidea()
    wait_idle(w, qtbot)
    adapter.fail_on = {"restoring"}
    w.restore_winidea_files()
    assert w.tools_busy()
    assert not w.ui.pushButton_flash.isEnabled() and not w.ui.pushButton_loadWinidea.isEnabled()
    w.restore_winidea_files()  # a second one waits for the first
    assert len(env.items) == 1
    release.set()
    wait_idle(w, qtbot)


def test_gui_restore_failing_half_way_shows_the_mix_hint(env, qtbot):
    w = env.make(download_seconds=0.05)
    w.load_to_winidea()
    wait_idle(w, qtbot)
    env.adapter.fail_on = {"add_item"}  # the backup has two symbol files, the list now none
    w.restore_winidea_files()
    qtbot.waitUntil(lambda: bool(env.shown), timeout=5000)
    title, text = env.shown[0]
    assert title == "WFlash error"
    assert "Fake failure injected in 'add_item'" in text and MIXED_HINT.strip() in text
    wait_idle(w, qtbot)


def test_gui_restore_of_another_workspace_is_refused_with_its_hint(env, qtbot):
    w = env.make(download_seconds=0.05)
    w.load_to_winidea()
    wait_idle(w, qtbot)
    env.adapter.workspace_file = str(env.workspace.parent / "Other.xjrf")
    env.adapter.calls.clear()
    w.restore_winidea_files()
    qtbot.waitUntil(lambda: bool(env.shown), timeout=5000)
    assert "This backup belongs to SAF85xx.xjrf." in env.shown[0][1]
    assert MIXED_HINT.strip() not in env.shown[0][1]
    assert not {"write_list", "add_item", "remove_item"} & set(env.adapter.calls)


def test_gui_thread_refresh_refused_while_a_restore_runs(env, qtbot):
    """An instance refresh would replace the real adapter's workspaces while Restore writes."""
    release = threading.Event()

    class SlowRestore(FakeWinIDEAAdapter):
        def get_info(self):
            if "restoring" in self.fail_on:
                release.wait(5)
            return super().get_info()

    w = env.make(SlowRestore, download_seconds=0.05)
    w.load_to_winidea()
    wait_idle(w, qtbot)
    env.adapter.fail_on = {"restoring"}
    w.restore_winidea_files()
    assert w.tools_busy()
    assert not w.ui.pushButton_refreshInstances.isEnabled()
    assert not w.ui.action_refreshInstances.isEnabled()
    w.refresh_instances()
    assert not any(key.startswith("winidea-instances") for key in w._workers.running_keys())
    release.set()
    wait_idle(w, qtbot)
    assert w.ui.pushButton_refreshInstances.isEnabled() and w.ui.action_refreshInstances.isEnabled()


def test_gui_thread_restore_refused_when_a_refresh_started_during_the_dialogs(env, qtbot, monkeypatch):
    w = env.make(download_seconds=0.05)
    w.load_to_winidea()
    wait_idle(w, qtbot)
    env.adapter.calls.clear()

    def question(parent, title, text, *args):
        w.refresh_instances()  # the dialog pumped events: a refresh started meanwhile
        return QMessageBox.StandardButton.Yes

    monkeypatch.setattr(QMessageBox, "question", question)
    w.restore_winidea_files()
    assert not any(key.startswith("tools-restore") for key in w._workers.running_keys())
    wait_idle(w, qtbot)
    assert not {"write_list", "add_item", "remove_item"} & set(env.adapter.calls)


def test_gui_restore_reads_the_instance_again_after_the_dialogs(env, qtbot, monkeypatch):
    w = env.make(download_seconds=0.05)
    w.load_to_winidea()
    wait_idle(w, qtbot)
    env.adapter.calls.clear()

    def get_item(parent, title, label, items, current, editable):
        w.ui.comboBox_instance.clear()  # winIDEA went away while the list was open
        return items[0], True

    monkeypatch.setattr(QInputDialog, "getItem", get_item)
    w.restore_winidea_files()
    assert not w.tools_busy()
    assert not {"write_list", "add_item", "remove_item"} & set(env.adapter.calls)
