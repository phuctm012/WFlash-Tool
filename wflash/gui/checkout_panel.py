"""Checkout inside the Choose… popup's From checked-out commit page (user, 2026-12-23).

It replaces the separate Checkout popup: the branch, Fetch, the newest commits with their pipeline
and the Checkout button live on the page. A press of Checkout runs at once (Cancel of the popup
cannot undo it), then the page reads the repository again.

Every git and GitLab call runs on a pool thread through the host window's WorkerRegistry, under a
"checkout-" key, so closing the main window also waits for it (CLAUDE.md, Threading model):

- Rule 6: the panel is built once, on the GUI thread, with the popup.
- Rule 4: `_generation` is bumped *before* anything is cancelled; a result started under an older
  generation is dropped in its slot.
- Rule 8: every slot handed to the registry is a bound method of this QObject.
- Rule 3: `stop_workers(wait=True)` waits with a bound and parks stragglers (the popup's done()).

Git itself refuses nothing here: `source_repo` refuses a checkout while the repo has local changes
(the button is off then), and never stashes, resets or forces.
"""
from __future__ import annotations

import dataclasses
from functools import partial
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import QCompleter, QHeaderView, QTableWidgetItem

from wflash.core.errors import CancelledError
from wflash.core.logging_setup import get_logger
from wflash.core.source_repo import (
    CommitInfo,
    RepoState,
    checkout_branch,
    checkout_commit,
    fetch,
    is_remote_of_local,
    list_branches,
    list_commits,
    list_local_branches,
    read_state,
)
from wflash.gui.workers import WorkerContext

log = get_logger("ui.checkout")

WORKER_PREFIX = "checkout-"
CLOSE_TIMEOUT_S = 10.0
COMMIT_LIMIT = 50
PIPELINE_LOOKUPS = 15  # one GitLab request per commit: only the newest ones
SHORT = 8
COMMIT_COLUMN, MESSAGE_COLUMN, PIPELINE_COLUMN = range(3)
CHECKOUT_TEXT, PULL_TEXT = "Checkout", "Pull changes"
# Only ✓ and ✗ are symbols (user, 2026-12-23); any other status is a word.
PIPELINE_TEXT = {"success": "\u2713", "failed": "\u2717", "canceled": "Canceled", "running": "Running"}
DIRTY_TEXT = "The repository has local changes: commit or stash them first. WFlash never discards your work."
CURRENT_TIP = "Checked out now"


