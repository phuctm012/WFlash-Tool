"""Choose… popup: the source of one part of the Program Files table (spec 2026-12-21, 3.2).

FFI, BM, FBL and HPS choose From checked-out commit, Manual (a job found on GitLab by branch/tag
or by commit hash) or Local (a file on this PC); CAL chooses Workspace (the .sre next to the
.xjrf) or Local. FFI also chooses the build variant (not on Local: the file is chosen by hand). OK hands the choice to the part's PartController (or, for CAL, to the
settings); Cancel changes nothing. The offset is never shown here: it is edited on the row.

Host contract (MainWindow from Task 13; tests use HostWindow + PartRowsMixin): parts, profile,
settings, _workers, _closing, _client_factory, _save_settings(), gitlab_url(), gitlab_settings(),
current_build(), flash_active(), selected_instance(), _part_key(), rebuild_part_rows().
Task 13 composes `SourceDialogMixin` into MainWindow, calls `_init_source_dialog()` in
`__init__` after `_init_part_rows()`, and `self._source_dialog.abort_for_close()` in closeEvent
before it cancels and waits for the workers.

The From checked-out commit page holds the checkout of the part's repository (CheckoutPanel,
"checkout-" workers): branch, Fetch, the newest commits and Checkout, which runs at once.

Threading (CLAUDE.md): every GitLab call runs on a pool thread under a "source-" key.
- Rule 6: the dialog is built once, on the GUI thread, by `_init_source_dialog()`.
- Rule 8: every slot handed to the registry is a bound method of this QDialog.
- Rule 4: `_generation` is bumped before anything is cancelled; a result started under an older
  generation, or superseded by a newer request of the same kind, is dropped in its slot.
- Rule 3: `done()` cancels, then waits with a bound while pumping events, and parks stragglers.
"""
from __future__ import annotations

from functools import partial
from pathlib import Path
from typing import Callable

from PySide6.QtWidgets import QDialog, QDialogButtonBox, QFileDialog, QHeaderView, QSizePolicy, QTableWidgetItem

from wflash.core.errors import CancelledError, PipelineNotReady, ProfileError
from wflash.core.file_list import State, find_cal_files
from wflash.core.firmware_fetch import JobRow, browse_jobs, find_commit_jobs, resolve_commit
from wflash.core.gitlab_url import project_path, split_gitlab_url
from wflash.core.logging_setup import get_logger
from wflash.gui.checkout_panel import DIRTY_TEXT, CheckoutPanel
from wflash.gui.part_controller import COMMIT, LOCAL, MANUAL, PartController, error_text
from wflash.gui.part_rows import PROGRAM_FILTER, WORKSPACE
from wflash.gui.ui_source_dialog import Ui_SourceDialog
from wflash.gui.workers import WorkerContext

log = get_logger("ui.source")

WORKER_PREFIX = "source-"
DIALOG_CLOSE_TIMEOUT_S = 10.0
SHORT = 8
JOB_COLUMN, COMMIT_COLUMN, FINISHED_COLUMN = range(3)
WORKSPACE_TEXT = "Workspace"
NO_VALUE = "-"


def pipeline_text(part: PartController) -> tuple[str, str]:
    """(short text, full status) of the part's pipeline: "✓ success", "Running", "✗ <status>".
    Only ✓ and ✗ are symbols (user, 2026-12-23); everything else is a word."""
    if part.source != COMMIT:
        return NO_VALUE, ""
    row = part.program_row(False, None)
    if row.state is State.READY:
        return "\u2713 success", part.status
    if row.state is State.WAITING:
        return "Running", row.problem
    if row.state is State.LOADING:
        return "Downloading\u2026", row.problem
    if row.state is State.NOT_SET or not row.problem:
        return NO_VALUE, ""
    return f"\u2717 {row.problem.split('. ')[0].rstrip('.')}", row.problem


