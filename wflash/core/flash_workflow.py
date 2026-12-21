"""Flash sequence.

With a file list (FlashRequest.files): connect → back up winIDEA's lists → write the list → read it
back → download → reset. Nothing is rolled back (user decision 2026-12-21): winIDEA keeps what WFlash
wrote and the error says how to recover. Without one, the older path: validate entries → set paths →
download → reset, with rollback.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from pathlib import PureWindowsPath
from typing import Callable

from wflash.core.backups import BackupStore
from wflash.core.cancel import CancelToken
from wflash.core.debug_bundle import DebugContext
from wflash.core.errors import FlashError, MappingError, WFlashError, WinIDEAError
from wflash.core.file_list import FileList
from wflash.core.file_matcher import MappingRow
from wflash.core.flash_plan import ProgramRow, SymbolRow, make_plan
from wflash.core.profile import Profile
from wflash.core.logging_setup import get_logger
from wflash.core.winidea_adapter import ProgressCallback, WinIDEAAdapter, _same_workspace
from wflash.core.winidea_files import check_written, restore_snapshot, snapshot, symbol_template, write_file_list

log = get_logger("flash")

ROLLBACK_FAILED_HINT = (
    "ROLLBACK FAILED \u2014 the winIDEA workspace may still point to the new files; "
    "check the download/symbol file list in winIDEA before flashing again. "
)

KEPT_HINT = (
    "winIDEA keeps the file list WFlash wrote. Fix the cause and press Flash again, flash by hand with "
    "Debug > Download, or use Tools > Restore winIDEA files…. "
)


# A restore that fails once it has started writing (Tools > Restore winIDEA files…).
MIXED_HINT = (
    "winIDEA may now hold a mix of the old and the new file list: check Hardware > Winbond and the "
    "Symbol Files in winIDEA, then restore again, or flash by hand with Debug > Download. "
)


class Step(str, Enum):
    CONNECT = "Connecting to winIDEA"
    BACKUP = "Saving the winIDEA file list"
    WRITE = "Writing the file list to winIDEA"
    CHECK = "Reading the file list back"
    VALIDATE = "Checking workspace entries"
    SET_PATHS = "Updating file paths"
    DOWNLOAD = "Downloading to external flash"
    PROGRAM = "Programming external flash"  # begin_program runs: it cannot be stopped
    VERIFY = "Verifying flash samples"
    RESET = "Resetting target"
    ROLLBACK = "Restoring previous paths"
    DONE = "Done"


@dataclass
class FlashRequest:
    instance_id: str
    mapping: list[MappingRow]
    reset: bool = True
    run: bool = False
    timeout_s: int = 600
    verify: bool = False
    profile: Profile | None = None  # a profile with builds selects the planned flash
    advanced: bool = False  # Advanced Debug: flash BM and FBL too
    cal_file: str = ""  # CAL file name next to the workspace
    # Switch Debugger on: turns the ECU off and on, used by the adapter instead of a reset (B1, 2026-11-12).
    power_cycle: Callable[[], None] | None = None
    # The file list path (spec 2026-12-21); without files, the older mapping path (until Task 14).
    files: FileList | None = None
    symbol_app: str = "App_M7"
    program: bool = True  # False: Load to winIDEA, which writes the list and never programs
    backups: BackupStore | None = None


class FlashWorkflow:
    def __init__(
        self,
        adapter: WinIDEAAdapter,
        ctx: DebugContext,
        on_step: Callable[[Step], None] | None = None,
        on_progress: ProgressCallback | None = None,
    ) -> None:
        self.adapter = adapter
        self.ctx = ctx
        self._on_step = on_step or (lambda step: None)
        self._on_progress = on_progress or (lambda percent, message: None)
        self._rollback_failed = False
        self._written = False

    def run(self, req: FlashRequest, cancel: CancelToken) -> None:
        if req.files is None:
            self._check_mapping(req)
        self._rollback_failed = False
        self._written = False
        try:
            self._step(Step.CONNECT)
            self.adapter.connect(req.instance_id)
            try:
                self.ctx.adapter_info = dict(self.adapter.get_info())
                log.info("winIDEA: %s", self.ctx.adapter_info)
                if req.files is not None:
                    self._run_file_list(req, cancel)
                else:
                    self._run_connected(req, cancel)
            finally:
                self._disconnect()
        except WFlashError as exc:
            self._mark_failure(exc)
            raise
        except Exception as exc:
            self.ctx.add_error(exc)
            wrapped = FlashError(f"{type(exc).__name__}: {exc}")
            self._mark_failure(wrapped)
            raise wrapped from exc
        self._step(Step.DONE)

    def _check_mapping(self, req: FlashRequest) -> None:
        missing = [row.target for row in req.mapping if not row.ok]
        if missing:
            raise MappingError(
                f"No file selected for: {', '.join(missing)}",
                hint="Choose a file for every red row in the mapping table.",
            )
        gone = [row.selected.name for row in req.mapping if row.selected is None or not row.selected.is_file()]
        if gone:
            raise MappingError(
                f"Selected file no longer exists: {', '.join(gone)}",
                hint="The artifact cache may have been cleared or pruned. Download the artifact again.",
            )
        self.ctx.mapping = [row.to_dict() for row in req.mapping]

    def _run_file_list(self, req: FlashRequest, cancel: CancelToken) -> None:
        """Back up, write, read back; then program unless it is a Load. No rollback on this path."""
        files, app = req.files, req.symbol_app
        workspace = self.ctx.adapter_info.get("workspace", "")
        self._step(Step.BACKUP)
        before = snapshot(self.adapter, app)
        self.ctx.snapshot_lists("before", before)
        if req.backups is not None:
            req.backups.save_if_new(workspace, before)  # before the first write
        cancel.raise_if_cancelled()
        self._step(Step.WRITE)
        self._written = True  # from here on an error leaves winIDEA with (part of) the new list
        after = write_file_list(self.adapter, files, app, symbol_template(before))
        self._step(Step.CHECK)
        self.ctx.snapshot_lists("after_set", after)
        check_written(files, after)
        if req.backups is not None:
            req.backups.record_written(workspace, after)  # only once the read-back matched
        if not req.program:
            log.info("Loaded the file list into winIDEA; nothing programmed")
            return
        cancel.raise_if_cancelled()
        self._step(Step.DOWNLOAD)
        self._download(req, cancel)
        self._finish(req)

    def _run_connected(self, req: FlashRequest, cancel: CancelToken) -> None:
        self._step(Step.VALIDATE)
        if req.profile is not None and req.profile.builds:
            self._run_planned(req, cancel)
            return
        current = self._read_current("before")
        self._check_targets(req.mapping, current)
        old = {(row.kind, row.target): current[row.kind][row.target] for row in req.mapping}
        written: list[tuple[str, str, str]] = []
        cancel.raise_if_cancelled()
        try:
            self._step(Step.SET_PATHS)
            for row in req.mapping:
                # Recorded before the call: a set that raises may still have been applied.
                written.append((row.kind, row.target, old[(row.kind, row.target)]))
                self._set_path(row.kind, row.target, str(row.selected.resolve()))
            self._read_current("after_set")
            cancel.raise_if_cancelled()
            self._step(Step.DOWNLOAD)
            self._download(req, cancel)
        except BaseException:
            self._rollback(written)
            raise
        self._finish(req)

    def _download(self, req: FlashRequest, cancel: CancelToken) -> None:
        # power_cycle only when Switch Debugger is on: the call is then exactly what it was before B1.
        extra = {"power_cycle": req.power_cycle} if req.power_cycle is not None else {}

        def on_program(active: bool) -> None:
            # PROGRAM: Cancel locks (the real adapter); back to DOWNLOAD when a retry is decided.
            self._step(Step.PROGRAM if active else Step.DOWNLOAD)

        self.adapter.download(self._on_progress, cancel, req.timeout_s, on_program=on_program, **extra)

    def _finish(self, req: FlashRequest) -> None:
        if req.verify:
            # Outside the rollback: the flash has happened, the new paths describe what is on it.
            self._step(Step.VERIFY)
            self.adapter.verify_flash(self._on_progress)
        if req.reset:
            self._step(Step.RESET)
            self.adapter.reset(run=req.run)

    def _run_planned(self, req: FlashRequest, cancel: CancelToken) -> None:
        """Check the whole workspace, then set paths and ticks; a failure restores the paths only.

        Ticks stay as WFlash set them, even after a failure (user decision): they show the
        configuration chosen in WFlash, such as Advanced Debug off.
        """
        program_rows = self.adapter.read_program_rows()
        symbol_rows = self.adapter.read_symbol_rows()
        self.ctx.snapshot_rows("before", program_rows, symbol_rows)
        files = {row.target: row.selected.resolve() for row in req.mapping if row.selected is not None}
        plan = make_plan(req.profile, req.advanced, program_rows, symbol_rows, files, req.cal_file)
        cancel.raise_if_cancelled()
        changed: list[ProgramRow | SymbolRow] = []
        try:
            self._step(Step.SET_PATHS)
            for change in plan.programs:
                if change.new_path is not None:
                    changed.append(change.row)  # before the call: a failed set may have applied
                log.info("Row %d %s: path %s, tick %s", change.row.index, change.row.name, change.new_path, change.tick)
                self.adapter.set_program_row(change.row.index, change.new_path, change.tick)
            for change in plan.symbols:
                if change.new_path is not None:
                    changed.append(change.row)
                log.info("Symbol %s: path %s, tick %s", change.row.name, change.new_path, change.tick)
                self.adapter.set_symbol_row(change.row.app_index, change.row.file_index, change.new_path, change.tick)
            self.ctx.snapshot_rows("after_set", self.adapter.read_program_rows(), self.adapter.read_symbol_rows())
            cancel.raise_if_cancelled()
            self._step(Step.DOWNLOAD)
            self._download(req, cancel)
        except BaseException:
            self._restore_row_paths(changed)
            raise
        self._finish(req)

    def _restore_row_paths(self, rows: list) -> None:
        try:
            self._step(Step.ROLLBACK)
        except Exception:
            log.warning("Step callback failed for ROLLBACK; continuing with restore", exc_info=True)
        for row in rows:
            try:
                if isinstance(row, ProgramRow):
                    self.adapter.set_program_row(row.index, row.path, None)
                else:
                    self.adapter.set_symbol_row(row.app_index, row.file_index, row.path, None)
            except Exception as exc:
                self._rollback_failed = True
                log.error("Rollback failed for %s; it may still point to the new file: %s", row.name, exc)
                self.ctx.add_error(exc)

    def _read_current(self, label: str) -> dict[str, dict[str, str]]:
        programs = self.adapter.read_programs()
        applications = self.adapter.read_applications()
        self.ctx.snapshot(label, programs, applications)
        return {
            "program": {e.name: e.path for e in programs},
            "application": {e.name: e.path for e in applications},
        }

    def _check_targets(self, mapping: list[MappingRow], current: dict[str, dict[str, str]]) -> None:
        missing = [f"{row.kind} '{row.target}'" for row in mapping if row.target not in current[row.kind]]
        if missing:
            raise MappingError(
                "Entries not found in the winIDEA workspace: " + ", ".join(missing),
                hint=(
                    f"Workspace programs: {sorted(current['program'])}; "
                    f"applications: {sorted(current['application'])}. Update the profile to use these names."
                ),
            )

    def _set_path(self, kind: str, target: str, path: str) -> None:
        log.info("Set %s '%s' -> %s", kind, target, path)
        if kind == "program":
            self.adapter.set_program_path(target, path)
        else:
            self.adapter.set_symbol_path(target, path)

    def _rollback(self, written: list[tuple[str, str, str]]) -> None:
        try:
            self._step(Step.ROLLBACK)
        except Exception:
            log.warning("Step callback failed for ROLLBACK; continuing with restore", exc_info=True)
        restored_all = True
        for kind, target, old in written:
            try:
                self._set_path(kind, target, old)
            except Exception as exc:
                restored_all = False
                self._rollback_failed = True
                log.error("Rollback failed for %s '%s'; it may still point to the new file: %s", kind, target, exc)
                self.ctx.add_error(exc)
        if not restored_all:
            return
        try:
            self._read_current("after_rollback")
        except Exception as exc:
            log.error("Snapshot after rollback failed: %s", exc)
            self.ctx.add_error(exc)

    def _mark_failure(self, exc: WFlashError) -> None:
        if self._written and not exc.hint.startswith(KEPT_HINT):
            exc.hint = KEPT_HINT + exc.hint
        self._mark_rollback_failed(exc)

    def _mark_rollback_failed(self, exc: WFlashError) -> None:
        if self._rollback_failed:
            exc.rollback_failed = True
            if not exc.hint.startswith(ROLLBACK_FAILED_HINT):
                exc.hint = ROLLBACK_FAILED_HINT + exc.hint

    def _disconnect(self) -> None:
        try:
            self.adapter.disconnect()
        except Exception:
            log.warning("Disconnect from winIDEA failed", exc_info=True)

    def _step(self, step: Step) -> None:
        log.info("== %s ==", step.value)
        self._on_step(step)


def restore_file_list(
    adapter: WinIDEAAdapter,
    instance_id: str,
    workspace: str,
    snap: dict,
    on_step: Callable[[Step], None] | None = None,
) -> None:
    """Write a backup's lists back into winIDEA (Tools > Restore winIDEA files…); never programs.

    Refuses before writing anything when winIDEA has another workspace open than the backup's.
    """
    step = on_step or (lambda s: None)
    writing = False
    log.info("== %s ==", Step.CONNECT.value)
    step(Step.CONNECT)
    try:
        adapter.connect(instance_id)
        try:
            actual = adapter.get_info().get("workspace", "")
            if not workspace.strip():
                log.error("The backup names no workspace")
                raise WinIDEAError("This backup names no workspace.", hint="Choose another backup.")
            if not actual.strip():
                log.error("Backup of %s, winIDEA reports no open workspace", workspace)
                raise WinIDEAError("winIDEA reports no workspace open.",
                                   hint=f"Open {PureWindowsPath(workspace).name} in winIDEA, then try again.")
            if not _same_workspace(actual, workspace):
                log.error("Backup of %s, winIDEA has %s open", workspace, actual)
                raise WinIDEAError(
                    f"This backup belongs to {PureWindowsPath(workspace).name}.",
                    hint="Open that workspace in winIDEA, or choose another backup.",
                )
            log.info("== %s ==", Step.WRITE.value)
            step(Step.WRITE)
            writing = True  # from here on winIDEA may hold part of the backup
            restore_snapshot(adapter, snap)
        finally:
            try:
                adapter.disconnect()
            except Exception:
                log.warning("Disconnect from winIDEA failed", exc_info=True)
    except WFlashError as exc:
        if writing and not exc.hint.startswith(MIXED_HINT):
            exc.hint = MIXED_HINT + exc.hint
        raise
    except Exception as exc:
        log.exception("Restore of the winIDEA file lists failed")
        raise FlashError(f"{type(exc).__name__}: {exc}", hint=MIXED_HINT if writing else "") from exc
    step(Step.DONE)