class CheckoutPanel(QObject):
    checkedOut = Signal(str)  # the repository path, after a checkout or a pull
    activity = Signal(str)  # what the panel is doing, "" when idle: shown on the Flash progress bar

    def __init__(self, host, ui, set_error: Callable[[str], None]) -> None:
        super().__init__(host)
        self._host = host
        self.ui = ui
        self._set_error = set_error
        self._path: Path | None = None
        self._project = ""
        self._generation = 0  # bumped before every cancel (threading rule 4)
        self._keys: dict[str, int] = {}  # running worker key -> generation at start
        self._commits: list[CommitInfo] = []
        self._local_branches: set[str] = set()
        self._state: RepoState | None = None
        header = ui.tableWidget_commits.horizontalHeader()
        for column in range(ui.tableWidget_commits.columnCount()):
            mode = QHeaderView.ResizeMode.Stretch if column == MESSAGE_COLUMN else QHeaderView.ResizeMode.ResizeToContents
            header.setSectionResizeMode(column, mode)
        # Many branches: typing filters the list by any part of the name (user request, 2026-11-09).
        # Designer cannot configure the editable combo's completer.
        completer = ui.comboBox_branch.completer()
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        ui.comboBox_branch.currentIndexChanged.connect(self._on_branch_changed)
        ui.comboBox_branch.editTextChanged.connect(self._update_controls)
        ui.comboBox_branch.lineEdit().returnPressed.connect(self._on_branch_typed)
        ui.pushButton_fetch.clicked.connect(self.fetch_remote)
        ui.pushButton_checkout.clicked.connect(self.checkout_selected)
        ui.tableWidget_commits.itemSelectionChanged.connect(self._update_controls)
        ui.tableWidget_commits.cellDoubleClicked.connect(self._on_commit_double_clicked)

    # -- life cycle -----------------------------------------------------------------------
    def show_repo(self, repo: str, project: str = "", force: bool = False) -> None:
        """Read `repo` (the page's Repository field), unless it is the one already shown."""
        path = Path(repo) if repo else None
        if not force and path == self._path and project == self._project:
            return
        self.stop_workers(wait=False)
        self._path, self._project = path, project
        self._commits, self._local_branches, self._state = [], set(), None
        combo = self.ui.comboBox_branch
        combo.blockSignals(True)
        combo.clear()
        combo.blockSignals(False)
        self.ui.tableWidget_commits.setRowCount(0)
        self.ui.label_checkoutState.setText("-")
        if path is None or not path.is_dir():
            self._update_controls()
            return
        self._start("branches", partial(_read_branches, path), self._on_branches_read, "Reading the repository\u2026")

    def forget(self) -> None:
        """Another part: nothing shown belongs to it."""
        self.show_repo("", force=True)

    def abort_for_close(self) -> None:
        """The main window is closing: drop every pending result (it cancels and waits itself)."""
        self._generation += 1

    def busy(self) -> bool:
        return bool(self._keys)

    @property
    def dirty(self) -> bool:
        return self._state is not None and self._state.dirty

    def _stale(self, key: str) -> bool:
        return self._host._closing or self._keys.get(key) != self._generation

    def _start(self, name: str, fn: Callable[[WorkerContext], object], on_succeeded, status: str) -> None:
        key = self._host._workers.start(
            f"{WORKER_PREFIX}{name}", fn,
            on_succeeded=on_succeeded, on_failed=self._on_failed, on_finished=self._on_finished,
        )
        self._keys[key] = self._generation
        self.ui.label_checkoutStatus.setText(status)
        self.activity.emit(status)
        self._update_controls()

    def stop_workers(self, wait: bool) -> None:
        if not self._keys:
            return
        self._generation += 1  # rule 4: results already queued are now stale
        for key in list(self._keys):
            self._host._workers.cancel(key)
        if wait and not self._host._workers.wait_idle(CLOSE_TIMEOUT_S, prefix=WORKER_PREFIX):
            keys = self._host._workers.abandon_running(prefix=WORKER_PREFIX)
            log.warning("Git work did not stop within %.0f s; abandoned: %s", CLOSE_TIMEOUT_S, keys)
            for key in keys:
                self._keys.pop(key, None)

    def _update_controls(self, *_args) -> None:
        ui = self.ui
        idle = not self.busy()
        dirty = self._state is not None and self._state.dirty
        ui.comboBox_branch.setEnabled(idle and ui.comboBox_branch.count() > 0)
        ui.pushButton_fetch.setEnabled(idle and self._path is not None and self._path.is_dir())
        row = self._selected_row()
        ui.pushButton_checkout.setEnabled(idle and not dirty and row is not None and bool(self._chosen_branch())
                                          and not self._host.flash_active())
        # The text, not the layout, depends on the selection: Designer holds "Checkout".
        if self._is_pull():
            ui.pushButton_checkout.setText(PULL_TEXT)
        elif row is not None:
            ui.pushButton_checkout.setText(f"{CHECKOUT_TEXT} {self._commits[row].commit[:SHORT]}")
        else:
            ui.pushButton_checkout.setText(CHECKOUT_TEXT)

    def _is_pull(self) -> bool:
        """Newest commit of origin/<name> while a local <name> exists: source_repo fast-forwards it."""
        return self._selected_row() == 0 and is_remote_of_local(self._chosen_branch(), self._local_branches)

    def _selected_row(self) -> int | None:
        rows = self.ui.tableWidget_commits.selectionModel().selectedRows()
        return rows[0].row() if rows and rows[0].row() < len(self._commits) else None

    # -- results ------------------------------------------------------------------------
    def _on_failed(self, key: str, exc: BaseException) -> None:
        if self._stale(key):
            log.debug("Dropping the result of stopped git work %s: %s", key, exc)
            return
        if isinstance(exc, CancelledError):
            return
        hint = getattr(exc, "hint", "")
        log.error("%s%s", exc, f" (hint: {hint})" if hint else "")
        self._set_error(f"{exc} {hint}".strip())

    def _on_finished(self, key: str) -> None:
        self._keys.pop(key, None)
        if self._host._closing:
            return
        if not self.busy():
            self.ui.label_checkoutStatus.clear()
            self.activity.emit("")
        self._update_controls()

    def _show_state(self, state: RepoState) -> None:
        self._state = state
        changes = f"{len(state.changes)} file(s) with local changes" if state.dirty else "no local changes"
        self.ui.label_checkoutState.setText(f"{state.branch or '(detached)'} \u00b7 {state.commit[:SHORT]} \u00b7 {changes}")
        self.ui.label_checkoutState.setToolTip(state.commit)
        if state.dirty:
            self._set_error(DIRTY_TEXT)

    def _on_branches_read(self, key: str, result) -> None:
        if self._stale(key):
            return
        state, branches, local = result
        self._local_branches = set(local)
        self._show_state(state)
        combo = self.ui.comboBox_branch
        wanted = self._chosen_branch() or state.branch
        combo.blockSignals(True)
        combo.clear()
        combo.addItems(branches)
        # Editable combo: setCurrentText would only change the text, not the chosen branch.
        combo.setCurrentIndex(branches.index(wanted) if wanted in branches else (0 if branches else -1))
        combo.blockSignals(False)
        self._load_commits()

    def _chosen_branch(self) -> str:
        """The branch the commits belong to: "" while the typed text names no branch."""
        combo = self.ui.comboBox_branch
        index = combo.currentIndex()
        name = combo.itemText(index) if index >= 0 else ""
        return name if name and combo.currentText() == name else ""

    def _on_branch_typed(self) -> None:
        """Enter in the branch field: pick the branch with exactly that name, or say there is none."""
        combo = self.ui.comboBox_branch
        text = combo.currentText().strip()
        index = combo.findText(text)
        if index < 0:
            self._set_error(f"No branch named {text!r}.")
            self._update_controls()
            return
        if index == combo.currentIndex():
            combo.setEditText(combo.itemText(index))
            self._update_controls()
        else:
            combo.setCurrentIndex(index)

    def _on_branch_changed(self, *_args) -> None:
        self._set_error(DIRTY_TEXT if self._state is not None and self._state.dirty else "")
        self._load_commits()

    def _load_commits(self) -> None:
        branch = self._chosen_branch()
        self.ui.tableWidget_commits.setRowCount(0)
        self._commits = []
        if not branch or self._path is None:
            self._update_controls()
            return
        url_of = getattr(self._host, "gitlab_url", None)
        settings = dataclasses.replace(self._host.settings, gitlab_url=url_of() if callable(url_of) else self._host.settings.gitlab_url)
        job = partial(_read_commits, self._path, branch, self._host._client_factory, settings, self._project)
        self._start("commits", job, self._on_commits_read, f"Reading {branch}\u2026")

    def _on_commits_read(self, key: str, result) -> None:
        if self._stale(key):
            return
        branch, commits, pipelines = result
        if branch != self._chosen_branch():
            return  # the user picked another branch meanwhile; its own read is on the way
        self._commits = commits
        current = self._state.commit if self._state is not None else ""
        table = self.ui.tableWidget_commits
        table.setRowCount(len(commits))
        for row, info in enumerate(commits):
            cells = (info.commit[:SHORT], info.subject, pipelines.get(info.commit, ""))
            for column, text in enumerate(cells):
                item = QTableWidgetItem(text)
                tip = info.commit if column == COMMIT_COLUMN else (f"{info.date} \u00b7 {text}" if column == MESSAGE_COLUMN else text)
                if info.commit == current:  # bold, not a symbol: the commit checked out now
                    font = item.font()
                    font.setBold(True)
                    item.setFont(font)
                    tip = f"{CURRENT_TIP} \u00b7 {tip}"
                item.setToolTip(tip)
                table.setItem(row, column, item)
        self._update_controls()

    # -- actions ------------------------------------------------------------------------
    def fetch_remote(self, *_args) -> None:
        if self.busy() or self._path is None:
            return
        self._set_error("")
        self._start("fetch", partial(_fetch_and_read, self._path), self._on_branches_read, "Fetching\u2026")

    def _on_commit_double_clicked(self, row: int, _column: int) -> None:
        self.ui.tableWidget_commits.selectRow(row)
        self.checkout_selected()

    def checkout_selected(self, *_args) -> None:
        row = self._selected_row()
        branch = self._chosen_branch()
        if (self.busy() or row is None or self._path is None or not branch or self._host.flash_active()
                or (self._state is not None and self._state.dirty)):
            return
        commit = self._commits[row].commit
        self._set_error("")
        if row == 0:
            job, what = partial(_checkout, checkout_branch, self._path, branch), branch
        else:
            job, what = partial(_checkout, checkout_commit, self._path, commit), commit[:SHORT]
        doing = f"Pulling {branch}\u2026" if self._is_pull() else f"Checking out {what}\u2026"
        self._start("do", job, self._on_checked_out, doing)

    def _on_checked_out(self, key: str, state: RepoState) -> None:
        if self._stale(key):
            return
        log.info("Checked out %s at %s", state.branch or "(detached)", state.commit[:SHORT])
        self._show_state(state)
        path = self._path
        self.checkedOut.emit(str(path))
        # The page reads the repository again: the branch list and the bold commit move.
        self._start("branches", partial(_read_branches, path), self._on_branches_read, "Reading the repository\u2026")