class SourceDialog(QDialog):
    def __init__(self, host) -> None:
        super().__init__(host)
        self.ui = Ui_SourceDialog()
        self.ui.setupUi(self)
        self._host = host
        self._commit_text = self.ui.pushButton_choiceCommit.text()  # Designer's "From checked-out commit"
        self._role = ""
        self._spec = None
        self._part: PartController | None = None
        self._watched: PartController | None = None
        self._generation = 0  # bumped before every cancel (threading rule 4)
        self._starts: dict[str, int] = {}  # worker key -> generation at start
        self._latest: dict[str, str] = {}  # kind of request -> key of the newest one
        self._job_rows: list[JobRow] = []
        self._choice: tuple[str, str, str] | None = None  # Manual: (project, commit, ref)
        self._has_builds = False
        self.checkout = CheckoutPanel(host, self.ui, self._set_error)  # rule 6: built here, on the GUI thread
        self.checkout.checkedOut.connect(self._on_checked_out)

        header = self.ui.tableWidget_jobs.horizontalHeader()
        for column in (JOB_COLUMN, COMMIT_COLUMN):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        for button in (self.ui.pushButton_choiceCommit, self.ui.pushButton_choiceManual, self.ui.pushButton_choiceLocal):
            button.clicked.connect(self._on_choice)
        self.ui.comboBox_build.currentIndexChanged.connect(self._on_build_changed)
        self.ui.lineEdit_repo.textChanged.connect(self._update_controls)
        self.ui.lineEdit_repo.editingFinished.connect(self._show_repo)
        self.ui.pushButton_browseRepo.clicked.connect(self.browse_repo)
        self.ui.lineEdit_project.textEdited.connect(self._on_project_edited)
        self.ui.lineEdit_project.editingFinished.connect(self._on_project_done)
        self.ui.radioButton_findRef.toggled.connect(self._on_find_mode)
        self.ui.comboBox_ref.currentIndexChanged.connect(self._on_ref_chosen)
        self.ui.comboBox_ref.lineEdit().returnPressed.connect(self._on_ref_typed)
        self.ui.pushButton_refreshRefs.clicked.connect(self.load_refs)
        self.ui.lineEdit_commitHash.textEdited.connect(self._on_hash_edited)
        self.ui.lineEdit_commitHash.textChanged.connect(self._update_controls)
        self.ui.lineEdit_commitHash.returnPressed.connect(self.find_commit)
        self.ui.pushButton_findCommit.clicked.connect(self.find_commit)
        self.ui.tableWidget_jobs.itemSelectionChanged.connect(self._on_job_selected)
        self.ui.lineEdit_localFile.textChanged.connect(self._update_controls)
        self.ui.pushButton_browseLocal.clicked.connect(self.browse_local)
        self.ui.buttonBox_source.accepted.connect(self._on_ok)
        self.ui.buttonBox_source.rejected.connect(self.reject)

    # -- life cycle -----------------------------------------------------------------------
    def prepare(self, role: str) -> None:
        """Called before open(): show the current source of `role` ("ffi", "cal", "bm"…)."""
        self._stop_workers(wait=True)
        self.checkout.stop_workers(wait=True)
        self.checkout.forget()
        self._unwatch()
        host = self._host
        self._role = role
        self._spec = host.profile.part(role)
        self._part = None if role == "cal" else host.parts[role]
        cal = self._part is None
        self.setWindowTitle(f"Choose {self._spec.display_label}")
        self.ui.pushButton_choiceCommit.setText(WORKSPACE_TEXT if cal else self._commit_text)
        self.ui.pushButton_choiceManual.setVisible(not cal)

        builds = host.profile.builds if role == "ffi" else []
        combo = self.ui.comboBox_build
        combo.blockSignals(True)
        combo.clear()
        combo.addItems([b.name for b in builds])
        current = host.current_build() if builds else None
        if current is not None:
            combo.setCurrentIndex(combo.findText(current.name))
        combo.blockSignals(False)
        self._has_builds = bool(builds)  # shown on every page but Local (_show_page)

        self._reset_manual()
        self._set_error("")
        part = self._part
        if cal:
            key = host._part_key("cal")
            self.ui.lineEdit_localFile.setText(host.settings.part_local.get(key, ""))
            self._show_workspace_file()
            local = host.settings.part_modes.get(key) == LOCAL
            choice = self.ui.pushButton_choiceLocal if local else self.ui.pushButton_choiceCommit
        else:
            self.ui.lineEdit_repo.setText(part.repo)
            self.ui.lineEdit_project.setText(part.project)
            self.ui.lineEdit_localFile.setText(part.local_path)
            commit = part.manual.get("commit") or ""
            self.ui.lineEdit_commitHash.setText(commit)
            # Signals blocked: the find mode must not act on the previous role's page (_show_page below).
            for radio in (self.ui.radioButton_findRef, self.ui.radioButton_findCommit):
                radio.blockSignals(True)
            (self.ui.radioButton_findCommit if commit else self.ui.radioButton_findRef).setChecked(True)
            for radio in (self.ui.radioButton_findRef, self.ui.radioButton_findCommit):
                radio.blockSignals(False)
            if part.source == MANUAL and commit:  # keeping the current commit needs no new search
                self._choice = (part.project, commit, part.manual.get("ref") or "")
            choice = {MANUAL: self.ui.pushButton_choiceManual, LOCAL: self.ui.pushButton_choiceLocal}.get(
                part.source, self.ui.pushButton_choiceCommit)
            self._watched = part
            part.firmwareChanged.connect(self._show_part_state)
        choice.setChecked(True)
        self._equal_choice_widths()
        self._show_part_state()
        self._show_page()

    def done(self, result: int) -> None:
        self._stop_workers(wait=True)
        self.checkout.stop_workers(wait=True)
        self._unwatch()
        super().done(result)

    def abort_for_close(self) -> None:
        """The main window is closing: drop every pending result (it cancels and waits itself)."""
        self._generation += 1
        self.checkout.abort_for_close()

    def busy(self) -> bool:
        """A GitLab search or git work of the checkout is running."""
        return self._host._workers.has_running(WORKER_PREFIX) or self.checkout.busy()

    def searching(self) -> bool:
        return self._host._workers.has_running(WORKER_PREFIX)

    def _unwatch(self) -> None:
        if self._watched is not None:
            try:
                self._watched.firmwareChanged.disconnect(self._show_part_state)
            except (RuntimeError, TypeError):
                pass
            self._watched = None

    def _equal_choice_widths(self) -> None:
        """Three (CAL: two) equal choices whose text is never cut: the popup widens if needed."""
        buttons = (self.ui.pushButton_choiceCommit, self.ui.pushButton_choiceManual, self.ui.pushButton_choiceLocal)
        for button in buttons:
            button.setMinimumWidth(0)
        width = max(button.sizeHint().width() for button in buttons)
        for button in buttons:
            button.setMinimumWidth(width)

    # -- workers ----------------------------------------------------------------------------
    def _drop(self, *kinds: str) -> None:
        """Rule 4 for the newest request of each kind: mark it stale, then cancel it."""
        for kind in kinds:
            key = self._latest.pop(kind, None)
            if key is not None:
                self._starts.pop(key, None)
                self._host._workers.cancel(key)

    def _start(self, kind: str, fn: Callable[[WorkerContext], object], on_succeeded) -> None:
        self._drop(kind)  # a newer request of the same kind supersedes the running one
        key = self._host._workers.start(
            f"{WORKER_PREFIX}{kind}", fn,
            on_succeeded=on_succeeded, on_failed=self._on_failed, on_finished=self._on_finished,
        )
        self._starts[key] = self._generation
        self._latest[kind] = key
        self._update_controls()

    def _stop_workers(self, wait: bool) -> None:
        self._generation += 1  # rule 4: results already queued are now stale
        self._starts.clear()
        self._latest.clear()
        if not self.searching():
            return
        for key in self._host._workers.running_keys():
            if key.startswith(WORKER_PREFIX):
                self._host._workers.cancel(key)
        if wait and not self._host._workers.wait_idle(DIALOG_CLOSE_TIMEOUT_S, prefix=WORKER_PREFIX):
            keys = self._host._workers.abandon_running(prefix=WORKER_PREFIX)
            log.warning("GitLab requests did not stop within %.0f s; abandoned: %s", DIALOG_CLOSE_TIMEOUT_S, keys)

    def _stale(self, key: str) -> bool:
        return self._host._closing or self._starts.get(key) != self._generation

    def _on_failed(self, key: str, exc: BaseException) -> None:
        if self._stale(key) or isinstance(exc, CancelledError):
            return
        text = error_text(exc)
        log.error("%s: %s", self.windowTitle(), text)
        self.ui.label_findResult.clear()
        self._choice = None
        self._set_error(text)

    def _on_finished(self, key: str) -> None:
        self._starts.pop(key, None)
        if not self._host._closing:
            self._update_controls()

    def _client_args(self) -> tuple:
        host = self._host
        text = self.ui.lineEdit_project.text().strip() or (self._part.default_project() if self._part else "")
        project = project_path(split_gitlab_url(host.gitlab_url())[1], text)
        return host._client_factory, host.gitlab_settings(), project

    def _can_ask_gitlab(self) -> bool:
        if self._host._client_factory is None or not self._host.gitlab_url():
            self._set_error("GitLab is not set up. Enter the GitLab URL and token in the Setting tab.")
            return False
        return True

    # -- pages ----------------------------------------------------------------------------
    def _page(self):
        cal = self._part is None
        if self.ui.pushButton_choiceLocal.isChecked():
            return self.ui.page_local
        if self.ui.pushButton_choiceManual.isChecked() and not cal:
            return self.ui.page_manual
        return self.ui.page_workspace if cal else self.ui.page_commit

    def _on_choice(self, *_args) -> None:
        self._set_error("")
        self._show_page()

    def _show_page(self) -> None:
        page = self._page()
        stack = self.ui.stackedWidget_source
        stack.setCurrentWidget(page)
        # The popup is as tall as the page shown, not as the tallest page (the commit page holds
        # the checkout list): hidden pages ask for no space.
        for i in range(stack.count()):
            other = stack.widget(i)
            policy = QSizePolicy.Policy.Preferred if other is page else QSizePolicy.Policy.Ignored
            other.setSizePolicy(policy, policy)
        # Local needs no build variant: the file is chosen by hand. The saved variant is kept.
        self.ui.widget_build.setVisible(self._has_builds and page is not self.ui.page_local)
        find = self.ui.page_findRef if self.ui.radioButton_findRef.isChecked() else self.ui.page_findCommit
        self.ui.stackedWidget_find.setCurrentWidget(find)
        if page is self.ui.page_manual and self.ui.radioButton_findRef.isChecked() and self.ui.comboBox_ref.count() == 0:
            self.load_refs()
        if page is self.ui.page_commit:
            self._show_repo()
            if self.checkout.dirty:
                self._set_error(DIRTY_TEXT)
        self._update_controls()
        stack.updateGeometry()
        self.layout().activate()  # the new size policies count before the popup takes its size
        self.resize(self.width(), self.sizeHint().height())

    def _set_error(self, text: str) -> None:
        self.ui.label_sourceError.setText(text)
        self.ui.label_sourceError.setVisible(bool(text))

    def _update_controls(self, *_args) -> None:
        page = self._page()
        idle = not self.searching()
        repo = self.ui.lineEdit_repo.text().strip()
        if page is self.ui.page_commit:
            ok = bool(repo)
        elif page is self.ui.page_manual:
            ok = idle and self._choice is not None
        elif page is self.ui.page_local:
            text = self.ui.lineEdit_localFile.text().strip()
            ok = bool(text) and Path(text).is_file()
            self._set_error(f"File not found: {text}" if text and not ok else "")
        else:
            ok = True
        self.ui.buttonBox_source.button(QDialogButtonBox.StandardButton.Ok).setEnabled(ok)
        # A new search of the same kind supersedes the running one (rule 4), so these stay on.
        self.ui.pushButton_findCommit.setEnabled(bool(self.ui.lineEdit_commitHash.text().strip()))

    # -- build variant --------------------------------------------------------------------
    def _selected_build(self):
        name = self.ui.comboBox_build.currentText()
        if self.ui.widget_build.isVisibleTo(self) and name:
            return self._host.profile.build(name)
        return self._host.current_build()

    def _jobs(self) -> list[str]:
        """The part's jobs for the build chosen here (FFI) or the current one."""
        try:
            return [job for _key, job in self._spec.artifacts(self._selected_build())]
        except ProfileError as exc:
            log.warning("%s: %s", self._spec.display_label, error_text(exc))
            return []

    def _on_build_changed(self, *_args) -> None:
        self._show_part_state()
        if self._page() is not self.ui.page_manual:
            return
        # The jobs of the new build: search again what was searched.
        if self.ui.radioButton_findCommit.isChecked() and (self._choice or self._job_rows):
            self.find_commit()
        elif self.ui.radioButton_findRef.isChecked() and self.ui.comboBox_ref.currentText().strip():
            self._browse(self.ui.comboBox_ref.currentText().strip())

    # -- From checked-out commit ----------------------------------------------------------
    def _show_part_state(self, *_args) -> None:
        part = self._part
        if part is None:
            return
        # The Checked out line is the checkout panel's (the repository in the field); the pipeline
        # is the part's, for the repository it follows now.
        text, status = pipeline_text(part)
        jobs = ", ".join(self._jobs())
        parts = [t for t in (text if text != NO_VALUE else "", f"job {jobs}" if jobs else "") if t]
        self.ui.label_pipeline.setText(" \u00b7 ".join(parts) or NO_VALUE)
        self.ui.label_pipeline.setToolTip(status)

    def browse_repo(self, *_args) -> None:
        path = QFileDialog.getExistingDirectory(self, f"{self._spec.display_label} repository",
                                                self.ui.lineEdit_repo.text().strip())
        if path:
            self.ui.lineEdit_repo.setText(path)
            self._show_repo()

    def _show_repo(self, *_args) -> None:
        """The checkout panel reads the repository in the field (once per repository)."""
        if self._part is None or self._page() is not self.ui.page_commit:
            return
        self.checkout.show_repo(self.ui.lineEdit_repo.text().strip(), self._part.full_project())

    def _on_checked_out(self, path: str) -> None:
        """A checkout ran: the part follows its repository's new commit if it is the one it uses."""
        part = self._part
        if part is not None and not self._host._closing and part.repo and Path(part.repo) == Path(path):
            part.refresh_repo()

    # -- Manual ---------------------------------------------------------------------------
    def _reset_manual(self) -> None:
        """Forget every search (new part, new project). Rule 4: bump, then cancel."""
        self._stop_workers(wait=False)
        self._choice = None
        combo = self.ui.comboBox_ref
        combo.blockSignals(True)
        combo.clear()
        combo.blockSignals(False)
        self._clear_jobs()

    def _clear_jobs(self) -> None:
        self._job_rows = []
        self.ui.tableWidget_jobs.setRowCount(0)
        self.ui.label_findResult.clear()

    def _on_project_edited(self, *_args) -> None:
        self._reset_manual()
        self._set_error("")
        self._update_controls()

    def _on_project_done(self) -> None:
        if (self._page() is self.ui.page_manual and self.ui.radioButton_findRef.isChecked()
                and self.ui.comboBox_ref.count() == 0 and not self.busy()):
            self.load_refs()

    def _on_find_mode(self, *_args) -> None:
        # A search of the other mode must not fill this one; a late branch list would clear the
        # commit's result. Back on Branch / tag, an empty list is read again (_show_page).
        self._drop("commit", "jobs", "refs")
        self._choice = None
        self._clear_jobs()
        self._set_error("")
        self._show_page()

    def _on_hash_edited(self, *_args) -> None:
        self._drop("commit")  # its result is for the hash that was there before
        self._choice = None
        self._clear_jobs()
        self._set_error("")
        self._update_controls()

    def load_refs(self, *_args) -> None:
        if not self._can_ask_gitlab():
            return
        self._set_error("")
        self.ui.label_findResult.setText("Reading branches and tags\u2026")
        self._start("refs", partial(_list_refs, *self._client_args()), self._on_refs)

    def _on_refs(self, key: str, names: list[str]) -> None:
        if self._stale(key):
            return
        self.ui.label_findResult.clear()
        combo = self.ui.comboBox_ref
        wanted = (self._part.manual.get("ref") or "") if self._part is not None else ""
        combo.blockSignals(True)
        combo.clear()
        combo.addItems(names)
        combo.setCurrentIndex(-1)
        combo.blockSignals(False)
        if wanted in names:
            combo.setCurrentIndex(names.index(wanted))  # lists the jobs of the part's ref

    def _on_ref_chosen(self, index: int) -> None:
        if index >= 0:
            self._browse(self.ui.comboBox_ref.itemText(index))

    def _on_ref_typed(self) -> None:
        text = self.ui.comboBox_ref.currentText().strip()
        if text:
            self._browse(text)

    def _browse(self, ref: str) -> None:
        jobs = self._jobs()
        self._choice = None
        self._clear_jobs()
        self._set_error("")
        if not jobs:
            self._set_error("Choose a build variant first.")
            self._update_controls()
            return
        if not self._can_ask_gitlab():
            return
        self.ui.label_findResult.setText(f"Looking for {jobs[0]} on {ref}\u2026")
        self._start("jobs", partial(_browse_jobs, *self._client_args(), ref, jobs[0]), self._on_jobs)

    def _on_jobs(self, key: str, result) -> None:
        if self._stale(key):
            return
        ref, job, rows = result
        self._fill_jobs(rows)
        self.ui.label_findResult.setText("" if rows else f"No successful {job} job on {ref} in the newest pipelines.")

    def find_commit(self, *_args) -> None:
        text = self.ui.lineEdit_commitHash.text().strip()
        if not text:
            return
        jobs = self._jobs()
        self._choice = None
        self._clear_jobs()
        self._set_error("")
        if not jobs:
            self._set_error("Choose a build variant first.")
            self._update_controls()
            return
        if not self._can_ask_gitlab():
            return
        self.ui.label_findResult.setText(f"Looking for {text}\u2026")
        self._start("commit", partial(_find_commit, *self._client_args(), text, jobs), self._on_commit_found)

    def _on_commit_found(self, key: str, result) -> None:
        if self._stale(key):
            return
        commit, branches, rows, not_ready = result
        self._fill_jobs(rows)
        fields = [commit.short_id or commit.id[:SHORT], commit.title, ", ".join(branches)]
        text = " \u00b7 ".join(f for f in fields if f)
        if not_ready is not None:  # OK stays allowed: the part then waits for the pipeline
            text += f"\n{error_text(not_ready)}"
        self.ui.label_findResult.setText(text)
        ref = rows[0].ref if rows else (branches[0] if branches else "")
        # Editing the project drops this result (rule 4), so the field still names its project.
        self._choice = (self.ui.lineEdit_project.text(), commit.id, ref)
        log.info("%s: commit %s found (%s)", self._spec.display_label, commit.id[:SHORT], ", ".join(branches) or "no branch")

    def _fill_jobs(self, rows: list[JobRow]) -> None:
        self._job_rows = list(rows)
        table = self.ui.tableWidget_jobs
        table.blockSignals(True)
        table.setRowCount(len(rows))
        for i, row in enumerate(rows):
            cells = (row.job_name, row.commit[:SHORT], row.when)
            for column, text in enumerate(cells):
                item = QTableWidgetItem(text)
                item.setToolTip(row.commit if column == COMMIT_COLUMN else f"{row.job_name} \u00b7 {row.ref} \u00b7 pipeline #{row.pipeline_id}")
                table.setItem(i, column, item)
        table.blockSignals(False)

    def _on_job_selected(self) -> None:
        """Branch / tag: the chosen job row is the Manual choice (By commit: the commit is)."""
        if not self.ui.radioButton_findRef.isChecked():
            return
        rows = self.ui.tableWidget_jobs.selectionModel().selectedRows()
        index = rows[0].row() if rows else -1
        if 0 <= index < len(self._job_rows):
            row = self._job_rows[index]
            self._choice = (self.ui.lineEdit_project.text(), row.commit, row.ref)
        else:
            self._choice = None
        self._update_controls()

    # -- Local / Workspace -----------------------------------------------------------
    def browse_local(self, *_args) -> None:
        current = self.ui.lineEdit_localFile.text().strip()
        path, _filter = QFileDialog.getOpenFileName(
            self, f"{self._spec.display_label} file", str(Path(current).parent) if current else "", PROGRAM_FILTER)
        if path:
            self.ui.lineEdit_localFile.setText(path)

    def _show_workspace_file(self) -> None:
        instance = self._host.selected_instance()
        if not instance or not instance.get("workspace"):
            self.ui.label_workspaceFile.setText("Select a winIDEA instance.")
            return
        folder = Path(instance["workspace"]).parent
        found = find_cal_files(folder, self._spec.program)
        if len(found) == 1:
            text = str(found[0])
        elif not found:
            text = f"No CAL file ({self._spec.program}) in {folder}."
        else:
            text = f"{len(found)} CAL files in {folder}; choose Local."
        self.ui.label_workspaceFile.setText(text)

    # -- OK -------------------------------------------------------------------------------
    def _on_ok(self) -> None:
        if not self.ui.buttonBox_source.button(QDialogButtonBox.StandardButton.Ok).isEnabled():
            return
        host = self._host
        build_changed = self._apply_build()
        self._apply_source()
        if build_changed:  # BM's job, and FFI's, follow the build
            for part in host.parts.values():
                part.on_build_changed()
        host.rebuild_part_rows()
        self.accept()

    def _apply_build(self) -> bool:
        if not self.ui.widget_build.isVisibleTo(self):
            return False
        name = self.ui.comboBox_build.currentText()
        current = self._host.current_build()
        if not name or (current is not None and current.name == name):
            return False
        settings = self._host.settings
        settings.last_build[settings.last_profile] = name
        self._host._save_settings()
        log.info("Build variant: %s", name)
        return True

    def _apply_source(self) -> None:
        host, page, part = self._host, self._page(), self._part
        local = self.ui.lineEdit_localFile.text().strip()
        if part is None:  # CAL: the settings are its source
            key = host._part_key("cal")
            host.settings.part_modes[key] = LOCAL if page is self.ui.page_local else WORKSPACE
            if page is self.ui.page_local:
                host.settings.part_local[key] = local
            host._save_settings()
            log.info("CAL source: %s", local if page is self.ui.page_local else "workspace (next to the .xjrf)")
            return
        project = self.ui.lineEdit_project.text()
        same_project = (project.strip() or part.default_project()) == part.project
        if page is self.ui.page_commit:
            repo = self.ui.lineEdit_repo.text().strip()
            if not (part.source == COMMIT and part.repo == repo and same_project):
                part.set_commit_source(repo, project)
                log.info("%s source: checked-out commit of %s", part.label, repo)
        elif page is self.ui.page_manual and self._choice is not None:
            chosen_project, commit, ref = self._choice
            same = (part.source == MANUAL and part.manual.get("commit") == commit
                    and (part.manual.get("ref") or "") == ref and same_project)
            if not same:
                part.set_manual_source(chosen_project, commit, ref)
                log.info("%s source: Manual, commit %s (%s)", part.label, commit[:SHORT], ref or "no ref")
        elif page is self.ui.page_local:
            if not (part.source == LOCAL and part.local_path == local):
                part.set_local_source(local)
                log.info("%s source: %s", part.label, local)


