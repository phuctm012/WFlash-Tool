#!/usr/bin/env python3
"""Headless end-to-end stress test for WFlash (see .claude/skills/stress-test/SKILL.md).

Drives the real MainWindow against FakeWinIDEAAdapter and a fake GitLab network
(tests/gui_stubs.py), chaining many actions in one process: parts chosen in the Choose… popup,
ticks, offsets, local files, Load to winIDEA, Flash, every injected failure and Tools > Restore.
Fails on its own checkpoints AND on Qt threading warnings / uncaught exceptions, which raise no
Python exception in the code under test and would otherwise scroll past in stderr.

    ~/.venvs/wflash/bin/python tools/stress_test.py
    ~/.venvs/wflash/bin/python tools/stress_test.py --list
    ~/.venvs/wflash/bin/python tools/stress_test.py --section rows --section races

Prints `STRESS_RESULT=PASS` or `STRESS_RESULT=FAIL` and the checkpoint count; exit code 0/1.
"""
from __future__ import annotations

import os
import random
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
# The stress test flashes many times: keep its history out of the real flash_history.csv.
# Settings, download folder (with the winIDEA backups) and logs go to per-window temp folders.
os.environ["WFLASH_HISTORY_FILE"] = os.path.join(tempfile.mkdtemp(prefix="wflash_stress_"), "flash_history.csv")

import argparse  # noqa: E402
import copy  # noqa: E402
import faulthandler  # noqa: E402
import json  # noqa: E402
import logging  # noqa: E402
import secrets  # noqa: E402
import shutil  # noqa: E402
import string  # noqa: E402
import subprocess  # noqa: E402
import sys  # noqa: E402
import threading  # noqa: E402
import time  # noqa: E402
import traceback  # noqa: E402
import zipfile  # noqa: E402
from pathlib import Path  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

faulthandler.enable()  # a hard crash still prints every thread's Python stack

from PySide6.QtCore import QEvent, Qt, QtMsgType, qInstallMessageHandler  # noqa: E402
from PySide6.QtGui import QDesktopServices  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialogButtonBox, QFileDialog, QInputDialog, QMessageBox  # noqa: E402

from tests.gui_stubs import (  # noqa: E402
    DEV_PIPELINE_ID,
    FAKE_COMMIT_SHA,
    GITLAB_URL,
    PROJECT,
    PROJECT_ID,
    FakeGitLabSession,
    SessionClientFactory,
    winidea_file_list,
    write_profiles,
)
from wflash.core.fake_adapter import DOWNLOAD_DEFAULTS, SYMBOL_DEFAULTS, FakeWinIDEAAdapter  # noqa: E402
from wflash.core.flash_workflow import KEPT_HINT, MIXED_HINT, Step  # noqa: E402
from wflash.core.gitlab_url import split_gitlab_url  # noqa: E402
from wflash.core.logging_setup import close_file_handler, get_logger, setup_logging  # noqa: E402
from wflash.core.settings import AppSettings  # noqa: E402
from wflash.core.winidea_adapter import DOWNLOADS, symbols_of  # noqa: E402
from wflash.gui import main_window, part_controller, workers  # noqa: E402
from wflash.gui.flash_mixin import LOADED_TEXT  # noqa: E402
from wflash.gui.main_window import MainWindow  # noqa: E402
from wflash.gui.part_controller import COMMIT, LOCAL, MANUAL  # noqa: E402
from wflash.gui.part_rows import CHOOSE, NOT_LOADED_NOTE, OFFSET, S_TICK, TICK  # noqa: E402
from wflash.gui.source_dialog import WORKER_PREFIX  # noqa: E402
from wflash.gui.style import apply_theme  # noqa: E402
from wflash.gui.theme import THEMES, current_theme_name  # noqa: E402

log = get_logger("stress")

# Qt messages that mean a threading bug. Any of them fails the run.
THREADING_PATTERNS = (
    "QThread: Destroyed while thread",
    "Signal source has been deleted",
    "QObject: Cannot create children for a parent that is in a different thread",
    "QObject::killTimer",
    "QObject::startTimer",
    "Timers cannot be",
    "QBasicTimer",
    "Cannot queue arguments",
    "QSocketNotifier: Socket notifiers cannot be enabled or disabled from another thread",
    "QObject::setParent: Cannot set parent",
    "moveToThread",
    "different thread",
    "another thread",
    "outside the GUI thread",
)
POLL_S = part_controller.POLL_S
CANCEL_DELAYS_S = (0.0, 0.005, 0.02, 0.06, 0.15, 0.4)
CLOSE_DELAYS_S = (0.0, 0.05, 0.2)
# A realistic PAT (glpat- + 20 characters), made at run time: never a token literal in the source.
TOKEN = "glpat-" + "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(20))
SUZ_FILE = "suz05.yaml"
URL = f"{GITLAB_URL}/group"  # with a group: the short BM, FBL and HPS project names are joined to it
CAL_NAME = "RAD_SUZ05_CAL_T008_X.sre"
FFI_JOB = "create_ffi_stingray_3p5mb_no_HTSM"
ROLES = ("ffi", "cal", "bm", "fbl", "hps")  # the SUZ05 table order
OLD = "C:\\old\\"


def _download(path: str, enabled: bool = True, offset: str = "0x0") -> dict[str, str]:
    return {**DOWNLOAD_DEFAULTS, "Path": path, "Enabled": "true" if enabled else "false", "Offset": offset}


def _symbol(path: str, load: bool = True) -> dict[str, str]:
    return {**SYMBOL_DEFAULTS, "Path": path, "Load": "true" if load else "false",
            "Options.Elf.LoadCodeFrom": "Program Headers - Virtual"}


def original_lists(kind: str = "normal") -> dict[str, list[dict[str, str]]]:
    """What winIDEA holds before WFlash writes: the first ticks are read from it.

    normal: three download rows (FFI, FBL on, HPS off) and two symbol files (App on, BM off).
    short: one row each, so writing the table adds rows (add_item).
    long: more rows than any table here, so writing removes rows (remove_item)."""
    if kind == "short":
        return {DOWNLOADS: [_download(OLD + "RAD_SUZ05_FFI.s3")], symbols_of("App_M7"): [_symbol(OLD + "Radar_SUZ05_Gen7.elf")]}
    if kind == "long":
        return {DOWNLOADS: [_download(f"{OLD}extra_{n}.s3", n % 2 == 0, f"0x{n * 0x1000:X}") for n in range(9)],
                symbols_of("App_M7"): [_symbol(f"{OLD}extra_{n}.elf", n % 2 == 1) for n in range(6)]}
    return {
        DOWNLOADS: [_download(OLD + "RAD_SUZ05_FFI.s3"), _download(OLD + "Radar_SUZ05_Gen7_FBL.bin", offset="0xF1000"),
                    _download(OLD + "Radar_Platform_Gen7_Hps_SUZ05.cara", False, "0x682000")],
        symbols_of("App_M7"): [_symbol(OLD + "Radar_SUZ05_Gen7.elf"), _symbol(OLD + "Radar_SUZ05_Gen7_BM.elf", False)],
    }


class StressSession(FakeGitLabSession):
    """FakeGitLabSession whose branch pipelines are the developer pipeline (FFI job and `build`),
    so Manual by branch finds the FFI job. Failures and delays apply to it like to every request."""

    def get(self, url, params=None, *args, **kwargs):
        if (url.endswith(f"/projects/{PROJECT_ID}/pipelines") and "ref" in (params or {})
                and self.fail_status is None and not self.connection_error):
            with self._lock:
                self.calls.append(f"/projects/{PROJECT_ID}/pipelines?ref")
            if self.delay_s:
                time.sleep(self.delay_s)
            return self._response(200, [{"id": DEV_PIPELINE_ID, "ref": params["ref"], "status": "success",
                                         "sha": FAKE_COMMIT_SHA, "created_at": "2026-11-08T10:00:00Z"}])
        return super().get(url, params, *args, **kwargs)


