"""MainWindow composed from the mixins, on the example parts profile (FFI local + CAL next to the workspace)."""
import json
import zipfile
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication, QMessageBox

from tests.gui_stubs import (
    FFI_FILE,
    GITLAB_URL,
    PROJECT,
    TOKEN,
    FakeGitLabSession,
    SessionClientFactory,
    parts_settings,
    parts_workspace,
    patch_keyring,
    write_profiles,
)
from wflash import APP_AUTHOR, DISPLAY_VERSION
from wflash.core.errors import GitLabError, WinIDEAError
from wflash.core.fake_adapter import FakeWinIDEAAdapter
from wflash.core.flash_workflow import KEPT_HINT
from wflash.core.settings import AppSettings
from wflash.gui import main_window as main_window_module
from wflash.gui.flash_mixin import FlashMixin
from wflash.gui.log_panel import LogPanelMixin
from wflash.gui.main_window import MainWindow
from wflash.gui.menu_actions import MenuActionsMixin
from wflash.gui.part_rows import BUILD, PartRowsMixin
from wflash.gui.source_dialog import SourceDialogMixin
from wflash.gui.style import apply_theme
from wflash.gui.theme import THEMES, current_theme_name

pytestmark = pytest.mark.gui


@pytest.fixture
def env(qtbot, tmp_path, monkeypatch):
    shown = []
    monkeypatch.setattr(QMessageBox, "critical", lambda parent, title, text: shown.append((title, text)))
    patch_keyring(monkeypatch, {GITLAB_URL: TOKEN})
    workspace = parts_workspace(tmp_path)
    adapter = FakeWinIDEAAdapter(workspace=str(workspace), download_seconds=0.2)
    session = FakeGitLabSession()
    window = MainWindow(
        parts_settings(tmp_path, workspace),
        adapter,
        client_factory=SessionClientFactory(session),
        settings_path=tmp_path / "settings.json",
    )
    qtbot.addWidget(window)
    qtbot.waitUntil(lambda: window.ui.comboBox_instance.count() == 1, timeout=3000)
    qtbot.waitUntil(window.ui.pushButton_flash.isEnabled, timeout=3000)
    yield SimpleNamespace(window=window, adapter=adapter, session=session, shown=shown, tmp=tmp_path,
                          workspace=workspace)
    apply_theme(QApplication.instance(), False)
    QApplication.instance().setStyleSheet("")


def test_gui_main_window_is_composed_from_the_mixins():
    for mixin in (PartRowsMixin, SourceDialogMixin, FlashMixin, LogPanelMixin, MenuActionsMixin):
        assert issubclass(MainWindow, mixin)
    for gone in ("GitlabTabMixin", "MappingTableMixin", "GitlabDialog"):
        assert not hasattr(main_window_module, gone)
    for gone in ("open_gitlab_dialog", "take_part_firmwares", "drop_part_firmware", "part_enabled",
                 "open_part_dialog", "take_manual", "choose_job", "mapping_rows"):
        assert not hasattr(MainWindow, gone), gone


def test_gui_profile_loaded_on_start_shows_its_parts(env):
    w = env.window
    assert w.profile.name == "SAF85xx_Radar"
    assert json.loads((env.tmp / "settings.json").read_text())["last_profile"] == "saf.yaml"
    assert set(w.parts) == {"ffi"}  # CAL has no PartController
    assert [r.label for r in w.program_rows()] == ["FFI", "CAL"]
    assert w.ui.tableWidget_programFiles.rowCount() == 2
    assert w.ui.pushButton_flash.isEnabled() and w.ui.pushButton_loadWinidea.isEnabled()
    assert w.ui.checkBox_reset.isChecked() and not w.ui.checkBox_run.isChecked()
    tabs = w.ui.tabWidget_main
    assert [tabs.tabText(i) for i in range(tabs.count())] == ["Flash", "Setting"]


def test_gui_title_and_status_bar_show_version_and_author(env):
    w = env.window
    assert w.windowTitle() == f"WFlash v{DISPLAY_VERSION}" == "WFlash v1.0"
    assert w.label_version.text() == f"Version: v{DISPLAY_VERSION}"
    assert w.label_author.text() == f"Author: {APP_AUTHOR}"


def test_gui_gitlab_url_and_current_build_live_in_the_window(env):
    w = env.window
    assert w.gitlab_url() == GITLAB_URL
    assert w.gitlab_settings().gitlab_url == GITLAB_URL
    assert w.current_build() is None  # the example profile has no builds
    assert w.parts["ffi"].full_project() == PROJECT


