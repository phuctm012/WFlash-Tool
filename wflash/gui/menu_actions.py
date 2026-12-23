"""Menu bar mixin: File, View, Tools, Help (spec 2026-11-09, 3.1 and 4.7), and notifications.

The menus and actions live in main_window.ui; this mixin connects them. Tools run on the
worker pool like everything that talks to GitLab or winIDEA, and never while a flash runs.
Check winIDEA cores is read only: connect, `core_states()`, disconnect.

Notifications (spec 4.9): a tray message and a flashing taskbar entry, only when the
window is not the active one. The tray icon is built on the GUI thread in `_init_menu`
and shown only for the message.

Tools > Restore winIDEA files… writes a backup of winIDEA's file lists (taken before WFlash
wrote them) back into winIDEA, in the worker "tools-restore". It never programs.

Host contract: `self.ui`, `self.settings`, `self.adapter`, `self.profile`, `self._workers`,
`self._closing`, `self.flash_active()`, `self.selected_instance()`, `self.gitlab_settings()`,
`self.parts`, `self.export_bundle`, `self.apply_dark_mode()`, `self.refresh_instances()`,
`self.log_file`, `self._client_factory`, `self._save_settings()`, `self.show_error()`,
`self.rebuild_part_rows()`.
"""
from __future__ import annotations

import sys
from functools import partial
from pathlib import Path, PureWindowsPath

from PySide6.QtCore import QUrl
from PySide6.QtGui import QAction, QDesktopServices
from PySide6.QtWidgets import QApplication, QInputDialog, QMessageBox, QSystemTrayIcon

from wflash import APP_AUTHOR, DISPLAY_VERSION
from wflash.core.backups import BackupStore
from wflash.core.bench_switch import BenchSwitch, ecu_label
from wflash.core.debug_bundle import collect_env_info
from wflash.core.errors import BenchSwitchError, GitLabError
from wflash.core.flash_history import history_path
from wflash.core.flash_workflow import restore_file_list
from wflash.core.gitlab_url import project_path, split_gitlab_url
from wflash.core.logging_setup import default_log_dir, get_logger
from wflash.core.winidea_adapter import just_powered_on_text
from wflash.gui.style import RESOURCES_DIR, app_icon
from wflash.gui.workers import WorkerContext

log = get_logger("ui.menu")

USER_GUIDE = RESOURCES_DIR / "help" / "user_guide.html"
TOOLS_PREFIX = "tools-"
RESTORE_TITLE = "Restore winIDEA files"
RESTORE_QUESTION = "Write this list into winIDEA? Nothing is programmed."