# -- worker functions (pool thread: no Qt) -------------------------------------------------
def _read_branches(path: Path, ctx: WorkerContext):
    return read_state(path), list_branches(path), list_local_branches(path)


def _fetch_and_read(path: Path, ctx: WorkerContext):
    fetch(path)
    ctx.cancel.raise_if_cancelled()
    return _read_branches(path, ctx)


def _checkout(action, path: Path, target: str, ctx: WorkerContext) -> RepoState:
    action(path, target)
    return read_state(path)


def _read_commits(path: Path, branch: str, client_factory, settings, project: str, ctx: WorkerContext):
    commits = list_commits(path, branch, COMMIT_LIMIT)
    return branch, commits, _pipeline_statuses(client_factory, settings, project, branch, commits, ctx)


def _pipeline_statuses(client_factory, settings, project: str, branch: str, commits, ctx: WorkerContext) -> dict:
    """Best effort: the newest pipeline of each commit, preferring one on this branch. '-' when GitLab is not available."""
    if client_factory is None or not project or not settings.gitlab_url:
        return {c.commit: "-" for c in commits}
    try:
        client = client_factory(settings)
        project_id = client.get_project_id(project)
        statuses = {}
        for info in commits[:PIPELINE_LOOKUPS]:
            ctx.cancel.raise_if_cancelled()
            pipelines = client.list_pipelines_for_commit(project_id, info.commit)
            on_branch = [p for p in pipelines if p.ref and (branch == p.ref or branch.endswith("/" + p.ref))]
            chosen = (on_branch or pipelines)[:1]
            statuses[info.commit] = PIPELINE_TEXT.get(chosen[0].status, chosen[0].status.capitalize()) if chosen else "None"
        return statuses
    except CancelledError:
        raise
    except Exception as exc:  # the column is a convenience; never let it break checkout
        log.warning("Pipeline status not available: %s", exc)
        return {c.commit: "-" for c in commits}
