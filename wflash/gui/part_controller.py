"""One firmware part of the Program Files table: FFI, BM, FBL or HPS (spec 2026-12-21).

No widgets: the rows (part_rows.py) and the Choose… popup (source_dialog.py) show this state
and call these actions. Each part has a source, kept in the settings under "<profile>#<role>":

- COMMIT "From checked-out commit": the firmware follows the commit checked out in the part's
  repository. After a Checkout, a Reload, the window coming back to the front, or a build
  change, the part finds the pipeline of that exact commit and loads its artifacts (cache
  first). A job still on its way is polled every POLL_S seconds for up to WAIT_LIMIT_S.
- MANUAL: a commit chosen in the popup (by branch/tag or by hash); loaded like COMMIT, and at
  start-up taken from the download folder without a network call when it is still there.
- LOCAL: a file on this PC. Its symbol row is "—" (ruling R6).
- NOT_SET: nothing chosen; the row cannot be ticked, and its symbol row is "—" too.

Never during a flash, and it never flashes.

Threading (CLAUDE.md): this is a QObject built on the GUI thread, so its bound methods are
valid slots for WorkerRegistry (rule 8). Every result is dropped unless the generation it
started under is still current (rule 4): `_generation` is bumped before a source change or an
abort cancels anything, and a single superseded load is marked stale (`_invalidate`) before it
is cancelled, so a repository read running at the same time is not lost.
"""
from __future__ import annotations

import json
import time
from functools import partial
from pathlib import Path, PurePath

from PySide6.QtCore import QObject, QTimer, Signal

from wflash.core.artifact_cache import MARKER, NamedArtifactCache, build_cache_path, debug_cache_path
from wflash.core.errors import PipelineNotReady, ProfileError, WFlashError
from wflash.core.file_list import Row, State
from wflash.core.file_matcher import find_files
from wflash.core.firmware_fetch import fetch_named_artifact, find_commit_jobs
from wflash.core.firmware_source import FirmwareSource
from wflash.core.gitlab_url import project_path, split_gitlab_url
from wflash.core.logging_setup import get_logger
from wflash.core.profile import PartSpec
from wflash.core.source_repo import RepoState, read_state
from wflash.gui.workers import WorkerContext

log = get_logger("ui.part")

SHORT = 8
POLL_S = 30
WAIT_LIMIT_S = 60 * 60
COMMIT, MANUAL, LOCAL, NOT_SET = "commit", "manual", "local", ""
NOT_SET_TEXT = "No source chosen. Click Choose\u2026"
NO_SYMBOL = "\u2014"


def _ref_of(source: FirmwareSource) -> str:
    parts = source.detail.split(" · ")
    return parts[1] if len(parts) > 1 else ""


def error_text(exc: BaseException) -> str:
    """Message and hint as one line: "No pipeline for x yet. Push the commit…"."""
    message, hint = str(exc).strip(), str(getattr(exc, "hint", "") or "").strip()
    if hint and message and message[-1] not in ".…!?:":
        message += "."
    return f"{message} {hint}".strip()


def status_line(label: str, source: FirmwareSource) -> str:
    """`FFI: <job> · <branch> · <commit8> · Cached` (spec 3.2)."""
    origin = source.cache_note.split(" · ")[0]
    fields = [source.job_name, _ref_of(source), source.commit[:SHORT], origin]
    return f"{label}: " + " · ".join(f for f in fields if f)


def read_manual(text: str, role: str) -> dict:
    """`part_manual` value -> {"commit", "ref", "files"}.

    An old value `{role: {path, source}}` (GitLab tab, 2026-11-09) is read as `files`: the
    part's own role is its program, "elf" the App symbol; the commit and ref come from them.
    """
    try:
        data = json.loads(text or "{}")
    except ValueError:
        data = {}
    if not isinstance(data, dict):
        data = {}
    if "commit" in data or "files" in data:
        files = data.get("files")
        return {"commit": str(data.get("commit") or ""), "ref": str(data.get("ref") or ""),
                "files": dict(files) if isinstance(files, dict) else {}}
    files = {}
    for old, entry in data.items():
        key = "symbol" if old == "elf" else "program" if old == role else None
        if key and isinstance(entry, dict):
            files[key] = entry
    commit = ref = ""
    for key in ("program", "symbol"):
        source = (files.get(key) or {}).get("source")
        if isinstance(source, dict) and source.get("commit") and not commit:
            commit = str(source["commit"])
            detail = str(source.get("detail") or "").split(" · ")
            ref = detail[1] if len(detail) > 1 else ""
    return {"commit": commit, "ref": ref, "files": files}