class Stress:
    def __init__(self, workdir: Path, log_file: Path, iterations: int) -> None:
        self.workdir = workdir
        self.log_file = log_file
        self.iterations = iterations
        self.checkpoints = 0
        self.failures: list[str] = []
        self.qt_problems: list[str] = []
        self.qt_other: list[str] = []
        self.dialogs: list[tuple[str, str]] = []
        self.questions: list[str] = []
        self.answer = QMessageBox.StandardButton.Yes
        self.pick: int | None = 0  # Restore: the backup chosen in the list (None: the list is cancelled)
        self.picked: list[list[str]] = []
        self.next_file = ""  # what the (patched) file dialogs return
        self._window_count = 0
        self.keyring: dict[str, str] = {GITLAB_URL: TOKEN}
        self.opened: list[str] = []  # files and folders the menus asked the desktop to open
        self.seeds: list[int] = []

    def get_token(self, url: str) -> str | None:
        """Fake keyring lookup like the real one: by host, then by the full URL."""
        if not url:
            return None
        return self.keyring.get(split_gitlab_url(url)[0]) or self.keyring.get(url.rstrip("/"))

    def set_token(self, url: str, token: str) -> None:
        self.keyring[split_gitlab_url(url)[0] or url] = token

    # -- infrastructure ---------------------------------------------------------------
    def check(self, condition: bool, label: str) -> bool:
        self.checkpoints += 1
        if not condition:
            self.failures.append(label)
            print(f"  FAIL: {label}", flush=True)
        return condition

    def pump(self, seconds: float) -> None:
        # Never app.quit() to end a wait (stress-test trap 1): just process events.
        deadline = time.monotonic() + seconds
        while True:
            QApplication.processEvents()
            if time.monotonic() >= deadline:
                return
            time.sleep(0.002)

    def pump_until(self, predicate, timeout_s: float) -> bool:
        deadline = time.monotonic() + timeout_s
        while not predicate():
            if time.monotonic() >= deadline:
                return False
            QApplication.processEvents()
            time.sleep(0.002)
        return True

    def flush_closed_windows(self) -> None:
        """processEvents() never runs deleteLater(): free the windows closed so far, which nothing uses
        any more, or their widgets pile up and every later theme switch restyles all of them."""
        QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def file(self, name: str, data: bytes = b"S0") -> Path:
        """A local file in the work folder (Local parts, local rows)."""
        path = self.workdir / "local" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    # -- git, only inside the work folder -----------------------------------------------
    def git(self, repo: Path, *args: str) -> None:
        repo = Path(repo).resolve()
        if not repo.is_relative_to(self.workdir.resolve()) or repo == self.workdir.resolve():
            raise RuntimeError(f"stress test refused to run git outside its work folder: {repo}")
        subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)

    def commit_file(self, repo: Path, name: str, text: str) -> None:
        self.git(repo, "rev-parse", "--git-dir")  # checks the path before writing anything
        (Path(repo) / name).write_text(text)
        self.git(repo, "add", name)
        self.git(repo, "commit", "-q", "-m", name)

    def make_repo(self, folder: Path) -> Path:
        folder.mkdir(parents=True)
        for args in (("init", "-q", "-b", "main"), ("config", "user.email", "s@example.com"), ("config", "user.name", "S")):
            self.git(folder, *args)
        self.commit_file(folder, "a.c", "1")
        return folder

    # -- windows ----------------------------------------------------------------------
    def new_window(self, label: str, *, session: FakeGitLabSession | None = None, lists=None, ticks=None,
                   local_parts: bool = False, timeout_s: int | None = None, adapter_cls=FakeWinIDEAAdapter,
                   setup=None, wait_ready: bool = True, **adapter_kwargs):
        """SUZ05 (project names of the fake GitLab), its workspace with the CAL file next to it.

        `ticks` saves the ticks of the workspace (else they are read from winIDEA's lists);
        `local_parts`: FFI and FBL from local files, so Flash is ready without GitLab."""
        self.flush_closed_windows()
        self._window_count += 1
        folder = self.workdir / f"window{self._window_count}"
        profiles = folder / "profiles"
        profiles.mkdir(parents=True)
        text = (REPO / "profiles" / SUZ_FILE).read_text(encoding="utf-8")
        text = text.replace("SUZ05_APP_Application_Software-Impl", PROJECT)
        if timeout_s is not None:
            text += f"timeouts:\n  download_s: {timeout_s}\n"
        (profiles / SUZ_FILE).write_text(text, encoding="utf-8")
        workspace = folder / "ws" / "SUZ_7G5_M7.xjrf"
        workspace.parent.mkdir()
        workspace.write_text("<xml/>", encoding="utf-8")
        (workspace.parent / CAL_NAME).write_bytes(b"S0CAL")
        adapter_kwargs.setdefault("download_seconds", 0.2)
        adapter = adapter_cls(workspace=str(workspace), lists=copy.deepcopy(lists or original_lists()), **adapter_kwargs)
        settings = AppSettings(gitlab_url=GITLAB_URL, profiles_dir=str(profiles), cache_dir=str(folder / "cache"),
                               last_profile=SUZ_FILE, gitlab_urls={SUZ_FILE: URL})
        if local_parts:
            for role, name in (("ffi", "RAD_SUZ05_FFI.s3"), ("fbl", "Radar_SUZ05_Gen7_FBL.bin")):
                settings.part_modes[f"{SUZ_FILE}#{role}"] = LOCAL
                settings.part_local[f"{SUZ_FILE}#{role}"] = str(self.file(name))
        if ticks is not None:
            settings.part_ticks[f"{SUZ_FILE}#{workspace}"] = json.dumps(ticks)
        if setup is not None:
            setup(settings, folder)
        window = MainWindow(settings, adapter, client_factory=SessionClientFactory(session or StressSession()),
                            log_file=self.log_file, settings_path=folder / "settings.json")
        window.resize(1280, 820)
        window.show()
        window.stress_workspace = workspace
        window.stress_folder = folder
        self.check(self.pump_until(lambda: window.ui.comboBox_instance.count() == 1, 5.0),
                   f"{label}: fake winIDEA instance listed")
        if wait_ready:
            self.check(self.pump_until(lambda: not window.tools_busy(), 5.0), f"{label}: first ticks settled")
        return window, adapter

    def close_window(self, window, label: str, max_s: float = 5.0) -> None:
        t0 = time.monotonic()
        window.close()
        elapsed = time.monotonic() - t0
        self.check(elapsed < max_s, f"{label}: close() took {elapsed:.2f}s (deadlock?)")
        self.check(window._workers.running_keys() == [], f"{label}: no worker left running after close")
        self.check(window.log_handler not in logging.getLogger("wflash").handlers, f"{label}: log handler detached")
        self.check(not any(part.waiting() for part in window.parts.values()), f"{label}: no pipeline wait left")
        window.deleteLater()
        self.pump(0.05)

    # -- rows -------------------------------------------------------------------------
    def row_index(self, window, key: str, symbol: bool = False) -> int:
        shown = window._shown_symbols if symbol else window._shown_programs
        return next(i for i, row in enumerate(shown) if row.key == key)

    def set_tick(self, window, key: str, on: bool, symbol: bool = False) -> None:
        table = window.ui.tableWidget_symbolFiles if symbol else window.ui.tableWidget_programFiles
        item = table.item(self.row_index(window, key, symbol), S_TICK if symbol else TICK)
        item.setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
        self.pump(0.01)  # edits redraw the tables on the next loop turn

    def set_offset(self, window, key: str, text: str) -> None:
        window.ui.tableWidget_programFiles.item(self.row_index(window, key), OFFSET).setText(text)
        self.pump(0.01)

    def row(self, window, key: str, symbol: bool = False):
        return next(r for r in (window.symbol_rows() if symbol else window.program_rows()) if r.key == key)

    def tick_everything(self, window) -> None:
        for row in window.program_rows():
            if row.tickable and not row.ticked:
                self.set_tick(window, row.key, True)
        for row in window.symbol_rows():
            if row.tickable and not row.ticked:
                self.set_tick(window, row.key, True, symbol=True)

    def add_local(self, window, path: Path, symbol: bool = False) -> None:
        self.next_file = str(path)
        (window.ui.pushButton_addLocalSymbol if symbol else window.ui.pushButton_addLocalProgram).click()
        self.next_file = ""

    def remove_local(self, window, key: str, symbol: bool = False) -> None:
        table = window.ui.tableWidget_symbolFiles if symbol else window.ui.tableWidget_programFiles
        table.selectRow(self.row_index(window, key, symbol))
        button = window.ui.pushButton_removeSymbol if symbol else window.ui.pushButton_removeProgram
        self.check(button.isEnabled(), f"Remove enabled for {key}")
        button.click()

    # -- the Choose… popup ---------------------------------------------------------------
    def open_choose(self, window, role: str):
        """Click Choose… of the part's row: the popup opens on the part's current source."""
        window.ui.tableWidget_programFiles.cellWidget(self.row_index(window, role), CHOOSE).click()
        dialog = window._source_dialog
        self.check(dialog.isVisible() and dialog.windowTitle().startswith("Choose "), f"Choose {role} opened")
        return dialog

    @staticmethod
    def ok_button(dialog):
        return dialog.ui.buttonBox_source.button(QDialogButtonBox.StandardButton.Ok)

    def press_ok(self, dialog, label: str) -> bool:
        ok = self.ok_button(dialog)
        if not self.check(ok.isEnabled(), f"{label}: OK enabled"):
            dialog.reject()
            return False
        ok.click()
        return self.check(not dialog.isVisible(), f"{label}: popup closed by OK")

    def choose_commit(self, window, role: str, repo: Path, label: str) -> None:
        dialog = self.open_choose(window, role)
        dialog.ui.pushButton_choiceCommit.click()
        dialog.ui.lineEdit_repo.setText(str(repo))
        if self.press_ok(dialog, f"{label}: {role} From checked-out commit"):
            part = window.parts[role]
            self.check(part.source == COMMIT and part.repo == str(repo), f"{label}: {role} is From checked-out commit")

    def find_commit(self, dialog, text: str) -> bool:
        dialog.ui.pushButton_choiceManual.click()
        dialog.ui.radioButton_findCommit.click()
        dialog.ui.lineEdit_commitHash.setText(text)
        dialog.ui.pushButton_findCommit.click()
        return self.pump_until(lambda: not dialog.busy(), 8.0)

    def choose_manual_commit(self, window, role: str, text: str, label: str) -> None:
        dialog = self.open_choose(window, role)
        self.check(self.find_commit(dialog, text), f"{label}: commit search settled")
        self.check(dialog.ui.tableWidget_jobs.rowCount() == 2, f"{label}: the FFI job and `build` listed")
        if self.press_ok(dialog, f"{label}: {role} Manual by commit"):
            part = window.parts[role]
            self.check(part.source == MANUAL and part.target_commit() == FAKE_COMMIT_SHA,
                       f"{label}: {role} is Manual on {FAKE_COMMIT_SHA[:8]}")

    def choose_manual_branch(self, window, role: str, label: str) -> None:
        dialog = self.open_choose(window, role)
        dialog.ui.pushButton_choiceManual.click()
        if not dialog.ui.radioButton_findRef.isChecked():
            dialog.ui.radioButton_findRef.click()
        combo, table = dialog.ui.comboBox_ref, dialog.ui.tableWidget_jobs
        if combo.count() == 0:
            dialog.load_refs()
        self.check(self.pump_until(lambda: combo.count() == 2 and not dialog.busy(), 8.0), f"{label}: branches and tags listed")
        combo.setCurrentIndex(-1)
        combo.setCurrentIndex(0)
        self.check(self.pump_until(lambda: table.rowCount() == 1 and not dialog.busy(), 8.0),
                   f"{label}: only the FFI job of main listed")
        table.selectRow(0)
        if self.press_ok(dialog, f"{label}: {role} Manual by branch"):
            part = window.parts[role]
            self.check(part.source == MANUAL and part.manual.get("ref") == "main", f"{label}: {role} is Manual on main")

    def choose_local(self, window, role: str, path: Path, label: str) -> None:
        dialog = self.open_choose(window, role)
        dialog.ui.pushButton_choiceLocal.click()
        dialog.ui.lineEdit_localFile.setText(str(path))
        self.press_ok(dialog, f"{label}: {role} Local")

    def choose_cal(self, window, path: Path | None, label: str) -> None:
        """CAL: Local `path`, or Next to workspace when None."""
        dialog = self.open_choose(window, "cal")
        self.check(not dialog.ui.pushButton_choiceManual.isVisible(), f"{label}: CAL has no Manual")
        if path is None:
            dialog.ui.pushButton_choiceCommit.click()
        else:
            dialog.ui.pushButton_choiceLocal.click()
            dialog.ui.lineEdit_localFile.setText(str(path))
        self.press_ok(dialog, f"{label}: CAL source")

    def wait_parts(self, window, label: str, timeout_s: float = 10.0) -> bool:
        """Every part on a commit has its artifacts; nothing talks to GitLab or git any more."""
        def settled() -> bool:
            if window.source_busy():
                return False
            return all(part.loaded for part in window.parts.values() if part.source in (COMMIT, MANUAL))
        return self.check(self.pump_until(settled, timeout_s), f"{label}: parts loaded "
                          f"{ {r: sorted(p.loaded) for r, p in window.parts.items()} }")

    # -- Load / Flash ---------------------------------------------------------------------
    def wait_flash_idle(self, window, timeout_s: float = 15.0) -> bool:
        return self.pump_until(lambda: not window.flash_active(), timeout_s)

    def wait_ready(self, window, label: str, timeout_s: float = 8.0) -> bool:
        return self.check(self.pump_until(window.ui.pushButton_loadWinidea.isEnabled, timeout_s),
                          f"{label}: Load/Flash enabled (block: {window.rows_block_reason()!r})")

    def same_lists(self, window, adapter, label: str) -> bool:
        return self.check(winidea_file_list(adapter) == window.file_list(), f"{label}: winIDEA holds the table's list")

    def write(self, window, adapter, program: bool, label: str) -> str:
        """Load to winIDEA (program=False) or Flash, to the end; returns the final step."""
        downloads = adapter.calls.count("download")
        (window.start_flash if program else window.load_to_winidea)()
        self.check(window.flash_active(), f"{label}: started")
        self.check(self.wait_flash_idle(window), f"{label}: settled")
        self.check(adapter.connected_to is None, f"{label}: disconnected")
        self.check(adapter.calls.count("download") == downloads + (1 if program else 0),
                   f"{label}: {'one download' if program else 'nothing programmed'}")
        return window.current_step()

    def load_and_flash(self, window, adapter, label: str) -> None:
        if not self.wait_ready(window, label):
            return
        self.dialogs.clear()
        step = self.write(window, adapter, False, f"{label} Load")
        self.check(step == LOADED_TEXT, f"{label}: Load ends {step!r}")
        self.same_lists(window, adapter, f"{label} Load")
        self.check(not window.ui.label_step.text().endswith(NOT_LOADED_NOTE), f"{label}: no 'not loaded' note after Load")
        step = self.write(window, adapter, True, f"{label} Flash")
        self.check(step == Step.DONE.value, f"{label}: Flash ends {step!r}")
        self.same_lists(window, adapter, f"{label} Flash")
        self.check(adapter.target_state == "halted", f"{label}: target reset and halted")
        self.check(self.dialogs == [], f"{label}: no error dialog: {self.dialogs}")

    def restore(self, window, adapter, label: str, pick: int = 0) -> None:
        """Tools > Restore winIDEA files…, the backup `pick` (0: newest), confirmed; waits for the end."""
        self.pick, self.answer = pick, QMessageBox.StandardButton.Yes
        self.picked.clear()
        downloads = adapter.calls.count("download")
        window.ui.action_restoreFiles.trigger()
        self.check(len(self.picked) == 1, f"{label}: Restore listed the backups")
        self.check(self.pump_until(lambda: not window.tools_busy(), 8.0), f"{label}: Restore settled")
        self.check(adapter.calls.count("download") == downloads, f"{label}: Restore never programs")

    # -- sections ---------------------------------------------------------------------
    def section_rows(self) -> None:
        """Parts by commit / manual / local through the Choose… popup, ticks, offsets, local rows,
        Load to winIDEA then Flash; winIDEA's lists compared with the table after every write."""
        label = "rows"
        window, adapter = self.new_window(label)
        key = f"{SUZ_FILE}#{window.stress_workspace}"
        self.check(key in window.settings.part_ticks, f"{label}: first ticks read from winIDEA and saved")
        ticked = {k for k, on in window._ticks.items() if on}
        self.check(ticked == {"ffi", "sym:ffi", "fbl"}, f"{label}: ticks follow winIDEA's lists: {sorted(ticked)}")
        self.check("download" not in adapter.calls and "write_list" not in adapter.calls,
                   f"{label}: reading the ticks writes nothing")
        self.check(window.rows_block_reason() != "", f"{label}: nothing chosen yet: Flash blocked")
        self.check(not window.ui.pushButton_flash.isEnabled() and not window.ui.pushButton_loadWinidea.isEnabled(),
                   f"{label}: Flash and Load disabled while blocked")
        repos = {role: self.make_repo(window.stress_folder / f"src_{role}") for role in ("ffi", "bm", "fbl", "hps")}
        hps = self.file("Radar_Platform_Gen7_Hps_SUZ05.cara")
        cal = self.file("my_RAD_SUZ05_CAL_T008_Y.sre")

        for n in range(max(1, self.iterations)):
            it = f"{label}[{n}]"
            # Each iteration takes the parts from other sources.
            if n % 2 == 0:
                self.choose_manual_commit(window, "ffi", FAKE_COMMIT_SHA[:8], it)
                self.choose_commit(window, "bm", repos["bm"], it)
                self.choose_commit(window, "fbl", repos["fbl"], it)
                self.choose_local(window, "hps", hps, it)
                self.choose_cal(window, None, it)
            else:
                self.choose_manual_branch(window, "ffi", it)
                self.choose_commit(window, "hps", repos["hps"], it)
                self.choose_local(window, "bm", self.file("FBL_M7_LIP_RfeClock_Image.bin"), it)
                self.choose_cal(window, cal, it)
            self.wait_parts(window, it)
            self.tick_everything(window)
            # Offsets: a changed one is written, Reset puts the profile's back, a .bin needs one.
            self.set_offset(window, "fbl", "0x2000")
            self.check(self.row(window, "fbl").offset == 0x2000, f"{it}: FBL offset changed")
            window.reset_offset(self.row_index(window, "fbl"))
            self.pump(0.01)
            self.check(self.row(window, "fbl").offset == 0xF1000, f"{it}: FBL offset reset to the profile's")
            self.set_offset(window, "bm", "zz")
            self.check(self.row(window, "bm").offset == 0, f"{it}: an invalid offset is refused")
            self.set_offset(window, "fbl", f"0x{0xF1000 + 0x1000 * (n + 1):X}")
            # Local rows: added, one removed again; a .bin waits for its offset.
            self.add_local(window, self.file(f"extra_{n}.s3"))
            self.add_local(window, self.file(f"extra_{n}.bin"))
            local_bin = window.program_rows()[-1].key
            self.check(window.rows_block_reason() == "Local: a .bin file needs an offset.",
                       f"{it}: a local .bin without offset blocks ({window.rows_block_reason()!r})")
            self.set_offset(window, local_bin, f"0x{0x100 * (n + 1):X}")
            self.add_local(window, self.file(f"extra_{n}.elf"), symbol=True)
            self.remove_local(window, window.program_rows()[-2].key)  # the .s3 just added
            self.check([r.path.name for r in window.program_rows() if r.key.startswith("local:")][-1] == f"extra_{n}.bin",
                       f"{it}: the remaining local row is the .bin")
            if n % 2:
                self.set_tick(window, "hps", False)  # an unticked row is still written
            self.load_and_flash(window, adapter, it)
            # Choose… is refused while a flash runs (the rows are locked).
            adapter.download_seconds = 1.0
            window.start_flash()
            self.pump_until(lambda: window.current_step() in (Step.DOWNLOAD.value, Step.PROGRAM.value), 5.0)
            window.open_source_dialog("ffi", False)
            self.check(not window._source_dialog.isVisible(), f"{it}: Choose… refused while flashing")
            self.check(not window.ui.pushButton_addLocalProgram.isEnabled(), f"{it}: rows locked while flashing")
            self.check(self.wait_flash_idle(window), f"{it}: flash settled")
            adapter.download_seconds = 0.2
            self.same_lists(window, adapter, f"{it} second Flash")
        self.close_window(window, label)

    def section_failures(self) -> None:
        """Every injected failure: winIDEA keeps what WFlash wrote, the hint says so, Restore puts
        the backup back."""
        label = "failures"
        local_symbol = self.file("App_local.elf")

        def setup(settings, _folder):
            settings.local_files[SUZ_FILE] = json.dumps({"programs": [], "symbols": [{"path": str(local_symbol), "ticked": True}]})

        window, adapter = self.new_window(label, ticks={"ffi": True, "cal": True, "fbl": True}, local_parts=True,
                                          timeout_s=1, setup=setup)
        self.wait_ready(window, label)
        cases = (
            # (fail_on, Flash or Load, winIDEA's lists before, written before the failure)
            ("write_list", True, "normal", True),
            ("readback", True, "normal", True),
            ("add_item", False, "short", True),
            ("remove_item", True, "long", True),
            ("download", True, "normal", True),
            ("core_inaccessible", True, "normal", True),
            ("verify", True, "normal", True),
            ("timeout", True, "normal", True),
            ("connect", True, "normal", False),
            ("connection_lost", False, "normal", False),
        )
        for op, program, kind, written in cases:
            case = f"{label}[{op}]"
            original = original_lists(kind)
            adapter.lists = copy.deepcopy(original)
            adapter.calls.clear()
            adapter.fail_on = set() if op == "timeout" else {op}
            adapter.download_seconds = 2.5 if op == "timeout" else 0.2
            window.ui.checkBox_verifyFlash.setChecked(op == "verify")
            self.dialogs.clear()
            expected = window.file_list()
            (window.start_flash if program else window.load_to_winidea)()
            self.check(self.wait_flash_idle(window), f"{case}: settled")
            adapter.fail_on = set()
            adapter.download_seconds = 0.2
            self.check(window.current_step() == "Failed", f"{case}: step {window.current_step()!r}")
            self.check(len(self.dialogs) == 1, f"{case}: one error dialog, got {len(self.dialogs)}")
            text = self.dialogs[0][1] if self.dialogs else ""
            self.check((KEPT_HINT.strip() in text) == written, f"{case}: KEPT_HINT {'shown' if written else 'not shown'}")
            self.check(adapter.connected_to is None, f"{case}: disconnected")
            if op in ("download", "core_inaccessible", "verify", "timeout"):
                self.check(winidea_file_list(adapter) == expected, f"{case}: winIDEA keeps the written list")
            elif op == "readback":
                paths = [r["Path"] for r in adapter.lists[DOWNLOADS]]
                self.check(all(p.endswith(".bad") for p in paths), f"{case}: winIDEA keeps what it read back")
                self.check("download" not in adapter.calls, f"{case}: a wrong read-back is never flashed")
            elif written:
                self.check(adapter.lists != original, f"{case}: what was written stays (no rollback)")
                self.check("download" not in adapter.calls, f"{case}: nothing programmed")
            else:
                self.check(adapter.lists == original, f"{case}: nothing written")
            if written:
                self.restore(window, adapter, case)
                self.check(adapter.lists == original, f"{case}: Restore brought the backup back")
                self.check(window.ui.label_step.text().endswith(NOT_LOADED_NOTE), f"{case}: 'not loaded' note after Restore")
        window.ui.checkBox_verifyFlash.setChecked(False)

        # A restore failing half way: the mix hint; the next restore succeeds.
        long = original_lists("long")
        adapter.lists = copy.deepcopy(long)
        self.dialogs.clear()
        self.check(self.write(window, adapter, False, f"{label}[mixed]") == LOADED_TEXT, f"{label}[mixed]: loaded")
        self.same_lists(window, adapter, f"{label}[mixed]")
        adapter.fail_on = {"add_item"}  # the backup has more rows than the table
        self.restore(window, adapter, f"{label}[mixed]")
        adapter.fail_on = set()
        self.check(len(self.dialogs) == 1 and MIXED_HINT.strip() in self.dialogs[0][1], f"{label}[mixed]: MIXED_HINT shown")
        self.restore(window, adapter, f"{label}[mixed] again")
        self.check(adapter.lists == long, f"{label}[mixed]: second Restore succeeded")
        # Restore cancelled at the list and at the question writes nothing.
        before = copy.deepcopy(adapter.lists)
        adapter.calls.clear()
        self.pick = None
        window.restore_winidea_files()
        self.answer, self.pick = QMessageBox.StandardButton.No, 0
        window.restore_winidea_files()
        self.answer = QMessageBox.StandardButton.Yes
        self.check(not window.tools_busy() and adapter.calls == [] and adapter.lists == before,
                   f"{label}: Restore cancelled writes nothing")
        # Flash still works after all of that.
        self.dialogs.clear()
        self.check(self.write(window, adapter, True, f"{label}[after]") == Step.DONE.value, f"{label}: flash after failures")
        self.same_lists(window, adapter, f"{label}[after]")
        self.close_window(window, label)

    def section_dialog(self) -> None:
        """The Choose… popup against the fake network: Manual by branch and by commit, every GitLab
        failure, repeated searches, closed mid-request."""
        label = "dialog"
        session = StressSession()
        window, adapter = self.new_window(label, session=session, ticks={"ffi": True, "cal": True})
        part = window.parts["ffi"]
        for n in range(3):  # repeated: branch list, job list, commit search, OK
            self.choose_manual_branch(window, "ffi", f"{label}[branch {n}]")
            self.choose_manual_commit(window, "ffi", FAKE_COMMIT_SHA if n % 2 else FAKE_COMMIT_SHA[:8], f"{label}[commit {n}]")
        self.wait_parts(window, label)
        self.check(bool(part.loaded) and part.status.startswith(f"FFI: {FFI_JOB}"),
                   f"{label}: FFI loaded from the chosen commit: {part.status!r}")
        # Reopened: it shows the chosen commit and OK keeps it.
        dialog = self.open_choose(window, "ffi")
        self.check(dialog.ui.stackedWidget_source.currentWidget() is dialog.ui.page_manual
                   and dialog.ui.lineEdit_commitHash.text() == FAKE_COMMIT_SHA, f"{label}: reopened on Manual")
        downloads = session.count("/artifacts")
        self.press_ok(dialog, f"{label}: keep")
        self.pump(0.2)
        self.check(session.count("/artifacts") == downloads, f"{label}: keeping the commit downloads nothing again")
        # Unknown commit: the hint, OK off, the source stays.
        dialog = self.open_choose(window, "ffi")
        self.find_commit(dialog, "deadbeef")
        self.check("No commit deadbeef" in dialog.ui.label_sourceError.text() and not self.ok_button(dialog).isEnabled(),
                   f"{label}: unknown commit refused: {dialog.ui.label_sourceError.text()!r}")
        dialog.reject()
        self.check(part.source == MANUAL and part.target_commit() == FAKE_COMMIT_SHA, f"{label}: source kept")
        # BM's project has no branch list on the fake server: a 404 with its own text.
        dialog = self.open_choose(window, "bm")
        dialog.ui.pushButton_choiceManual.click()
        self.pump_until(lambda: not dialog.busy(), 5.0)
        self.check(dialog.ui.label_sourceError.text() != "" and dialog.ui.comboBox_ref.count() == 0,
                   f"{label}: BM branches 404 shown: {dialog.ui.label_sourceError.text()!r}")
        dialog.reject()
        # Every failure of GitLab: its own message, never "Request failed", OK stays off.
        for status, words in ((401, "Token"), (403, "access"), (404, "Not found"), ("connection", "Cannot reach GitLab")):
            case = f"{label}[{status}]"
            session.fail_status = status if isinstance(status, int) else None
            session.connection_error = status == "connection"
            dialog = self.open_choose(window, "ffi")
            self.find_commit(dialog, FAKE_COMMIT_SHA[:8])
            error = dialog.ui.label_sourceError.text()
            self.check(words in error and "Request failed" not in error, f"{case}: message {error!r}")
            self.check(not self.ok_button(dialog).isEnabled() and dialog.ui.tableWidget_jobs.rowCount() == 0,
                       f"{case}: nothing to choose")
            dialog.ui.radioButton_findRef.click()
            dialog.load_refs()
            self.pump_until(lambda: not dialog.busy(), 5.0)
            self.check(dialog.ui.label_sourceError.text() != "", f"{case}: branch list failure shown")
            dialog.reject()
            session.fail_status, session.connection_error = None, False
            self.check(part.source == MANUAL and part.target_commit() == FAKE_COMMIT_SHA, f"{case}: source kept")
        self.check(TOKEN not in window.log_visible_text(), f"{label}: token absent from the log panel")
        # Find pressed again and again: the newest search wins, one result.
        session.delay_s = 0.05
        dialog = self.open_choose(window, "ffi")
        dialog.ui.pushButton_choiceManual.click()
        dialog.ui.radioButton_findCommit.click()
        dialog.ui.lineEdit_commitHash.setText(FAKE_COMMIT_SHA[:8])
        for _ in range(4):
            dialog.ui.pushButton_findCommit.click()
            self.pump(0.01)
        self.check(self.pump_until(lambda: not dialog.busy(), 8.0), f"{label}: repeated Find settled")
        self.check(dialog.ui.tableWidget_jobs.rowCount() == 2 and self.ok_button(dialog).isEnabled(),
                   f"{label}: repeated Find shows one result")
        dialog.reject()
        # Closed mid-request at several delays: no worker left, no late result taken.
        session.delay_s = 0.3
        for delay in CLOSE_DELAYS_S:
            case = f"{label}[close {delay * 1000:.0f} ms]"
            dialog = self.open_choose(window, "fbl")
            self.find_commit_async(dialog, FAKE_COMMIT_SHA[:8])
            self.check(dialog.busy(), f"{case}: search in flight")
            self.pump(delay)
            t0 = time.monotonic()
            dialog.reject()
            self.check(time.monotonic() - t0 < 2.0, f"{case}: reject() bounded")
            self.check(not window._workers.has_running(WORKER_PREFIX), f"{case}: no popup worker left")
            self.pump(0.4)
            self.check(window.parts["fbl"].source not in (MANUAL,), f"{case}: FBL source unchanged")
        # The window closed while the popup searches.
        dialog = self.open_choose(window, "ffi")
        self.find_commit_async(dialog, FAKE_COMMIT_SHA[:8])
        self.close_window(window, f"{label}: closed mid-search", max_s=3.0)
        self.check(not dialog.isVisible(), f"{label}: popup closed with the window")
        self.check(self.dialogs == [], f"{label}: no error dialogs: {self.dialogs}")

    def find_commit_async(self, dialog, text: str) -> None:
        dialog.ui.pushButton_choiceManual.click()
        dialog.ui.radioButton_findCommit.click()
        dialog.ui.lineEdit_commitHash.setText(text)
        dialog.ui.pushButton_findCommit.click()

    def section_races(self) -> None:
        """Cancel timed into every phase of Load and Flash, double Flash, closes mid-write,
        mid-download, mid-part-load, mid-search and mid-repo-read."""
        for program in (False, True):
            what = "Flash" if program else "Load"

            class SlowWrite(FakeWinIDEAAdapter):
                def set_field(self, which, index, field, value):
                    time.sleep(0.01)  # each field: a cancel can land between them
                    super().set_field(which, index, field, value)

            window, adapter = self.new_window(f"races[{what}]", ticks={"ffi": True, "cal": True, "fbl": True},
                                              local_parts=True, adapter_cls=SlowWrite, download_seconds=0.5)
            self.wait_ready(window, f"races[{what}]")
            self.dialogs.clear()
            for delay in CANCEL_DELAYS_S:
                label = f"races: cancel {delay * 1000:.0f} ms after {what}"
                adapter.lists = original_lists("long" if delay < 0.1 else "normal")
                (window.start_flash if program else window.load_to_winidea)()
                self.pump(delay)
                window.cancel_flash()
                window.cancel_flash()  # double Cancel
                self.check(self.wait_flash_idle(window), f"{label}: settled")
                final = window.current_step()
                done = Step.DONE.value if program else LOADED_TEXT
                self.check(final in ("Cancelled", done), f"{label}: final state {final!r}")
                if final == done:
                    self.same_lists(window, adapter, label)
                self.check(adapter.connected_to is None, f"{label}: disconnected")
                self.check(self.wait_ready(window, label), f"{label}: ready again")
            self.check(self.dialogs == [], f"races[{what}]: cancels show no error dialog: {self.dialogs}")
            self.close_window(window, f"races[{what}]")

        window, adapter = self.new_window("races[double]", ticks={"ffi": True, "cal": True}, local_parts=True,
                                          download_seconds=0.3)
        self.wait_ready(window, "races[double]")
        window.start_flash()
        window.start_flash()  # double Flash
        window.load_to_winidea()
        running = [k for k in window._workers.running_keys() if k.startswith("flash")]
        self.check(len(running) == 1, f"races: double Flash runs one worker, got {running}")
        try:
            window.export_bundle(self.workdir / "bundle_during_flash")
            refused = False
        except RuntimeError:
            refused = True
        self.check(refused, "races: debug bundle export refused while flashing")
        self.check(self.wait_flash_idle(window) and window.current_step() == Step.DONE.value, "races: double-Flash run completed")
        self.check(adapter.calls.count("download") == 1, "races: exactly one download for double Flash")
        self.close_window(window, "races[double]")

        # Closed mid-write (Load), then mid-download (Flash): close() waits, winIDEA keeps the list.
        class SlowerWrite(FakeWinIDEAAdapter):
            def set_field(self, which, index, field, value):
                time.sleep(0.15)
                super().set_field(which, index, field, value)

        window, adapter = self.new_window("races[close-write]", ticks={"ffi": True, "cal": True}, local_parts=True,
                                          adapter_cls=SlowerWrite)
        self.wait_ready(window, "races[close-write]")
        window.load_to_winidea()
        self.check(self.pump_until(lambda: "write_list" in adapter.calls, 3.0), "races: Load writing before close")
        self.questions.clear()
        self.close_window(window, "races: closed mid-write", max_s=5.0)
        self.check(len(self.questions) == 1 and "Load to winIDEA" in self.questions[0], "races: close asked once")
        self.check("download" not in adapter.calls and adapter.connected_to is None, "races: closed mid-write, nothing programmed")

        window, adapter = self.new_window("races[close-download]", ticks={"ffi": True, "cal": True}, local_parts=True,
                                          download_seconds=10.0)
        self.wait_ready(window, "races[close-download]")
        expected = window.file_list()
        window.start_flash()
        in_flight = self.pump_until(lambda: window.current_step() in (Step.DOWNLOAD.value, Step.PROGRAM.value), 5.0)
        self.check(in_flight, "races: long flash downloading before close")
        self.close_window(window, "races: closed mid-download", max_s=3.0)
        self.check(winidea_file_list(adapter) == expected and adapter.connected_to is None,
                   "races: closed mid-download, winIDEA keeps the written list")

        # Closed while a part loads (before any flash), and while its repository is read.
        def manual_ffi(settings, _folder):
            settings.part_modes[f"{SUZ_FILE}#ffi"] = MANUAL
            settings.part_manual[f"{SUZ_FILE}#ffi"] = json.dumps({"commit": FAKE_COMMIT_SHA, "ref": "main", "files": {}})

        window, _adapter = self.new_window("races[part-load]", session=StressSession(delay_s=0.4),
                                           ticks={"ffi": True}, setup=manual_ffi, wait_ready=False)
        self.check(self.pump_until(window.parts["ffi"].loading, 3.0), "races: FFI load in flight before close")
        self.check(not window.ui.pushButton_flash.isEnabled(), "races: Flash waits for the part load")
        self.questions.clear()
        self.close_window(window, "races: closed mid-part-load", max_s=3.0)
        self.check(self.questions == [] and not window.parts["ffi"].loaded, "races: part load dropped, nothing asked")

        repo = self.make_repo(self.workdir / f"races_repo_{self._window_count}")

        def commit_ffi(settings, _folder):
            settings.part_modes[f"{SUZ_FILE}#ffi"] = COMMIT
            settings.part_repos[f"{SUZ_FILE}#ffi"] = str(repo)

        window, _adapter = self.new_window("races[repo-read]", ticks={"ffi": True}, setup=commit_ffi, wait_ready=False)
        self.close_window(window, "races: closed during repo read", max_s=3.0)

        # A part's source changed while its load runs: the old load is dropped, never taken.
        window, _adapter = self.new_window("races[switch]", session=StressSession(delay_s=0.3), ticks={"ffi": True},
                                           setup=manual_ffi, wait_ready=False)
        self.check(self.pump_until(window.parts["ffi"].loading, 3.0), "races: FFI load in flight before the switch")
        self.choose_local(window, "ffi", self.file("RAD_SUZ05_FFI.s3"), "races[switch]")
        self.pump(0.8)
        part = window.parts["ffi"]
        self.check(part.source == LOCAL and not part.loaded, "races: Local kept, the stale load dropped")
        self.close_window(window, "races[switch]")

    def section_theme(self) -> None:
        app = QApplication.instance()
        window, adapter = self.new_window("theme", ticks={"ffi": True, "cal": True}, local_parts=True, download_seconds=6.0)
        self.wait_ready(window, "theme")
        self.dialogs.clear()
        window.start_flash()
        self.check(self.pump_until(lambda: window.current_step() in (Step.DOWNLOAD.value, Step.PROGRAM.value), 5.0),
                   "theme: flash downloading")
        for dark in (True, False, True):
            t0 = time.monotonic()
            window.apply_dark_mode(dark)
            print(f"   theme switch took {time.monotonic() - t0:.2f} s ({len(app.topLevelWidgets())} top-level widgets)", flush=True)
            name = "dark" if dark else "light"
            self.check(current_theme_name() == name and THEMES[name]["primary"] in app.styleSheet(),
                       f"theme: switched to {name} while flashing")
            self.pump(0.1)
        self.check(window.flash_active() and window.ui.pushButton_flash.property("state") == "flashing",
                   "theme: button still Cancel while flashing")
        self.check(self.wait_flash_idle(window) and window.current_step() == Step.DONE.value, "theme: flash Done in dark mode")
        self.same_lists(window, adapter, "theme")
        self.set_offset(window, "fbl", "0x3000")  # the changed-offset colour is painted by code
        dialog = self.open_choose(window, "fbl")
        window.apply_dark_mode(False)
        self.check(dialog.isVisible() and current_theme_name() == "light", "theme: switched back with the popup open")
        dialog.reject()
        self.check(self.dialogs == [], f"theme: no error dialogs: {self.dialogs}")
        self.close_window(window, "theme")
        apply_theme(app, False)

    def section_menu(self) -> None:
        """Every menu action, hammered; Tools and Restore refused while flashing; a close with a Tools worker running."""
        session = StressSession()
        window, adapter = self.new_window("menu", session=session, ticks={"ffi": True, "cal": True}, local_parts=True,
                                          download_seconds=1.0)
        ui = window.ui
        self.dialogs.clear()
        self.opened.clear()
        for action in (ui.action_openLogFolder, ui.action_openDownloadFolder, ui.action_userGuide):
            action.trigger()
        self.check(len(self.opened) == 3 and all(Path(path).exists() for path in self.opened),
                   f"menu: log folder, download folder and user guide opened: {self.opened}")
        self.check(self.opened[-1].endswith("user_guide.html"), "menu: User Guide is the bundled HTML")
        ui.action_about.trigger()
        self.check(len(self.dialogs) == 1 and "WFlash v" in self.dialogs[0][1], "menu: About shows the version")
        self.dialogs.clear()
        for action, tab in ((ui.action_tabSetting, ui.tab_setting), (ui.action_tabFlash, ui.tab_flash)):
            action.trigger()
            self.check(ui.tabWidget_main.currentWidget() is tab, f"menu: {action.text()} shows its tab")
        for _ in range(4):
            ui.action_darkMode.trigger()
            self.pump(0.01)
        self.check(current_theme_name() == "light" and not window.settings.dark_mode, "menu: dark mode toggled back")

        # Restore without a backup: says so, asks nothing.
        self.picked.clear()
        ui.action_restoreFiles.trigger()
        self.check(self.picked == [] and "No backup of the winIDEA file lists yet" in window.log_visible_text(),
                   "menu: Restore without a backup asks nothing")

        requests = session.count(f"/projects/{PROJECT}")
        for _ in range(4):
            ui.action_testGitlab.trigger()
            ui.action_checkCores.trigger()
            ui.action_restoreFiles.trigger()
        running = [k for k in window._workers.running_keys() if k.startswith("tools-")]
        self.check(len(running) <= 1, f"menu: one Tools worker at a time, got {running}")
        self.check(self.pump_until(lambda: not window.tools_busy(), 5.0), "menu: Tools settled")
        self.check(session.count(f"/projects/{PROJECT}") == requests + 1, "menu: one Test GitLab request")
        ui.action_checkCores.trigger()
        self.check(self.pump_until(lambda: not window.tools_busy(), 5.0), "menu: Check winIDEA cores settled")
        self.check("core_states" in adapter.calls and adapter.connected_to is None, "menu: cores read, then disconnected")
        self.check(not any(c in adapter.calls for c in ("download", "write_list", "add_item", "remove_item")),
                   "menu: Check cores is read only")
        session.fail_status = 401
        ui.action_testGitlab.trigger()
        self.check(self.pump_until(lambda: not window.tools_busy(), 5.0), "menu: failed Test GitLab settled")
        session.fail_status = None
        self.check(self.dialogs == [], f"menu: Tools failures go to the log, no dialog: {self.dialogs}")

        # Load, then Restore puts winIDEA's first lists back; Flash, with Tools refused meanwhile.
        original = copy.deepcopy(adapter.lists)
        self.wait_ready(window, "menu")
        self.check(self.write(window, adapter, False, "menu Load") == LOADED_TEXT, "menu: loaded")
        self.restore(window, adapter, "menu")
        self.check(adapter.lists == original, "menu: Restore brought winIDEA's first lists back")
        self.wait_ready(window, "menu")
        window.start_flash()
        self.check(self.pump_until(lambda: window.current_step() in (Step.DOWNLOAD.value, Step.PROGRAM.value), 5.0),
                   "menu: flash downloading")
        cores_before = adapter.calls.count("core_states")
        self.picked.clear()
        for action in (ui.action_testGitlab, ui.action_checkCores, ui.action_refreshInstances, ui.action_restoreFiles):
            action.trigger()
        window.restore_winidea_files()  # the slot itself refuses too
        self.check(not window.tools_busy() and self.picked == [], "menu: Tools and Restore refused while flashing")
        self.check(not ui.action_restoreFiles.isEnabled() and not ui.action_checkCores.isEnabled(),
                   "menu: Restore and Check cores disabled while flashing")
        self.check(self.wait_flash_idle(window) and window.current_step() == Step.DONE.value, "menu: flash reached Done")
        self.check(adapter.calls.count("core_states") == cores_before, "menu: no stray cores read")
        ui.action_openHistory.trigger()
        # Path, not str: Qt gives C:/… while the variable holds C:\… on Windows (failed there, 2026-11-10).
        self.check(Path(self.opened[-1]) == Path(os.environ["WFLASH_HISTORY_FILE"]),
                   f"menu: flash history opened: {self.opened[-1]}")
        self.close_window(window, "menu")

        # Closed while a Tools request (Test GitLab), then a Restore, is in flight.
        window, _adapter = self.new_window("menu[close]", session=StressSession(delay_s=0.4))
        window.ui.action_testGitlab.trigger()
        self.check(window.tools_busy(), "menu: Test GitLab in flight before close")
        self.close_window(window, "menu: closed during Test GitLab", max_s=3.0)

        class SlowRestore(FakeWinIDEAAdapter):
            slow = False

            def set_field(self, which, index, field, value):
                if self.slow:
                    time.sleep(0.1)
                super().set_field(which, index, field, value)

        window, adapter = self.new_window("menu[close-restore]", ticks={"ffi": True, "cal": True}, local_parts=True,
                                          adapter_cls=SlowRestore)
        self.wait_ready(window, "menu[close-restore]")
        self.write(window, adapter, False, "menu[close-restore] Load")
        adapter.slow = True
        self.pick = 0
        window.ui.action_restoreFiles.trigger()
        self.check(window.tools_busy(), "menu: Restore in flight before close")
        self.close_window(window, "menu: closed during Restore", max_s=5.0)
        self.check(adapter.connected_to is None and "download" not in adapter.calls, "menu: Restore closed cleanly")
        self.check(self.dialogs == [], f"menu: no dialogs: {self.dialogs}")

    def section_fuzz(self) -> None:
        """Random user actions on the rows, the Choose… popup, Load, Flash, Tools, Restore,
        profile and theme switches, then a close at a random moment.

        Each seed is reproducible (`--section fuzz --seed N`). Failures are the global ones:
        uncaught exceptions, Qt threading warnings, a slow close, workers left running; and
        after every Load or Flash that ended well, winIDEA must hold the table's list."""
        part_controller.POLL_S = 0.05
        weights = {
            "choose": 6, "tick": 5, "offset": 3, "add_local": 2, "remove_local": 2, "load": 5, "flash": 8,
            "cancel": 3, "restore": 2, "tools": 2, "refresh": 2, "activate": 2, "reload": 2, "commit": 2,
            "pipeline": 2, "fail": 2, "profile": 1, "theme": 1, "tab": 1, "pump": 6,
        }
        actions, action_weights = list(weights), list(weights.values())
        for seed in self.seeds:
            rng = random.Random(seed)
            label = f"fuzz[{seed}]"
            session = StressSession(delay_s=rng.choice((0.0, 0.02, 0.1)))
            window, adapter = self.new_window(label, session=session, wait_ready=False,
                                              lists=original_lists(rng.choice(("normal", "short", "long"))),
                                              download_seconds=rng.choice((0.1, 0.4, 1.0)))
            write_profiles(Path(window.settings.profiles_dir))  # a second profile to switch to
            window.reload_profiles()
            repo = self.make_repo(window.stress_folder / "src")
            files = [self.file(f"fuzz_{seed}_{name}") for name in
                     ("RAD_SUZ05_FFI.s3", "FBL.bin", "HPS.cara", "App.elf", "x_RAD_SUZ05_CAL_T008_Z.sre")]
            self.answer, self.pick = QMessageBox.StandardButton.Yes, 0
            done, writes, checked = [], 0, 0
            watched = {"key": None, "ends": {}}

            def note_write() -> None:
                watched["key"] = window._flash_key
                watched["expected"] = window.file_list() if not window.rows_block_reason() else None

            for step in range(rng.randint(25, 60)):
                action = rng.choices(actions, action_weights)[0]
                done.append(action)
                ui = window.ui
                idle = not window.flash_active()
                if action == "choose" and idle and window.profile is not None:
                    roles = [r.key for r in window._shown_programs if not r.key.startswith("local:")]
                    if roles:
                        self.fuzz_choose(window, rng, rng.choice(roles), repo, files)
                elif action == "tick" and idle and window._shown_programs:
                    symbol = rng.random() < 0.3 and bool(window._shown_symbols)
                    rows = window._shown_symbols if symbol else window._shown_programs
                    row = rng.choice(rows)
                    if row.tickable:
                        self.set_tick(window, row.key, not row.ticked, symbol)
                elif action == "offset" and idle and window._shown_programs:
                    row = rng.choice(window._shown_programs)
                    self.set_offset(window, row.key, rng.choice(("0x0", "0x1000", "", "zz", "F1000")))
                elif action == "add_local" and idle and window.profile is not None:
                    self.add_local(window, rng.choice(files[:3]), symbol=False)
                    if rng.random() < 0.5:
                        self.add_local(window, files[3], symbol=True)
                elif action == "remove_local" and idle:
                    locals_ = [r.key for r in window._shown_programs if r.key.startswith("local:")]
                    if locals_:
                        self.remove_local(window, rng.choice(locals_))
                elif action in ("load", "flash") and ui.pushButton_loadWinidea.isEnabled():
                    (window.start_flash if action == "flash" else window.load_to_winidea)()
                    note_write()
                    writes += 1
                elif action == "cancel":
                    window.cancel_flash()
                elif action == "restore":
                    window.ui.action_restoreFiles.trigger()
                elif action == "tools":
                    rng.choice((ui.action_testGitlab, ui.action_checkCores)).trigger()
                elif action == "refresh":
                    ui.action_refreshInstances.trigger()
                elif action == "activate":
                    window.part_rows_window_activated()
                elif action == "reload" and window.parts:
                    rng.choice(list(window.parts.values())).reload()
                elif action == "commit":
                    self.commit_file(repo, f"f{step}.c", str(step))
                elif action == "pipeline":
                    if session.job_status:
                        session.job_status.clear()
                    else:
                        session.job_status[rng.choice((FFI_JOB, "build"))] = rng.choice(("running", "pending", "failed"))
                elif action == "fail":
                    adapter.fail_on = {rng.choice(("download", "write_list", "readback", "add_item", "remove_item",
                                                   "core_inaccessible"))} if not adapter.fail_on else set()
                elif action == "profile" and ui.comboBox_profile.isEnabled():
                    ui.comboBox_profile.setCurrentIndex(rng.randrange(ui.comboBox_profile.count()))
                elif action == "theme":
                    window.apply_dark_mode(rng.random() < 0.5)
                elif action == "tab":
                    ui.tabWidget_main.setCurrentIndex(rng.randrange(ui.tabWidget_main.count()))
                elif action == "pump":
                    self.pump(rng.uniform(0.1, 0.6))
                self.pump(rng.choice((0.0, 0.005, 0.03, 0.1)))
                checked += self.fuzz_check_write(window, adapter, watched, label)
            log.info("%s actions: %s", label, " ".join(done))
            closing_during = "flash" if window.flash_active() else ("load" if window.source_busy() else "idle")
            ends = ", ".join(f"{n} {end}" for end, n in sorted(watched["ends"].items()))
            print(f"   {label}: {len(done)} actions, {writes} write(s) ({ends or 'none ended'}), {checked} compared, "
                  f"closed while {closing_during} [block={window.rows_block_reason()!r}]", flush=True)
            self.dialogs.clear()
            self.close_window(window, f"{label} closed after {len(done)} actions", max_s=5.0)
            self.check(adapter.connected_to is None, f"{label}: winIDEA disconnected after close")
        apply_theme(QApplication.instance(), False)
        part_controller.POLL_S = POLL_S

    def fuzz_check_write(self, window, adapter, watched, label: str) -> int:
        """A Load or Flash that ended well: winIDEA holds what the table was when it started."""
        key = watched.get("key")
        if key is None or window._workers.is_running(key):
            return 0
        watched["key"] = None
        expected, end = watched.get("expected"), window.current_step()
        watched["ends"][end] = watched["ends"].get(end, 0) + 1
        if expected is None or end not in (LOADED_TEXT, Step.DONE.value):
            return 0
        self.check(winidea_file_list(adapter) == expected, f"{label}: winIDEA holds the list written")
        return 1

    def fuzz_choose(self, window, rng, role: str, repo: Path, files: list[Path]) -> None:
        """Open Choose… of a part, do something in it, then OK or Cancel (it is window-modal)."""
        window.open_source_dialog(role, False)
        dialog = window._source_dialog
        if not dialog.isVisible():
            return
        choice = rng.choice(("cancel", "local", "commit", "manual_commit", "manual_branch", "build"))
        if choice == "local":
            dialog.ui.pushButton_choiceLocal.click()
            dialog.ui.lineEdit_localFile.setText(str(rng.choice(files)))
        elif choice == "commit":
            dialog.ui.pushButton_choiceCommit.click()
            if role != "cal":
                dialog.ui.lineEdit_repo.setText(str(repo))
        elif choice == "manual_commit" and role != "cal":
            self.find_commit_async(dialog, rng.choice((FAKE_COMMIT_SHA[:8], FAKE_COMMIT_SHA, "deadbeef")))
        elif choice == "manual_branch" and role != "cal":
            dialog.ui.pushButton_choiceManual.click()
            dialog.ui.radioButton_findRef.click()
        elif choice == "build" and dialog.ui.comboBox_build.count():
            dialog.ui.comboBox_build.setCurrentIndex(rng.randrange(dialog.ui.comboBox_build.count()))
        self.pump(rng.choice((0.0, 0.02, 0.15, 0.4)))
        if choice == "manual_branch" and dialog.ui.comboBox_ref.count():
            dialog.ui.comboBox_ref.setCurrentIndex(0)
            self.pump(rng.choice((0.0, 0.1, 0.3)))
            if dialog.ui.tableWidget_jobs.rowCount():
                dialog.ui.tableWidget_jobs.selectRow(0)
        ok = self.ok_button(dialog)
        if choice != "cancel" and ok.isEnabled() and rng.random() < 0.85:
            ok.click()
        else:
            dialog.reject()
        self.check(not dialog.isVisible(), f"fuzz: Choose {role} closed")

    def section_secrets(self) -> None:
        """A realistic PAT through every sink: log panel, log file, popup, settings, debug bundle."""
        session = StressSession()
        window, _adapter = self.new_window("secrets", session=session)
        log.info("token in a message: %s", TOKEN)
        log.error("request headers {'PRIVATE-TOKEN': '%s'}", TOKEN)
        log.debug("url https://gitlab.example.com/api/v4/projects?private_token=%s", TOKEN)
        window.ctx.add_error(RuntimeError(f"authentication failed for {TOKEN}"))
        self.check(self.pump_until(lambda: "token in a message" in window.log_visible_text(), 3.0),
                   "secrets: log lines reached the panel")
        panel = window.log_visible_text()
        self.check(TOKEN not in panel, "secrets: token absent from the log panel")
        self.check("***" in panel, "secrets: panel shows the masked token")
        for handler in logging.getLogger("wflash").handlers:
            handler.flush()
        file_text = self.log_file.read_text(encoding="utf-8")
        self.check(TOKEN not in file_text, "secrets: token absent from the log file")
        self.check("token in a message: ***" in file_text, "secrets: log file has the masked line")
        self.keyring.clear()
        window.ui.tabWidget_main.setCurrentWidget(window.ui.tab_setting)
        window.ui.lineEdit_token.setText(TOKEN)
        window.ui.lineEdit_token.editingFinished.emit()  # to the (fake) keyring, never to the settings
        # A failing GitLab search in the popup: its error line and the log stay clean.
        session.fail_status = 401
        dialog = self.open_choose(window, "ffi")
        self.find_commit(dialog, FAKE_COMMIT_SHA[:8])
        self.check(dialog.ui.label_sourceError.text() != "" and TOKEN not in dialog.ui.label_sourceError.text(),
                   "secrets: token absent from the popup's error")
        dialog.reject()
        session.fail_status = None
        settings_file = window.stress_folder / "settings.json"
        self.check(settings_file.is_file() and TOKEN not in settings_file.read_text(encoding="utf-8"),
                   "secrets: token absent from settings.json")
        self.check(self.get_token(GITLAB_URL) == TOKEN, "secrets: token stored in the keyring")
        self.check(TOKEN not in window.log_visible_text(), "secrets: token still absent from the panel")
        bundle = window.export_bundle(self.workdir / "bundle")
        with zipfile.ZipFile(bundle) as zf:
            contents = {name: zf.read(name).decode("utf-8", "replace") for name in zf.namelist()}
        leaked = [name for name, text in contents.items() if TOKEN in text]
        self.check(leaked == [], f"secrets: token absent from every bundle file (leaked in {leaked})")
        self.check("authentication failed for ***" in contents.get("errors.txt", ""), "secrets: bundle errors masked")
        self.close_window(window, "secrets")
        for handler in logging.getLogger("wflash").handlers:
            handler.flush()
        self.check(TOKEN not in self.log_file.read_text(encoding="utf-8"), "secrets: token absent from the whole log file")