def test_gui_failure_shows_hint_and_bundle_has_the_rows(env, qtbot):
    env.adapter.fail_on = {"download"}
    w = env.window
    w.start_flash()
    qtbot.waitUntil(lambda: bool(env.shown), timeout=5000)
    title, text = env.shown[0]
    assert title == "WFlash error"
    assert "Fake failure" in text and KEPT_HINT.strip() in text and "Export debug bundle" not in text
    qtbot.waitUntil(w.ui.pushButton_flash.isEnabled, timeout=3000)
    bundle = w.export_bundle(env.tmp / "bundle")
    with zipfile.ZipFile(bundle) as zf:
        assert "Fake failure" in zf.read("errors.txt").decode()
        assert "after_set" in zf.read("workspace_snapshots.json").decode()
        source = json.loads(zf.read("source.json"))
        assert [row["key"] for row in source["rows"]] == ["ffi", "cal"]


def test_gui_bad_profile_shows_error_and_disables_flash_and_load(qtbot, tmp_path, monkeypatch):
    shown = []
    monkeypatch.setattr(QMessageBox, "critical", lambda parent, title, text: shown.append(text))
    profiles = tmp_path / "profiles"
    profiles.mkdir()
    (profiles / "bad.yaml").write_text("name: [unclosed", encoding="utf-8")
    w = MainWindow(AppSettings(profiles_dir=str(profiles)), FakeWinIDEAAdapter(), settings_path=tmp_path / "s.json")
    qtbot.addWidget(w)
    qtbot.waitUntil(lambda: not w._workers.running_keys(), timeout=3000)
    assert w.profile is None and w.parts == {}
    assert shown and "Invalid YAML" in shown[0]
    assert w.ui.tableWidget_programFiles.rowCount() == 0
    assert not w.ui.pushButton_flash.isEnabled() and not w.ui.pushButton_loadWinidea.isEnabled()
    w.open_source_dialog("ffi")
    assert not w._source_dialog.isVisible()


def test_gui_setting_tab_saves_at_once_and_never_writes_the_token(env, qtbot):
    w = env.window
    w.ui.checkBox_verifyFlash.setChecked(True)
    w.ui.lineEdit_token.setText(TOKEN + "x")
    w.ui.lineEdit_token.editingFinished.emit()
    saved = json.loads((env.tmp / "settings.json").read_text())
    assert saved["verify_samples"] is True and saved["gitlab_url"] == GITLAB_URL
    assert TOKEN not in (env.tmp / "settings.json").read_text()
    main_window_module.log.info("echo %s", TOKEN)
    qtbot.waitUntil(lambda: "echo ***" in w.log_visible_text(), timeout=1000)
    assert TOKEN not in w.log_visible_text()


def test_gui_dark_mode_from_the_view_menu_applies_immediately_and_is_saved(env):
    w = env.window
    w.ui.action_darkMode.setChecked(True)
    assert current_theme_name() == "dark"
    assert THEMES["dark"]["primary"] in QApplication.instance().styleSheet()
    assert json.loads((env.tmp / "settings.json").read_text())["dark_mode"] is True
    assert "Theme: dark" in w.log_visible_text()
    w.ui.action_darkMode.setChecked(False)
    assert current_theme_name() == "light"
    assert THEMES["light"]["primary"] in QApplication.instance().styleSheet()


def test_gui_theme_change_redraws_the_rows(env, monkeypatch):
    w = env.window
    calls = []
    original = w.rebuild_part_rows
    monkeypatch.setattr(w, "rebuild_part_rows", lambda *a: calls.append(1) or original())
    w.apply_dark_mode(True)
    assert calls == [1]
    w.apply_dark_mode(False)


def test_gui_window_activation_marks_a_deleted_file_missing(env, monkeypatch):
    w = env.window
    (env.tmp / "local" / FFI_FILE).unlink()
    monkeypatch.setattr(w, "isActiveWindow", lambda: True)  # offscreen windows are never active
    w.changeEvent(QEvent(QEvent.Type.ActivationChange))
    assert w.ui.tableWidget_programFiles.item(0, BUILD).text() == "\u2717 not found"
    assert not w.ui.pushButton_flash.isEnabled()


def test_gui_window_activation_does_nothing_during_a_flash(env, qtbot, monkeypatch):
    w = env.window
    env.adapter.download_seconds = 2
    w.start_flash()
    assert w.flash_active()
    calls = []
    monkeypatch.setattr(w.parts["ffi"], "on_window_activated", lambda: calls.append(1))
    w.part_rows_window_activated()
    assert calls == []
    w.cancel_flash()
    qtbot.waitUntil(lambda: not w.flash_active(), timeout=5000)