class PartController(QObject):
    """State and actions of one part; the rows and the popup show it."""

    firmwareChanged = Signal()
    busyChanged = Signal()
    progress = Signal(object, str)  # percent or None, text (shown on the Flash bar)

    def __init__(self, host, spec: PartSpec) -> None:
        if spec.role == "cal":
            raise ValueError("The CAL part has no PartController: its row is built from the workspace.")
        super().__init__(host)
        self.host = host
        self.spec = spec
        self.role = spec.role
        self.label = spec.display_label

        self.profile = None
        self.profile_file = ""
        self.source = NOT_SET
        self.repo = ""
        self.project = spec.project or ""
        self.manual: dict = {"commit": "", "ref": "", "files": {}}
        self.local_path = ""
        self.status = ""
        self.load_percent: int | None = None  # the running download, for the File cell
        self.load_text = ""
        self.repo_state: RepoState | None = None
        self.loaded: dict[str, tuple[Path, FirmwareSource]] = {}
        self._loaded_key: tuple | None = None  # (commit, jobs, project) last tried; blocks automatic retries
        self._loaded_for: tuple | None = None  # (commit, jobs, project) of what `loaded` holds
        self._generation = 0
        self._starts: dict[str, int] = {}  # worker key -> generation at start (rule 4)
        self._repo_key: str | None = None
        self._load_key: str | None = None
        self._load_for: tuple | None = None
        self._reported: tuple | None = None  # a failure already logged for this key
        self._failed = False  # the last load failed; `_loaded_key` then blocks only automatic retries
        self._pending_after_flash = False
        self._wait_started: float | None = None
        self._wait_timer = QTimer(self)  # rule 6: built here, on the GUI thread
        self._wait_timer.setSingleShot(True)
        self._wait_timer.timeout.connect(self._on_wait_tick)

    # -- configuration ------------------------------------------------------------------
    def key(self) -> str:
        return f"{self.profile_file}#{self.role}"

    def default_project(self) -> str:
        return self.spec.project or ""

    def full_project(self) -> str:
        text = self.project.strip() or self.default_project()
        return project_path(split_gitlab_url(self.host.gitlab_url())[1], text)

    def _artifacts(self) -> list[tuple[str, str]]:
        """[("program", job), ("symbol", job)?] of the current build; [] when it needs one and has none."""
        try:
            return self.spec.artifacts(self.host.current_build())
        except ProfileError as exc:
            log.warning("%s: %s", self.label, error_text(exc))
            return []

    def jobs(self) -> list[str]:
        return [job for _key, job in self._artifacts()]

    def configure(self, profile, profile_file: str) -> None:
        """A profile was selected: take the part's source from the settings."""
        self.abort()
        self.profile = profile
        self.profile_file = profile_file
        self._reset_firmware()
        self.repo_state = None
        settings = self.host.settings
        key = self.key()
        self.repo = settings.part_repos.get(key, "")
        self.project = settings.part_projects.get(key, "") or self.default_project()
        self.local_path = settings.part_local.get(key, "")
        self.manual = read_manual(settings.part_manual.get(key, ""), self.role)
        mode = settings.part_modes.get(key)
        if mode is None:  # never chosen: a repository already set means From checked-out commit
            mode = COMMIT if self.repo else NOT_SET
        self.source = mode if mode in (COMMIT, MANUAL, LOCAL) else NOT_SET
        if self.source == MANUAL:
            self._start_manual()
        elif self.source == COMMIT and not self.repo:
            self._show_status(f"Choose the {self.label} repository, or another source.")
        else:
            self._show_status("")
        self.refresh_repo()

    # -- choosing the source (each action saves) ------------------------------------------
    def set_commit_source(self, repo: str, project: str) -> None:
        self._switch(COMMIT)
        self.repo = repo.strip()
        self._set_project(project)
        repos = self.host.settings.part_repos
        if self.repo:
            repos[self.key()] = self.repo
        else:
            repos.pop(self.key(), None)
        self.repo_state = None
        self._save_mode()
        self._show_status("" if self.repo else f"Choose the {self.label} repository, or another source.")
        self.refresh_repo()

    def set_manual_source(self, project: str, commit: str, ref: str) -> None:
        commit = commit.strip()
        before = self.full_project()
        self._set_project(project)
        same = commit == self.manual.get("commit") and self.full_project() == before
        files = self.manual.get("files", {}) if same else {}
        self._switch(MANUAL)
        self.manual = {"commit": commit, "ref": ref.strip(), "files": files}
        self._save_manual()
        self._save_mode()
        self._start_manual()
        self.refresh_repo()  # the popup still shows the repository of the part

    def set_local_source(self, path: str) -> None:
        self._switch(LOCAL)
        self.local_path = path.strip()
        local = self.host.settings.part_local
        if self.local_path:
            local[self.key()] = self.local_path
        else:
            local.pop(self.key(), None)
        self._save_mode()
        self._show_status("")

    def clear_source(self) -> None:
        self._switch(NOT_SET)
        self._save_mode()
        self._show_status("")

    def _switch(self, source: str) -> None:
        """Drop everything of the previous source. Rule 4: bump the generation, then cancel."""
        self._generation += 1
        self.host._workers.cancel(self._load_key)
        self._stop_waiting()
        self._pending_after_flash = False
        self.source = source
        self._reset_firmware()

    def _reset_firmware(self) -> None:
        self.loaded = {}
        self._loaded_key = self._loaded_for = self._load_for = self._reported = None
        self._failed = False
        self.status = ""

    def _set_project(self, project: str) -> None:
        text = project.strip()
        projects = self.host.settings.part_projects
        if not text or text == self.default_project():
            projects.pop(self.key(), None)
            self.project = self.default_project()
        else:
            projects[self.key()] = text
            self.project = text

    def _save_mode(self) -> None:
        self.host.settings.part_modes[self.key()] = self.source
        self.host._save_settings()

    def _save_manual(self) -> None:
        self.host.settings.part_manual[self.key()] = json.dumps(self.manual)

    def open_checkout(self, *_args) -> None:
        if self.repo and not self.host.flash_active() and not self.host._closing:
            self.host.open_checkout_for(self, Path(self.repo))

    # -- queries ------------------------------------------------------------------------
    def busy(self) -> bool:
        return self.host._workers.is_running(self._repo_key) or self.host._workers.is_running(self._load_key)

    def loading(self) -> bool:
        return self.host._workers.is_running(self._load_key)

    def waiting(self) -> bool:
        return self._wait_timer.isActive()

    def target_commit(self) -> str | None:
        if self.source == COMMIT:
            return self.repo_state.commit if self.repo_state is not None else None
        if self.source == MANUAL:
            return self.manual.get("commit") or None
        return None

    def commit_key(self) -> tuple | None:
        commit = self.target_commit()
        jobs = self.jobs()
        if not commit or not jobs:
            return None
        return (commit, tuple(jobs), self.full_project())

    def stale_reason(self) -> str:
        """The firmware held must be that of the target commit, build and project (CLAUDE.md:
        never from another commit). "" when it is, or nothing is loaded."""
        if self.source not in (COMMIT, MANUAL) or not self.loaded:
            return ""
        key = self.commit_key()
        if key == self._loaded_for:
            return ""
        if self.source == COMMIT and self.repo_state is None:
            return f"{self.label}: the repository cannot be read. Reload it, or choose another source."
        target = self.target_commit() or ""
        if self._loaded_for is not None and self._loaded_for[0] != target:
            where = "the repository is at" if self.source == COMMIT else "Manual is set to"
            return (f"{self.label} firmware is for commit {self._loaded_for[0][:SHORT]}, but {where} "
                    f"{target[:SHORT]}. Wait for its pipeline, or choose another source.")
        return self._mismatch_reason(key)

    def _mismatch_reason(self, key: tuple | None) -> str:
        """Same commit, but the build (its jobs) or the project changed: say what is held, what is
        wanted, and why the wanted one is not there (user report: a manual job, 2026-11-10)."""
        held, wanted = self._loaded_for, key
        if held is None or wanted is None:
            what = "the selected build"
        elif held[2] != wanted[2]:
            what = f"project {wanted[2]} (it is from {held[2]})"
        else:
            pairs = [(h, w) for h, w in zip(held[1], wanted[1]) if h != w] or [(", ".join(held[1]), ", ".join(wanted[1]))]
            what = f"{pairs[0][1]} (it is from {pairs[0][0]})"
        if self.loading() or self.waiting():
            why = "Loading it…"
        elif self._failed and self._load_for == wanted:
            why = self.status
        else:
            why = "Click Reload."
        return f"{self.label} firmware is not from {what}. {why}"

    # -- rows ---------------------------------------------------------------------------
    def program_row(self, ticked: bool, offset: int | None) -> Row:
        state, path, problem, commit = self._row_state("program", self.spec.program)
        return Row(self.role, self.label, path, ticked and state is not State.NOT_SET, state,
                   offset, self.spec.offset, commit, problem)

    def symbol_row(self, ticked: bool) -> Row | None:
        if self.spec.symbol is None:
            return None
        key, label = f"sym:{self.role}", self.spec.symbol_label
        if self.source in (LOCAL, NOT_SET):  # ruling R6: nothing follows a Local part or no source
            return Row(key, label, None, False, State.NOT_SET, problem=NO_SYMBOL)
        artifact = "symbol" if any(k == "symbol" for k, _job in self._artifacts()) else "program"
        state, path, problem, commit = self._row_state(artifact, self.spec.symbol.pattern)
        return Row(key, label, path, ticked and state is not State.NOT_SET, state, commit=commit, problem=problem)

    def _row_state(self, artifact: str, pattern: str) -> tuple[State, Path | None, str, str]:
        """(state, file, problem, short commit) of the row taking `pattern` from `artifact`."""
        if self.source == NOT_SET:
            return State.NOT_SET, None, NOT_SET_TEXT, ""
        if self.source == LOCAL:
            if not self.local_path:
                return State.MISSING, None, "No file chosen. Click Choose\u2026", ""
            path = Path(self.local_path)
            if not path.is_file():
                return State.MISSING, path, f"File not found: {path}", ""
            return State.READY, path, "", ""
        pending = (self.target_commit() or "")[:SHORT]
        if self.loading():
            return State.LOADING, None, self.loading_text(), pending
        if self.waiting():
            return State.WAITING, None, self.status, pending
        stale = self.stale_reason()
        if stale:
            return State.FAILED, None, stale, ""
        if self._failed or artifact not in self.loaded:
            if self.busy():  # the repository is being read
                return State.LOADING, None, "Reading the repository\u2026", ""
            return State.FAILED, None, self.status or "Not loaded yet. Click Reload.", ""
        folder, source = self.loaded[artifact]
        matches = find_files(folder, pattern)
        if len(matches) != 1:
            return State.FAILED, None, f"{len(matches)} files match {pattern} in the artifact; choose Local.", ""
        return State.READY, matches[0], "", source.commit[:SHORT]

    def _show_status(self, text: str | None = None) -> None:
        if text is None:
            labels = {"program": self.label, "symbol": self.spec.symbol_label}
            text = "\n".join(status_line(labels[key], src) for key, (_p, src) in self.loaded.items())
        self.status = text
        self.firmwareChanged.emit()

    # -- repository ---------------------------------------------------------------------
    def refresh_repo(self, *_args) -> None:
        if self.profile is None or self.host._closing or not self.repo:
            return
        if self.host._workers.is_running(self._repo_key) and self._starts.get(self._repo_key) == self._generation:
            return
        self._repo_key = self.host._workers.start(
            f"part-repo-{self.role}", partial(_read_repo, Path(self.repo)),
            on_succeeded=self._on_repo_read, on_failed=self._on_repo_failed, on_finished=self._on_worker_finished,
        )
        self._starts[self._repo_key] = self._generation
        self.busyChanged.emit()

    def reload(self, *_args) -> None:
        """Reload: read the repository again and try the load again, even after a failure."""
        self.retry()
        if self.source == COMMIT:
            self.refresh_repo()
        elif self.source == MANUAL:
            self.load_for_target()

    def retry(self) -> None:
        """Forget a failed load so the next trigger tries again (connection or settings changed)."""
        if self._failed and not self.loading():
            self._loaded_key = None
            self._reported = None

    def on_window_activated(self) -> None:
        if self.profile is None or self.host.flash_active():
            return
        if self.source == COMMIT and self.repo:
            self.refresh_repo()
        elif self.source == LOCAL:
            self.firmwareChanged.emit()  # the file may have gone meanwhile

    def on_build_changed(self) -> None:
        self._stop_waiting()
        self._reported = None
        if self.source in (COMMIT, MANUAL):
            self.load_for_target()
            self.firmwareChanged.emit()

    def set_flashing(self, flashing: bool) -> None:
        if not flashing and self._pending_after_flash:
            self._pending_after_flash = False
            self.load_for_target()

    def _stale(self, key: str) -> bool:
        return self.host._closing or self._starts.pop(key, None) != self._generation

    def _invalidate(self, key: str | None) -> None:
        """Rule 4 for one worker: mark its result stale, then cancel it."""
        self._starts.pop(key, None)
        self.host._workers.cancel(key)

    def _on_repo_read(self, key: str, state: RepoState) -> None:
        if self._stale(key):
            return
        moved = self.repo_state is None or self.repo_state.commit != state.commit
        self.repo_state = state
        if self.source == COMMIT:
            if moved:
                self._stop_waiting()
            self.load_for_target()
        self.firmwareChanged.emit()

    def _on_repo_failed(self, key: str, exc: BaseException) -> None:
        if self._stale(key):
            return
        self.repo_state = None
        if self.source == COMMIT:
            self._show_status(error_text(exc))
        else:
            self.firmwareChanged.emit()

    # -- loading a commit (COMMIT and MANUAL) ---------------------------------------------
    def load_for_target(self, *_args) -> None:
        """Load the artifacts of the target commit, unless they are loaded or being loaded."""
        if self.profile is None or self.source not in (COMMIT, MANUAL) or self.host._closing:
            return
        key = self.commit_key()
        if key is None or key == self._loaded_key or (self.loading() and key == self._load_for):
            return
        if self.host.flash_active():
            self._pending_after_flash = True
            self._show_status("Loads after the flash.")
            return
        if self.loading():
            self._invalidate(self._load_key)  # the target moved on: the old load is stale
        sha = key[0]
        build = self.host.current_build()
        if self.source == COMMIT:
            ref = (self.repo_state.branch if self.repo_state else "") or "detached"
        else:
            ref = self.manual.get("ref") or "manual"
        artifacts = self._artifacts()
        keys = [name for name, _job in artifacts]
        rels = [self._cache_rel(name, job, sha, ref, build) for name, job in artifacts]
        # Every part's loaded folders, read here on the GUI thread: the cache prune of this load
        # must not delete what another part (or this one, until it is replaced) shows and flashes.
        loaded = list(self.host.loaded_artifact_folders())
        self._load_for = key
        self.load_percent, self.load_text = None, ""
        self._show_status(f"Looking for {', '.join(key[1])} of {sha[:SHORT]}…")
        self._load_key = self.host._workers.start(
            f"part-load-{self.role}",
            partial(_load_commit, self.host._client_factory, self.host.gitlab_settings(), key[2], sha,
                    list(key[1]), keys, rels, loaded),
            on_succeeded=self._on_loaded, on_failed=self._on_load_failed,
            on_finished=self._on_worker_finished, on_progress=self._on_progress,
        )
        self._starts[self._load_key] = self._generation
        self.busyChanged.emit()

    def _cache_rel(self, artifact: str, job: str, sha: str, ref: str, build) -> PurePath:
        if self.role == "ffi" and build is not None:
            return build_cache_path(ref, sha, build.name, "FFI" if artifact == "program" else "ELF")
        return debug_cache_path(self.role, ref, sha, job)

    def loading_text(self) -> str:
        """What the File cell says while this part loads: the download and its percent."""
        if self.load_text:
            return f"{self.load_text}\u2026 {self.load_percent} %" if self.load_percent is not None else f"{self.load_text}\u2026"
        return self.status or "Loading\u2026"

    def _on_progress(self, percent, text: str) -> None:
        if not self.host._closing:
            self.load_percent, self.load_text = percent, text
            self.progress.emit(percent, text)

    def _on_loaded(self, key: str, results) -> None:
        if self._stale(key) or self.source not in (COMMIT, MANUAL):
            return
        waited = self._wait_started is not None
        self._failed = False
        self.loaded = {name: (path, source) for name, path, source in results}
        self._loaded_key = self._loaded_for = self._load_for
        self._reported = None
        self._stop_waiting()
        for name, path, source in results:
            log.info("%s %s loaded: %s (%s) from %s", self.label, name, source.title, source.cache_note, path)
        if self.source == MANUAL:  # taken from the download folder at the next start-up
            self.manual["files"] = {name: {"path": str(path), "source": source.to_dict()}
                                    for name, path, source in results}
            self._save_manual()
            self.host._save_settings()
        self._show_status()
        if waited:  # the user may be elsewhere while the pipeline ran (spec 4.9)
            commit = (self.target_commit() or "")[:SHORT]
            self.host.notify(f"Firmware ready: {self.label} {commit}".strip())

    def _on_load_failed(self, key: str, exc: BaseException) -> None:
        if self._stale(key):
            return
        if isinstance(exc, PipelineNotReady) and exc.waiting:
            self._start_waiting()
            self._show_status(str(exc))
            return
        self._stop_waiting()
        self._failed = True
        text = error_text(exc)
        if self._reported != self._load_for:
            self._reported = self._load_for
            log.warning("%s: %s", self.label, text)
        if not isinstance(exc, WFlashError):
            log.error("Loading %s failed: %s", self.label, exc)
        # Not retried until something changes: commit, build, source, the connection, or Reload.
        self._loaded_key = self._load_for
        self._show_status(text)

    def _on_worker_finished(self, _key: str) -> None:
        if self.host._closing:
            return
        self.load_percent, self.load_text = None, ""
        self.busyChanged.emit()
        self.firmwareChanged.emit()  # the row leaves LOADING

    # -- waiting for a pipeline ---------------------------------------------------------
    def _start_waiting(self) -> None:
        now = time.monotonic()
        if self._wait_started is None:
            self._wait_started = now
            log.info("%s: waiting for the pipeline of %s", self.label, (self.target_commit() or "?")[:SHORT])
        if now - self._wait_started >= WAIT_LIMIT_S:
            self._stop_waiting()
            self._failed = True
            self._loaded_key = self._load_for
            self._show_status("Stopped waiting after 60 min.")
            return
        self._loaded_key = None
        self._wait_timer.start(int(POLL_S * 1000))

    def _stop_waiting(self) -> None:
        self._wait_timer.stop()
        self._wait_started = None

    def _on_wait_tick(self) -> None:
        if self.host._closing or self.source not in (COMMIT, MANUAL):
            return
        self._load_for = None
        self.load_for_target()

    # -- manual -------------------------------------------------------------------------
    def _start_manual(self) -> None:
        if self._restore_manual():
            return
        if not self.manual.get("commit"):
            self._show_status("Choose a job: click Choose\u2026")
            return
        self.load_for_target()

    def _restore_manual(self) -> bool:
        """Every artifact of the chosen commit still in the download folder: take them, no network."""
        commit = self.manual.get("commit")
        artifacts = self._artifacts()
        if not commit or not artifacts:
            return False
        restored = {}
        for name, job in artifacts:
            entry = self.manual.get("files", {}).get(name)
            try:
                path, source = Path(entry["path"]), FirmwareSource(**entry["source"])
            except (KeyError, TypeError):
                return False
            if not (path / MARKER).is_file() or source.commit != commit or (source.job_name and source.job_name != job):
                return False
            restored[name] = (path, source)
        self.loaded = restored
        self._loaded_key = self._loaded_for = self.commit_key()
        self._failed = False
        log.info("%s: taken from the download folder (%s)", self.label, commit[:SHORT])
        self._show_status()
        return True

    def loaded_folders(self) -> list[Path]:
        """The download-folder entries this part's rows use now."""
        return [path for path, _source in self.loaded.values()]

    # -- life cycle ---------------------------------------------------------------------
    def abort(self) -> None:
        """Drop pending results and stop waiting (profile change, close). Rule 4: bump first."""
        self._generation += 1
        self._stop_waiting()
        self._pending_after_flash = False
        for key in (self._repo_key, self._load_key):
            if key is not None:
                self.host._workers.cancel(key)


