"""Main window: composed from the mixins, all sharing one `self.ui` built from main_window.ui.

This module owns the state the mixins share (settings, adapter, debug context, worker
registry, closing guard), the Setting tab (profile, folders, GitLab connection, winIDEA),
the GitLab connection the parts use, the Checkout popup, the theme, restoring the last
session and the shutdown path. The tables are PartRowsMixin's, the Choose… popup is
SourceDialogMixin's, Flash and Load to winIDEA are FlashMixin's.
"""
from __future__ import annotations

import base64
import dataclasses
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QByteArray, QEvent, QThreadPool
from PySide6.QtWidgets import QApplication, QFileDialog, QLabel, QMainWindow, QMessageBox

from wflash import APP_AUTHOR, DISPLAY_VERSION
from wflash.core.bench_switch import BENCHES, DEFAULT_BENCH, DEFAULT_ECU, ecu_label, ecus_of, wiring_text
from wflash.core.debug_bundle import DebugContext
from wflash.core.errors import CancelledError, GitLabError, ProfileError, WFlashError
from wflash.core.gitlab_client import GitLabClient
from wflash.core.gitlab_url import split_gitlab_url
from wflash.core.logging_setup import get_logger, redact, register_secret
from wflash.core.profile import Profile, list_profiles, load_profile
from wflash.core.settings import AppSettings, default_cache_dir, get_token, set_token
from wflash.core.winidea_adapter import WinIDEAAdapter
from wflash.gui.bench_strip import BenchStripMixin
from wflash.gui.checkout_dialog import CheckoutDialog
from wflash.gui.flash_mixin import FlashMixin
from wflash.gui.log_panel import LogPanelMixin
from wflash.gui.menu_actions import MenuActionsMixin
from wflash.gui.part_controller import PartController
from wflash.gui.part_rows import PartRowsMixin
from wflash.gui.source_dialog import SourceDialogMixin
from wflash.gui.style import apply_theme, repolish
from wflash.gui.ui_main_window import Ui_MainWindow
from wflash.gui.workers import WorkerRegistry

log = get_logger("ui")

# Bounded wait in closeEvent: long enough for a cancelled flash or Load to disconnect, short
# enough that a hung worker cannot freeze the app forever (threading rule 3).
CLOSE_TIMEOUT_S = 15.0

ClientFactory = Callable[[AppSettings], GitLabClient]


def default_client_factory(settings: AppSettings) -> GitLabClient:
    """Called on a worker thread: builds a client from the settings and the keyring token."""
    host = split_gitlab_url(settings.gitlab_url)[0]
    token = get_token(settings.gitlab_url)
    if not host or not token:
        raise GitLabError(
            "GitLab URL or token is not configured",
            hint="Enter the GitLab URL and a Personal Access Token (scope read_api) in the Setting tab.",
        )
    # Always verified, against the system certificate store (wflash.core.system_certs).
    return GitLabClient(host, token)