class MenuActionsMixin:
    def _init_menu(self) -> None:
        ui = self.ui
        ui.action_exportBundle.triggered.connect(self._on_export_bundle_clicked)
        ui.action_openHistory.triggered.connect(self.open_flash_history)
        ui.action_openLogFolder.triggered.connect(self.open_log_folder)
        ui.action_openDownloadFolder.triggered.connect(self.open_download_folder)
        ui.action_exit.triggered.connect(self.close)  # the normal closeEvent: asks while flashing
        ui.action_darkMode.toggled.connect(self._on_dark_mode_toggled)
        for action, tab in ((ui.action_tabFlash, ui.tab_flash), (ui.action_tabSetting, ui.tab_setting)):
            action.triggered.connect(partial(self._show_tab, tab))
        ui.action_testGitlab.triggered.connect(self.test_gitlab_connection)
        ui.action_checkCores.triggered.connect(self.check_winidea_cores)
        ui.action_refreshInstances.triggered.connect(self.refresh_instances)
        ui.action_restoreFiles.triggered.connect(self.restore_winidea_files)
        ui.action_powerCycle.triggered.connect(self.power_cycle_ecu)
        ui.action_jtagConnect.triggered.connect(self.connect_jtag)
        ui.action_jtagDisconnect.triggered.connect(self.disconnect_jtag)
        ui.action_userGuide.triggered.connect(self.open_user_guide)
        ui.action_about.triggered.connect(self.show_about)
        self._tray: QSystemTrayIcon | None = None
        if QSystemTrayIcon.isSystemTrayAvailable():
            self._tray = QSystemTrayIcon(app_icon(), self)

    def lock_menus(self) -> None:
        """Closing: every menu action off for good (Exit included: closeEvent ignores nested closes)."""
        self.ui.menuBar_main.setEnabled(False)
        for action in self.findChildren(QAction):
            action.setEnabled(False)

    # -- File --------------------------------------------------------------------------
    def _open(self, path: Path, what: str) -> bool:
        if not path.exists():
            log.warning("%s not found: %s", what, path)
            return False
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
        return True

    def open_flash_history(self, *_args) -> None:
        if not self._open(history_path(), "Flash history"):
            log.info("No flash history yet: it is written after the first flash.")

    def open_log_folder(self, *_args) -> None:
        folder = Path(self.log_file).parent if self.log_file else default_log_dir()
        self._open(folder, "Log folder")

    def open_download_folder(self, *_args) -> None:
        folder = self.settings.resolved_cache_dir()
        folder.mkdir(parents=True, exist_ok=True)
        self._open(folder, "Download folder")

    # -- View --------------------------------------------------------------------------
    def _on_dark_mode_toggled(self, checked: bool) -> None:
        if checked == self.settings.dark_mode:
            return
        self.settings.dark_mode = checked
        self._save_settings()
        self.apply_dark_mode(checked)

    def _show_tab(self, tab, *_args) -> None:
        tabs = self.ui.tabWidget_main
        index = tabs.indexOf(tab)
        if tabs.isTabVisible(index):
            tabs.setCurrentIndex(index)

    # -- Tools -------------------------------------------------------------------------
    def tools_busy(self) -> bool:
        return self._workers.has_running(TOOLS_PREFIX)

    def test_gitlab_connection(self, *_args) -> None:
        if self.flash_active() or self._closing or self.tools_busy():
            return
        settings = self.gitlab_settings()
        project = ""
        if self.profile is not None:
            part = next(iter(self.parts.values()), None)  # FFI first: the profile's order
            project = part.full_project() if part is not None else project_path(
                split_gitlab_url(settings.gitlab_url)[1], self.profile.gitlab.project)
        log.info("Testing the GitLab connection to %s…", split_gitlab_url(settings.gitlab_url)[0] or "(no URL)")
        self._workers.start(
            f"{TOOLS_PREFIX}gitlab", partial(_test_gitlab, self._client_factory, settings, project),
            on_succeeded=self._on_gitlab_tested, on_failed=self._on_tool_failed, on_finished=self._on_tool_finished,
        )

    def _on_gitlab_tested(self, _key: str, text: str) -> None:
        if not self._closing:
            log.info("GitLab connection works: %s", text)

    def check_winidea_cores(self, *_args) -> None:
        if self.flash_active() or self._closing or self.tools_busy() or self._workers.is_running(self._instances_key):
            return  # one caller of the adapter at a time
        instance = self.selected_instance()
        if instance is None:
            log.warning("Check winIDEA cores: no winIDEA instance selected (Setting tab)")
            return
        self._workers.start(
            f"{TOOLS_PREFIX}cores", partial(_check_cores, self.adapter, instance["instance_id"]),
            on_succeeded=self._on_cores_checked, on_failed=self._on_tool_failed, on_finished=self._on_tool_finished,
        )
        self._update_flash_controls()

    def _on_cores_checked(self, _key: str, states) -> None:
        if self._closing:
            return
        summary = ", ".join(f"{name} {text}" for name, text in states)
        if just_powered_on_text([text for _name, text in states]):
            log.info("winIDEA cores: %s. ECU just powered on: ready to flash.", summary)
        elif any(text.upper() == "NOT ACCESSIBLE" for _name, text in states):
            log.warning("winIDEA cores: %s. Power-cycle the ECU (Tools > Power-cycle ECU) before flashing.", summary)
        else:
            log.info("winIDEA cores: %s", summary)

    def restore_winidea_files(self, *_args) -> None:
        """Choose a backup, confirm, write it into winIDEA. Never while a flash, a Load or a tool runs."""
        if self._closing:
            return
        if self.flash_active() or self.tools_busy() or self._workers.is_running(self._instances_key):
            log.warning("Restore winIDEA files: wait until the flash or the tool in progress has finished.")
            return
        instance = self.selected_instance()
        if instance is None:
            log.warning("Restore winIDEA files: no winIDEA instance selected (Setting tab)")
            return
        store = BackupStore(self.settings.resolved_cache_dir() / "winidea_backups")
        backups = store.list()
        if not backups:
            log.info("No backup of the winIDEA file lists yet: WFlash makes one before it first writes them.")
            return
        items = [f"{b.saved_at} \u00b7 {PureWindowsPath(b.workspace).name} \u00b7 {b.downloads} download rows"
                 for b in backups]
        items = [f"{text} (#{n + 1})" if items.count(text) > 1 else text for n, text in enumerate(items)]
        item, ok = QInputDialog.getItem(self, RESTORE_TITLE, "Backup (newest first):", items, 0, False)
        if not ok or item not in items:
            return
        backup = backups[items.index(item)]
        if QMessageBox.question(self, RESTORE_TITLE, RESTORE_QUESTION) != QMessageBox.StandardButton.Yes:
            return
        # The two dialogs pumped events: something may have started meanwhile, and the
        # instance list may have changed.
        if self._closing:
            return
        if self.flash_active() or self.tools_busy() or self._workers.is_running(self._instances_key):
            log.warning("Restore winIDEA files: wait until the flash or the tool in progress has finished.")
            return
        instance = self.selected_instance()
        if instance is None:
            log.warning("Restore winIDEA files: no winIDEA instance selected (Setting tab)")
            return
        log.info("Restoring the winIDEA file lists from the backup of %s (%s)…", backup.saved_at, backup.workspace)
        self._workers.start(
            f"{TOOLS_PREFIX}restore", partial(_restore, self.adapter, instance["instance_id"], store, backup.path),
            on_succeeded=self._on_restored, on_failed=self._on_restore_failed, on_finished=self._on_tool_finished,
        )
        self._update_flash_controls()

    def _on_restored(self, _key: str, name: str) -> None:
        if self._closing:
            return
        log.info("Restored the winIDEA file lists of %s; nothing was programmed", name)
        self.statusBar().showMessage("winIDEA file lists restored", 10000)
        self.rebuild_part_rows()  # the Step line's "not loaded into winIDEA yet" follows

    def _on_restore_failed(self, key: str, exc: BaseException) -> None:
        if self._closing:
            return
        self._on_tool_failed(key, exc)
        self.show_error(exc)

    # Switch Debugger (bench power and JTAG). The worker owns the TCP calls; each takes about 4 s.
    def power_cycle_ecu(self, *_args) -> None:
        self._start_bench("power cycle", _power_cycle, "power")

    def switch_bench_power(self, on: bool) -> None:
        """The Power button of the bench strip: on or off, and it stays so (user, 2026-12-23)."""
        self._start_bench(f"power {'on' if on else 'off'}", partial(_switch_power, on), "power", "on" if on else "off")

    def connect_jtag(self, *_args) -> None:
        self._start_bench("connect JTAG", partial(_switch_jtag, True), "jtag", "on")

    def disconnect_jtag(self, *_args) -> None:
        self._start_bench("disconnect JTAG", partial(_switch_jtag, False), "jtag", "off")

    def _start_bench(self, what: str, job, kind: str = "", result: str = "on") -> None:
        if self.flash_active() or self._closing or self.tools_busy():
            return  # never while a flash runs: power off during programming empties the flash
        if not self.settings.bench_enabled:
            log.warning("Switch Debugger is off: turn it on in the Setting tab")
            return
        try:
            switch = BenchSwitch(self.settings.bench_config())
        except BenchSwitchError as exc:
            self._on_tool_failed("", exc)
            return
        log.info("Switch Debugger: %s, %s, %s…", what, self.settings.bench_name,
                 ecu_label(self.settings.bench_ecu, self.settings.bench_name))
        self._bench_pending = (kind, result)
        self._workers.start(
            f"{TOOLS_PREFIX}bench", partial(job, switch),
            on_succeeded=self._on_bench_done, on_failed=self._on_bench_failed, on_finished=self._on_tool_finished,
        )
        self._show_bench_busy(kind)
        self._update_flash_controls()

    def _show_bench_busy(self, kind: str) -> None:
        note = getattr(self, "bench_note_power" if kind == "power" else "bench_note_jtag", None)
        if note is not None and kind:
            note("busy")

    def _on_bench_done(self, _key: str, text: str) -> None:
        if self._closing:
            return
        log.info("%s", text)
        kind, result = getattr(self, "_bench_pending", ("", ""))
        if kind == "power":
            self.bench_note_power(result)  # "on" after a power cycle: it always ends with the power on
        elif kind == "jtag":
            self.bench_note_jtag(result)

    def _on_bench_failed(self, key: str, exc: BaseException) -> None:
        if self._closing:
            return
        kind, _result = getattr(self, "_bench_pending", ("", ""))
        if kind == "power" and hasattr(self, "bench_note_power"):
            self.bench_note_power("unknown")
        elif kind == "jtag" and hasattr(self, "bench_note_jtag"):
            self.bench_note_jtag("unknown")
        self._on_tool_failed(key, exc)

    def _on_tool_failed(self, _key: str, exc: BaseException) -> None:
        if self._closing:
            return
        hint = getattr(exc, "hint", "")
        log.error("%s%s", exc, f" (hint: {hint})" if hint else "")

    def _on_tool_finished(self, _key: str) -> None:
        if not self._closing:
            self._update_flash_controls()

    # -- Help --------------------------------------------------------------------------
    def open_user_guide(self, *_args) -> None:
        if not self._open(USER_GUIDE, "User guide"):
            log.error("The user guide is missing from this installation: %s", USER_GUIDE)

    def show_about(self, *_args) -> None:
        env = collect_env_info()
        info = getattr(self, "ctx", None)
        winidea = info.adapter_info.get("winidea_version", "-") if info is not None else "-"
        QMessageBox.about(
            self, "About WFlash",
            f"<b>WFlash v{DISPLAY_VERSION}</b><br>Flashes SAF85xx firmware from GitLab CI through winIDEA.<br><br>"
            f"isystem.connect: {env.get('isystem.connect', '-')}<br>winIDEA: {winidea}<br>"
            f"Python: {sys.version.split()[0]}<br>PySide6: {env.get('PySide6', '-')}<br><br>Author: {APP_AUTHOR}",
        )

    # -- notifications -----------------------------------------------------------------
    def notify(self, text: str) -> None:
        """Tell the user something finished, only when they are looking elsewhere (spec 4.9)."""
        if self._closing or self.isActiveWindow():
            return
        QApplication.alert(self)
        if self._tray is not None:
            self._tray.show()
            self._tray.showMessage("WFlash", text, app_icon(), 8000)
        log.info("Notified: %s", text)

    def hide_tray(self) -> None:
        if getattr(self, "_tray", None) is not None:
            self._tray.hide()