def _read_repo(path: Path, _ctx: WorkerContext) -> RepoState:
    return read_state(path)


def _load_commit(client_factory, settings, project: str, sha: str, jobs: list[str], keys: list[str],
                 rels: list[PurePath], loaded: list[Path], ctx: WorkerContext):
    """Worker: the named jobs of the commit's newest good pipeline, into folders named after them.

    `loaded` are the folders the parts show now (absolute: the cache root joined with one stays it);
    the cache prune keeps them as well as this load's other folders.
    """
    client = client_factory(settings)
    project_id = client.get_project_id(project)
    rows = find_commit_jobs(client, project_id, sha, jobs, cancel=ctx.cancel)
    cache = NamedArtifactCache(settings.resolved_cache_dir(), settings.max_cached_jobs)
    results = []
    for key, row, rel in zip(keys, rows, rels):
        keep = [*(other for other in rels if other != rel), *loaded]

        def on_bytes(done: int, total: int, row=row) -> None:
            text = f"Downloading {row.job_name} artifact ({sha[:SHORT]})"
            ctx.progress(int(done * 100 / total) if total else None, text)

        path, source = fetch_named_artifact(client, project, project_id, row, cache, rel, on_bytes, ctx.cancel, keep)
        results.append((key, path, source))
    return results