class MainWindow(PartRowsMixin, SourceDialogMixin, FlashMixin, LogPanelMixin, MenuActionsMixin, BenchStripMixin,
                 QMainWindow):
    def __init__(
        self,
        settings: AppSettings,
        adapter: WinIDEAAdapter,
        client_factory: ClientFactory = default_client_factory,
        log_file: Path | None = None,
        settings_path: Path | None = None,
        pool: QThreadPool | None = None,
    ) -> None:
        super().__init__()
        self.ui = Ui_MainWindow()
        self.ui.setupUi(self)
        self.setWindowTitle(f"WFlash v{DISPLAY_VERSION}")  # the version only exists at runtime
        self.settings = settings
        self.adapter = adapter
        self.log_file = log_file
        self._client_factory = client_factory
        self._settings_path = settings_path
        self.ctx = DebugContext()
        self.profile: Profile | None = None
        self._closing = False
        self._close_in_progress = False  # re-entrancy guard for closeEvent
        self._pool = pool or QThreadPool(self)
        self._workers = WorkerRegistry(self._pool, self)  # main thread, in __init__ (rule 6)

        self._init_log_panel()  # first, so the other parts' start-up is logged
        self._init_flash()  # before the rows: they ask flash_active()
        self._init_part_rows()
        self._init_source_dialog()
        self._init_status_bar()
        self._init_menu()
        self._side_progress = False
        self._parts_flashing = False
        # One popup each for the window's whole life, built here on the GUI thread: they are
        # never deleted while one of their workers could still report (threading rules 1, 4, 6).
        self._checkout_part: PartController | None = None
        self._checkout_dialog = CheckoutDialog(self)
        self._checkout_dialog.checkedOut.connect(self._on_checked_out)
        self._checkout_dialog.activity.connect(self._on_checkout_activity)
        self.ui.comboBox_profile.currentIndexChanged.connect(self._on_profile_selected)
        self.ui.pushButton_reloadProfiles.clicked.connect(self.reload_profiles)
        self._init_setting_tab()
        self._init_bench_strip()

        self._restore_window()
        self.reload_profiles()
        self.refresh_instances()
        self._update_flash_controls()

    def _init_status_bar(self) -> None:
        # Designer cannot put widgets into a status bar; these two are fixed text.
        self.label_version = QLabel(f"Version: v{DISPLAY_VERSION}")
        self.label_author = QLabel(f"Author: {APP_AUTHOR}")
        self.statusBar().addWidget(self.label_version)
        self.statusBar().addPermanentWidget(self.label_author)

    # -- shared helpers -------------------------------------------------------------
    def show_error(self, exc: BaseException) -> None:
        text = redact(str(exc))
        hint = getattr(exc, "hint", "")
        if hint:
            text += f"\n\n{redact(hint)}"  # the detail is in the log and the debug bundle
        QMessageBox.critical(self, "WFlash error", text)

    def _save_settings(self) -> None:
        try:
            self.settings.save(self._settings_path)
        except OSError as exc:
            log.warning("Cannot save settings: %s", exc)

    def gitlab_url(self) -> str:
        profile_url = self.profile.gitlab.url if self.profile is not None else None
        return self.settings.gitlab_url_for(self.settings.last_profile, profile_url)

    def gitlab_settings(self) -> AppSettings:
        """A copy for a worker, carrying the effective GitLab URL of the current profile."""
        return dataclasses.replace(self.settings, gitlab_url=self.gitlab_url())

    def current_build(self):
        """The build variant chosen in the FFI Choose… popup; the profile's first one by default."""
        profile = self.profile
        if profile is None or not profile.builds:
            return None
        name = self.settings.last_build.get(self.settings.last_profile, "")
        try:
            return profile.build(name) if name else profile.builds[0]
        except ProfileError:
            log.warning("Unknown build variant %r saved for %s; using %s", name, profile.name, profile.builds[0].name)
            return profile.builds[0]

    # -- parts ------------------------------------------------------------------------
    def source_busy(self) -> bool:
        """A part, the Checkout popup or the Choose… popup is talking to GitLab or git."""
        return (any(part.busy() for part in self.parts.values()) or self._checkout_dialog.busy()
                or self._source_dialog.busy())

    def loaded_artifact_folders(self) -> list[Path]:
        """Every part's loaded download-folder entries: a part's load never prunes them."""
        return [folder for part in self.parts.values() for folder in part.loaded_folders()]

    def _watch_parts(self) -> None:
        """Their downloads and pipeline waits on the Flash bar while no flash runs (spec 4.4)."""
        for part in self.parts.values():
            part.progress.connect(self._on_part_progress)
            part.busyChanged.connect(self._on_parts_busy_changed)

    def retry_parts(self) -> None:
        """The GitLab connection changed: let every part try its load again."""
        for part in self.parts.values():
            part.retry()
            part.load_for_target()

    def sync_parts_flashing(self) -> None:
        """A part that was asked to load during a flash loads once the flash ends."""
        flashing = self.flash_active()
        if flashing != self._parts_flashing:
            self._parts_flashing = flashing  # first: set_flashing may redraw, which comes back here
            for part in self.parts.values():
                part.set_flashing(flashing)

    def open_checkout_for(self, part: PartController, path: Path) -> None:
        self._checkout_part = part
        self._checkout_dialog.prepare(path, part.full_project(), part.label)
        self._checkout_dialog.open()  # window-modal: nothing else can start while it is open

    def _on_checked_out(self) -> None:
        part = self._checkout_part
        if part is not None and not self._closing:
            part.refresh_repo()

    def _on_part_progress(self, percent, text: str) -> None:
        if self._closing:
            return
        self.refresh_loading_cells()  # the part's File cell shows its own percent
        if self.flash_active():
            return
        self._side_progress = True
        self.show_side_progress(percent, text)

    def _on_checkout_activity(self, text: str) -> None:
        if self._closing or self.flash_active():
            return
        if text:
            self._side_progress = True
            self.show_side_progress(None, text)
        else:
            self._on_parts_busy_changed()

    def _on_parts_busy_changed(self) -> None:
        if self._closing:
            return
        if self._side_progress and not self.source_busy() and not self.flash_active():
            self._side_progress = False
            self.clear_side_progress()
        self._update_flash_controls()

    # -- Setting tab ------------------------------------------------------------------
    def _init_setting_tab(self) -> None:
        """Every field saves when it is left (no OK button); the checkboxes save on toggle."""
        ui = self.ui
        s = self.settings
        ui.lineEdit_downloadDir.setText(s.cache_dir)
        ui.lineEdit_downloadDir.setPlaceholderText(f"Default: {default_cache_dir()}")
        ui.label_settingError.setVisible(False)
        ui.lineEdit_downloadDir.editingFinished.connect(self._on_download_dir_edited)
        ui.pushButton_browseDownloadDir.clicked.connect(self._browse_download_dir)
        ui.lineEdit_gitlabUrl.editingFinished.connect(self._on_gitlab_url_edited)
        ui.lineEdit_token.editingFinished.connect(self._on_token_edited)
        for box, name in ((ui.checkBox_reset, "reset_target"), (ui.checkBox_run, "run_after_reset"),
                          (ui.checkBox_verifyFlash, "verify_samples")):
            box.setChecked(getattr(s, name))
            box.toggled.connect(self._on_after_flash_toggled)
        self._init_bench_settings()

    def _init_bench_settings(self) -> None:
        """Bench power (Switch Debugger). The Bench items come from the .ui in the order of BENCHES;
        the ECU items follow the bench (logic-driven text). Every change saves."""
        ui = self.ui
        s = self.settings
        if s.bench_name not in BENCHES:
            log.warning("Unknown bench %r in the settings; using %s", s.bench_name, DEFAULT_BENCH)
            s.bench_name = DEFAULT_BENCH
        if s.bench_ecu not in ecus_of(s.bench_name):
            s.bench_ecu = DEFAULT_ECU
        ui.checkBox_benchEnabled.setChecked(s.bench_enabled)
        ui.comboBox_benchName.setCurrentIndex(list(BENCHES).index(s.bench_name))
        self._fill_bench_ecus(s.bench_name)
        ui.comboBox_benchEcu.setCurrentIndex(s.bench_ecu)
        ui.checkBox_benchEnabled.toggled.connect(self._on_bench_edited)
        ui.comboBox_benchName.currentIndexChanged.connect(self._on_bench_edited)
        ui.comboBox_benchEcu.currentIndexChanged.connect(self._on_bench_edited)

    def _fill_bench_ecus(self, bench: str) -> None:
        """The ECU items are fixed ("ECU 0", "ECU 1"); the Wiring line follows the bench and ECU."""
        ecu = self.settings.bench_ecu  # the combo may not show the saved ECU yet at start-up
        self.ui.label_benchWiring.setText(wiring_text(bench, ecu if ecu in ecus_of(bench) else DEFAULT_ECU))

    def _on_bench_edited(self, *_args) -> None:
        ui = self.ui
        s = self.settings
        before = s.bench_name, s.bench_ecu, s.bench_enabled
        s.bench_enabled = ui.checkBox_benchEnabled.isChecked()
        s.bench_name = list(BENCHES)[ui.comboBox_benchName.currentIndex()]
        s.bench_ecu = ui.comboBox_benchEcu.currentIndex()
        self._fill_bench_ecus(s.bench_name)
        if (s.bench_name, s.bench_ecu, s.bench_enabled) == before:
            return
        self._save_settings()
        if (s.bench_name, s.bench_ecu) != before[:2]:
            self.bench_forget()  # what was sent to the old ECU says nothing about this one
        if s.bench_enabled:
            log.info("Bench control: %s, %s", s.bench_name, ecu_label(s.bench_ecu, s.bench_name))
            self.read_bench_power()
        self.refresh_bench_strip()
        self._update_flash_controls()

    def _setting_error(self, text: str) -> None:
        self.ui.label_settingError.setText(text)
        self.ui.label_settingError.setVisible(bool(text))

    def _on_download_dir_edited(self, *_args) -> None:
        text = self.ui.lineEdit_downloadDir.text().strip()
        if text and not Path(text).is_dir():
            self._setting_error(f"Download folder not found: {text}")
            return
        self._setting_error("")
        if text != self.settings.cache_dir:
            self.settings.cache_dir = text
            self._save_settings()
            log.info("Download folder: %s", self.settings.resolved_cache_dir())

    def _browse_download_dir(self, *_args) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Download folder", str(self.settings.resolved_cache_dir()))
        if folder:
            self.ui.lineEdit_downloadDir.setText(folder)
            self._on_download_dir_edited()

    def _show_gitlab_connection(self) -> None:
        url = self.gitlab_url()
        self.ui.lineEdit_gitlabUrl.setText(url)
        self.ui.lineEdit_token.setText(get_token(url) or "" if url else "")

    def _on_gitlab_url_edited(self, *_args) -> None:
        text = self.ui.lineEdit_gitlabUrl.text().strip().rstrip("/")
        if text and not text.startswith(("http://", "https://")):
            self._setting_error("Enter the GitLab URL with https://")
            return
        self._setting_error("")
        profile_file = self.settings.last_profile
        default = (self.profile.gitlab.url or "") if self.profile is not None else ""
        urls = self.settings.gitlab_urls
        if not text or text == default.rstrip("/"):
            urls.pop(profile_file, None)
        else:
            urls[profile_file] = text
        self._save_settings()
        self._show_gitlab_connection()
        self.retry_parts()

    def _on_token_edited(self, *_args) -> None:
        token = self.ui.lineEdit_token.text().strip()
        url = self.gitlab_url()
        if not token or not url or token == (get_token(url) or ""):
            return
        register_secret(token)
        try:
            set_token(url, token)
        except WFlashError as exc:
            self.show_error(exc)
            return
        log.info("Token stored in the system keyring")
        self.retry_parts()

    def _on_after_flash_toggled(self, *_args) -> None:
        ui = self.ui
        self.settings.reset_target = ui.checkBox_reset.isChecked()
        self.settings.run_after_reset = ui.checkBox_run.isChecked()
        self.settings.verify_samples = ui.checkBox_verifyFlash.isChecked()
        self._save_settings()

    # -- last session ----------------------------------------------------------------
    def _restore_window(self) -> None:
        if self.settings.window_geometry:
            try:
                self.restoreGeometry(QByteArray(base64.b64decode(self.settings.window_geometry)))
            except (ValueError, TypeError):
                log.warning("Ignoring a saved window geometry that cannot be read")
        tabs = self.ui.tabWidget_main
        if 0 <= self.settings.last_tab < tabs.count():
            tabs.setCurrentIndex(self.settings.last_tab)
        self.ui.action_darkMode.setChecked(self.settings.dark_mode)

    def _remember_window(self) -> None:
        self.settings.window_geometry = base64.b64encode(bytes(self.saveGeometry())).decode("ascii")
        self.settings.last_tab = self.ui.tabWidget_main.currentIndex()
        self._save_settings()

    # -- profiles -------------------------------------------------------------------
    def reload_profiles(self, *_args) -> None:
        directory = self.settings.resolved_profiles_dir()
        paths = list_profiles(directory)
        combo = self.ui.comboBox_profile
        combo.blockSignals(True)
        combo.clear()
        names = {path: _display_name(path) for path in paths}
        for path in paths:
            name = names[path]
            if list(names.values()).count(name) > 1:
                name = f"{name} ({path.name})"
            combo.addItem(name, str(path))
        if paths:
            index = next((i for i, p in enumerate(paths) if p.name == self.settings.last_profile), 0)
            combo.setCurrentIndex(index)
        combo.blockSignals(False)
        # One profile (SUZ05 today): nothing to choose, so the row is hidden; it comes back with a second one.
        for widget in (self.ui.label_profile, combo, self.ui.pushButton_reloadProfiles):
            widget.setVisible(len(paths) != 1)
        if not paths:
            log.warning("No profiles found in %s", directory)
        self._on_profile_selected()

    def _on_profile_selected(self, *_args) -> None:
        data = self.ui.comboBox_profile.currentData()
        self.profile = None
        if data is None:
            self.configure_part_rows()  # no profile: no parts, empty tables
            return
        path = Path(data)
        self.ctx.profile_path = path  # before loading: a bundle after a ProfileError needs the broken file
        try:
            profile = load_profile(path)
        except ProfileError as exc:
            log.error("%s", exc)
            self.ctx.add_error(exc)
            self.configure_part_rows()
            self.show_error(exc)
            return
        self.profile = profile
        self.settings.last_profile = path.name
        self._save_settings()
        self._show_gitlab_connection()
        self.configure_part_rows()
        self._watch_parts()
        log.info("Profile loaded: %s (%s)", profile.name, path)

    # -- theme ------------------------------------------------------------------------
    def apply_dark_mode(self, dark: bool) -> None:
        """Switch the theme now: application stylesheet plus the colours code paints itself."""
        apply_theme(QApplication.instance(), dark)
        self.rebuild_part_rows()  # the changed-offset colour is painted by code
        self.refresh_log_theme()
        repolish(self.ui.pushButton_flash)
        repolish(self.ui.pushButton_loadWinidea)
        repolish(self.ui.progressBar_flash)
        log.info("Theme: %s", "dark" if dark else "light")

    def changeEvent(self, event) -> None:
        # Coming back to WFlash (from a terminal or an IDE): local files may have gone, a
        # repository may have moved. Never during a flash (part_rows_window_activated checks).
        if event.type() == QEvent.Type.ActivationChange and self.isActiveWindow() and not self._closing:
            self.part_rows_window_activated()
        super().changeEvent(event)

    # -- shutdown -------------------------------------------------------------------
    def closeEvent(self, event) -> None:
        if self._close_in_progress:
            event.ignore()  # a nested close() from inside the wait's event pumping
            return
        if self.flash_active() and not self._closing:
            text = (
                "The flash is being programmed and cannot be interrupted. Quitting now could leave "
                "the ECU with erased flash. Quit anyway?"
                if self.flash_locked()
                else "A flash or Load to winIDEA is in progress. Cancel it and quit? winIDEA keeps the "
                "file list WFlash wrote so far."
            )
            answer = QMessageBox.question(self, "WFlash", text)
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        # Threading rule 4: the guards go up before anything is cancelled, so completion
        # signals still queued are settled by the slots instead of starting more work.
        self._closing = True
        self._close_in_progress = True
        # The wait below pumps events and the menu bar is outside the central widget: no
        # shortcut (Ctrl+E file dialog, F5, Tools…) may start anything while it runs.
        self.lock_menus()
        self._remember_window()
        self._source_dialog.abort_for_close()
        for part in self.parts.values():
            part.abort()
        self._checkout_dialog.abort_for_close()
        flash_key = self._flash_key
        # The wait pumps events: lock the UI so no modal dialog (Preferences, file dialogs)
        # can open nested inside it and break the bound.
        self.centralWidget().setEnabled(False)
        self.statusBar().showMessage("Closing — waiting for the work in progress to stop…")
        self._workers.cancel_all()
        if not self._workers.wait_idle(CLOSE_TIMEOUT_S):
            keys = self._workers.abandon_running()
            log.critical(
                "Workers still running after %.0f s: %s. If a flash was running, check the "
                "winIDEA download/symbol file list before flashing again.",
                CLOSE_TIMEOUT_S,
                keys,
            )
            if flash_key is not None and flash_key in keys:
                QMessageBox.warning(
                    self,
                    "WFlash — flash still running",
                    "The flash did not stop in time. winIDEA may still be writing the file list or "
                    "programming — check the download/symbol file list in winIDEA before flashing again.",
                )
        for dialog in (self._source_dialog, self._checkout_dialog):
            if dialog.isVisible():
                dialog.reject()  # their workers were cancelled and waited for above
        exc, self._flash_error_during_close = self._flash_error_during_close, None
        if exc is not None:
            # _on_flash_failed only stored it (no dialogs while closing); record it now.
            self.ctx.add_error(exc)
            if isinstance(exc, CancelledError):
                log.warning("Flash cancelled by closing; winIDEA keeps the file list WFlash wrote")
            else:
                log.error("Flash error while closing: %s", exc)
        self._detach_log_panel()
        self.hide_tray()
        super().closeEvent(event)


def _display_name(path: Path) -> str:
    """The profile's own name for the Profile list; the file name if it cannot be read."""
    try:
        return load_profile(path).name
    except ProfileError:
        return path.stem