SECTIONS = {
    "rows": ("parts by commit/manual/local through Choose…, ticks, offsets, local rows, Load then Flash; "
             "winIDEA's lists = the table", Stress.section_rows),
    "failures": ("every injected failure: winIDEA keeps the written list, KEPT_HINT, Restore brings the backup back",
                 Stress.section_failures),
    "dialog": ("Choose…: Manual by branch and commit, 401/403/404/connection, repeated Find, close mid-request",
               Stress.section_dialog),
    "races": ("cancel at 0..400 ms in Load and Flash, double Flash, close mid-write / mid-download / mid-part-load / "
              "mid-repo-read, source switched mid-load", Stress.section_races),
    "theme": ("light/dark switched while flashing and with the popup open", Stress.section_theme),
    "menu": ("every menu action, Restore, Tools one at a time and refused while flashing, close mid-request",
             Stress.section_menu),
    "fuzz": ("random row actions, Choose… open/close, Load, Flash, Restore, Tools, profile/theme switches, then close",
             Stress.section_fuzz),
    "secrets": ("a realistic PAT through panel, log file, popup, settings and debug bundle", Stress.section_secrets),
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--list", action="store_true", help="list the sections and exit")
    parser.add_argument("--section", action="append", choices=sorted(SECTIONS), help="run only these (repeatable)")
    parser.add_argument("--iterations", type=int, default=2, help="repetitions of the rows section")
    parser.add_argument("--keep", action="store_true", help="keep the temporary work folder")
    parser.add_argument("--seed", type=int, action="append", help="fuzz seeds (repeatable; default 1..12)")
    args = parser.parse_args(argv)
    if args.list:
        for name, (description, _) in SECTIONS.items():
            print(f"{name:<9} {description}")
        return 0

    app = QApplication.instance() or QApplication([sys.argv[0]])
    workdir = Path(tempfile.mkdtemp(prefix="wflash_stress_"))
    log_file = setup_logging(log_dir=workdir / "logs")
    stress = Stress(workdir, log_file, args.iterations)
    stress.seeds = args.seed or list(range(1, 13))

    def qt_handler(mode, context, message) -> None:
        if mode in (QtMsgType.QtWarningMsg, QtMsgType.QtCriticalMsg, QtMsgType.QtFatalMsg):
            if any(pattern in message for pattern in THREADING_PATTERNS):
                stress.qt_problems.append(message)
                print(f"  QT THREADING WARNING: {message}", flush=True)
            else:
                stress.qt_other.append(message)

    def excepthook(exc_type, exc, tb) -> None:
        text = "".join(traceback.format_exception(exc_type, exc, tb))
        stress.failures.append(f"uncaught exception: {text}")
        print(f"  UNCAUGHT: {text}", flush=True)

    def thread_excepthook(hook_args) -> None:
        excepthook(hook_args.exc_type, hook_args.exc_value, hook_args.exc_traceback)

    def unraisablehook(unraisable) -> None:
        stress.failures.append(f"unraisable: {unraisable.exc_value!r} in {unraisable.object!r}")

    previous_handler = qInstallMessageHandler(qt_handler)
    sys.excepthook = excepthook
    threading.excepthook = thread_excepthook
    sys.unraisablehook = unraisablehook

    def critical(parent, title, text, *rest):
        stress.dialogs.append((title, text))
        return QMessageBox.StandardButton.Ok

    def question(parent, title, text, *rest):
        stress.questions.append(text)
        return stress.answer

    def get_item(parent, title, label, items, current=0, editable=False, *rest):
        stress.picked.append(list(items))
        if stress.pick is None or not items:
            return "", False
        return items[min(stress.pick, len(items) - 1)], True

    QMessageBox.critical = staticmethod(critical)
    QMessageBox.warning = staticmethod(critical)
    QMessageBox.information = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Ok)
    QMessageBox.question = staticmethod(question)
    QMessageBox.about = staticmethod(lambda parent, title, text: stress.dialogs.append((title, text)))
    QInputDialog.getItem = staticmethod(get_item)
    # The file dialogs of the rows and the popup: whatever the section set, else "cancelled".
    QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: (stress.next_file, ""))
    QFileDialog.getExistingDirectory = staticmethod(lambda *a, **k: "")
    # Keep the real keyring and the desktop (Finder, browser) out of the run.
    main_window.get_token = stress.get_token
    main_window.set_token = stress.set_token
    QDesktopServices.openUrl = staticmethod(lambda url: stress.opened.append(url.toLocalFile()) or True)

    selected = args.section or list(SECTIONS)
    started = time.monotonic()
    for name in selected:
        print(f"== {name}: {SECTIONS[name][0]}", flush=True)
        t0 = time.monotonic()
        try:
            SECTIONS[name][1](stress)
        except Exception:
            stress.failures.append(f"section {name} raised:\n{traceback.format_exc()}")
            print(traceback.format_exc(), flush=True)
        print(f"   {name} done in {time.monotonic() - t0:.1f}s", flush=True)

    stress.pump(0.3)  # let late queued signals arrive while the handlers still listen
    stress.check(workers._ABANDONED == [], f"no worker was abandoned: {[w.key for w in workers._ABANDONED]}")
    stray = [t.name for t in threading.enumerate()
             if t is not threading.main_thread() and not isinstance(t, threading._DummyThread)]
    stress.check(stray == [], f"no Python worker threads left: {stray}")
    close_file_handler()
    del app
    stress.pump(0.0)
    qInstallMessageHandler(previous_handler)  # after teardown, so teardown warnings are seen

    passed = not stress.failures and not stress.qt_problems
    print(f"CHECKPOINTS={stress.checkpoints} FAILED={len(stress.failures)} "
          f"QT_THREADING_WARNINGS={len(stress.qt_problems)} OTHER_QT_WARNINGS={len(stress.qt_other)} "
          f"TIME={time.monotonic() - started:.1f}s")
    for failure in stress.failures:
        print(f"  - {failure.splitlines()[0]}")
    for message in sorted(set(stress.qt_other)):
        print(f"  other Qt warning (not a failure): {message}")
    print(f"STRESS_RESULT={'PASS' if passed else 'FAIL'}")
    if passed and not args.keep:
        shutil.rmtree(workdir, ignore_errors=True)
    else:
        print(f"work folder kept: {workdir}")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