def _test_gitlab(client_factory, settings, project: str, _ctx: WorkerContext) -> str:
    """One read-only API call with the URL and token of the Setting tab: the profile's project."""
    if not project:
        raise GitLabError("No project to test with.", hint="Select a profile in the Setting tab first.")
    client = client_factory(settings)
    project_id = client.get_project_id(project)
    return f"project {project} (id {project_id})"


def _power_cycle(switch: BenchSwitch, ctx: WorkerContext) -> str:
    """Power off, wait, power on, wait for the boot. The power always comes back on, even on cancel."""
    switch.power_cycle(is_cancelled=lambda: ctx.cancel.cancelled)
    if ctx.cancel.cancelled:
        return "ECU power is on again (power cycle cut short)."
    return "ECU power-cycled. Check winIDEA cores before flashing."


def _switch_power(on: bool, switch: BenchSwitch, _ctx: WorkerContext) -> str:
    switch.power(on)
    return "ECU power is on." if on else "ECU power is off."


def _switch_jtag(connected: bool, switch: BenchSwitch, _ctx: WorkerContext) -> str:
    switch.jtag(connected)
    return f"JTAG port {switch.config.jtag_port} connected." if connected else "JTAG disconnected."


def _restore(adapter, instance_id: str, store: BackupStore, path: Path, _ctx: WorkerContext) -> str:
    """Write the backup back, then record it as what winIDEA holds (the next Flash backs up nothing new)."""
    workspace, snap = store.load(path)
    restore_file_list(adapter, instance_id, workspace, snap)
    store.record_written(workspace, snap)
    return PureWindowsPath(workspace).name


def _check_cores(adapter, instance_id: str, _ctx: WorkerContext):
    """Read only: connect, read the core states, disconnect."""
    adapter.connect(instance_id)
    try:
        return adapter.core_states()
    finally:
        adapter.disconnect()