class SourceDialogMixin:
    """MainWindow's side of the popup (Task 13 composes it): one dialog, built on the GUI thread."""

    def _init_source_dialog(self) -> None:
        self._source_dialog = SourceDialog(self)  # rule 6: built once, here, on the GUI thread

    def open_source_dialog(self, key: str, *_args) -> None:
        """Choose… of a row (`*_args`: clicked's `checked`). Never during a flash."""
        if self._closing or self.flash_active() or self.profile is None:
            return
        if key != "cal" and key not in self.parts:
            return
        self._source_dialog.prepare(key)
        self._source_dialog.open()  # window-modal: the rows cannot change meanwhile


# -- worker functions (pool thread: no Qt) -------------------------------------------------
def _list_refs(client_factory, settings, project: str, ctx: WorkerContext) -> list[str]:
    client = client_factory(settings)
    project_id = client.get_project_id(project)
    ctx.cancel.raise_if_cancelled()
    return [ref.name for ref in client.list_refs(project_id)]


def _browse_jobs(client_factory, settings, project: str, ref: str, job: str, ctx: WorkerContext):
    client = client_factory(settings)
    project_id = client.get_project_id(project)
    return ref, job, browse_jobs(client, project_id, ref, job_name=job, cancel=ctx.cancel)


def _find_commit(client_factory, settings, project: str, text: str, jobs: list[str], ctx: WorkerContext):
    """(commit, branches, job rows, PipelineNotReady while a job is on its way, else None)."""
    client = client_factory(settings)
    project_id = client.get_project_id(project)
    ctx.cancel.raise_if_cancelled()
    commit, branches = resolve_commit(client, project_id, text)
    ctx.cancel.raise_if_cancelled()
    try:
        rows = find_commit_jobs(client, project_id, commit.id, jobs, cancel=ctx.cancel)
    except PipelineNotReady as exc:
        if not exc.waiting:
            raise  # no pipeline, a manual or failed job: an error, the source stays
        return commit, branches, [], exc
    return commit, branches, rows, None