def test_gui_folder_that_does_not_exist_is_refused_next_to_the_field(env):
    w = env.window
    before = w.settings.cache_dir
    w.ui.lineEdit_downloadDir.setText(str(env.tmp / "missing"))
    w.ui.lineEdit_downloadDir.editingFinished.emit()
    assert "not found" in w.ui.label_settingError.text() and not w.ui.label_settingError.isHidden()
    assert w.settings.cache_dir == before


def test_gui_show_error_redacts_unregistered_token(env):
    token = "glpat-" + "Ab3dEf6hIj9kLm2nOp5q"
    env.shown.clear()
    env.window.show_error(GitLabError(f"401 for {token}", hint=f"retry with {token}"))
    title, text = env.shown[0]
    assert "***" in text and token not in text


def test_gui_error_popup_shows_only_the_message_and_the_hint(env):
    env.window.show_error(WinIDEAError("Short message.", hint="Do this."))
    assert env.shown[-1] == ("WFlash error", "Short message.\n\nDo this.")


def test_gui_profile_path_recorded_even_when_profile_is_broken(qtbot, tmp_path, monkeypatch):
    monkeypatch.setattr(QMessageBox, "critical", lambda *a, **k: None)
    profiles = tmp_path / "profiles"
    profiles.mkdir()
    bad = profiles / "bad.yaml"
    bad.write_text("name: [unclosed", encoding="utf-8")
    w = MainWindow(AppSettings(profiles_dir=str(profiles)), FakeWinIDEAAdapter(), settings_path=tmp_path / "s.json")
    qtbot.addWidget(w)
    assert w.profile is None
    assert w.ctx.profile_path == bad


def test_gui_profile_row_shows_only_when_there_is_a_choice(qtbot, tmp_path):
    """One bundled profile (SUZ05): nothing to choose, so the row is hidden (user decision, 2026-11-10)."""
    profiles = write_profiles(tmp_path / "profiles")
    w = MainWindow(AppSettings(profiles_dir=str(profiles)), FakeWinIDEAAdapter(), settings_path=tmp_path / "s.json")
    qtbot.addWidget(w)
    row = (w.ui.label_profile, w.ui.comboBox_profile, w.ui.pushButton_reloadProfiles)
    assert w.profile is not None and all(widget.isHidden() for widget in row)  # the Setting tab may be in the back
    (profiles / "two.yaml").write_text((profiles / "saf.yaml").read_text(encoding="utf-8"), encoding="utf-8")
    w.reload_profiles()
    assert not any(widget.isHidden() for widget in row)


def test_gui_test_gitlab_connection_uses_the_first_part_project(env, qtbot):
    w = env.window
    w.test_gitlab_connection()
    qtbot.waitUntil(lambda: not w.tools_busy(), timeout=3000)
    assert f"project {PROJECT} (id 42)" in w.log_visible_text()


def test_gui_instance_refresh_reaches_the_rows(env, qtbot, tmp_path):
    """The combo is filled with its signals blocked: the rows must still learn of the new workspace."""
    w = env.window
    other = parts_workspace(tmp_path / "other")
    env.adapter.workspace_file = str(other)
    w.refresh_instances()
    qtbot.waitUntil(lambda: w.ui.comboBox_instance.currentData()["workspace"] == str(other), timeout=3000)
    assert w._ticks_workspace == str(other)


def test_gui_url_change_lets_a_failed_part_try_again(env, monkeypatch):
    w = env.window
    calls = []
    monkeypatch.setattr(w.parts["ffi"], "retry", lambda: calls.append("retry"))
    monkeypatch.setattr(w.parts["ffi"], "load_for_target", lambda *a: calls.append("load"))
    w.ui.lineEdit_gitlabUrl.setText(GITLAB_URL + "/group")
    w.ui.lineEdit_gitlabUrl.editingFinished.emit()
    assert calls == ["retry", "load"]


def test_gui_settings_of_a_new_install_start_without_parts_ready(qtbot, tmp_path):
    """No source chosen yet: FFI is Not set and cannot be ticked; CAL is found next to the workspace."""
    workspace = parts_workspace(tmp_path)
    settings = parts_settings(tmp_path, workspace)
    settings.part_modes.clear()
    settings.part_local.clear()
    w = MainWindow(settings, FakeWinIDEAAdapter(workspace=str(workspace)), settings_path=tmp_path / "s.json")
    qtbot.addWidget(w)
    qtbot.waitUntil(lambda: w.ui.comboBox_instance.count() == 1, timeout=3000)
    assert w.program_rows()[0].label == "FFI" and not w.program_rows()[0].ticked
    assert w.program_rows()[1].ticked  # CAL next to the workspace
