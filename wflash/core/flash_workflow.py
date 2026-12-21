"""Flash sequence.

connect → back up winIDEA's lists → write the file list → read it back → download → reset. Nothing is
rolled back (user decision 2026-12-21): winIDEA keeps what WFlash wrote and the error says how to recover.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from pathlib import PureWindowsPath
from typing import Callable

from wflash.core.backups import BackupStore
from wflash.core.cancel import CancelToken
from wflash.core.debug_bundle import DebugContext
from wflash.core.errors import FlashError, WFlashError, WinIDEAError
from wflash.core.file_list import FileList
from wflash.core.logging_setup import get_logger
from wflash.core.winidea_adapter import ProgressCallback, WinIDEAAdapter, _same_workspace
from wflash.core.winidea_files import check_written, restore_snapshot, snapshot, symbol_template, write_file_list

log = get_logger("flash")

KEPT_HINT = (
    "winIDEA keeps the file list WFlash wrote. Fix the cause and press Flash again, flash by hand with "
    "Debug > Download, or use Tools > Restore winIDEA files…. "
)

# An error no layer classified (a bug, or a binding exception that escaped the adapter): the
# binding text goes to the log and to __cause__, never into the message the popup shows.
UNEXPECTED_MESSAGE = "The flash stopped on an unexpected error."
UNEXPECTED_HINT = "The detail is in the log. Export a debug bundle (File > Export debug bundle…) and send it with the report."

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
    DOWNLOAD = "Downloading to external flash"
    PROGRAM = "Programming external flash"  # begin_program runs: it cannot be stopped
    VERIFY = "Verifying flash samples"
    RESET = "Resetting target"
    DONE = "Done"


@dataclass
class FlashRequest:
    instance_id: str
    files: FileList
    reset: bool = True
    run: bool = False
    timeout_s: int = 600
    verify: bool = False
    # Switch Debugger on: turns the ECU off and on, used by the adapter instead of a reset (B1, 2026-11-12).
    power_cycle: Callable[[], None] | None = None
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
        self._written = False

    def run(self, req: FlashRequest, cancel: CancelToken) -> None:
        self._written = False
        try:
            self._step(Step.CONNECT)
            self.adapter.connect(req.instance_id)
            try:
                self.ctx.adapter_info = dict(self.adapter.get_info())
                log.info("winIDEA: %s", self.ctx.adapter_info)
                self._run_file_list(req, cancel)
            finally:
                self._disconnect()
        except WFlashError as exc:
            self._mark_failure(exc)
            raise
        except Exception as exc:
            log.exception("The flash workflow stopped on an unexpected error")
            self.ctx.add_error(exc)
            wrapped = FlashError(UNEXPECTED_MESSAGE, hint=UNEXPECTED_HINT)
            self._mark_failure(wrapped)
            raise wrapped from exc
        self._step(Step.DONE)

    def _run_file_list(self, req: FlashRequest, cancel: CancelToken) -> None:
        """Back up, write, read back; then program unless it is a Load. No rollback on this path."""
        files, app = req.files, req.symbol_app
        self.ctx.rows = [
            *({"kind": "program", "path": r.path, "enabled": r.enabled, "offset": r.offset} for r in files.downloads),
            *({"kind": "symbol", "path": r.path, "load": r.load} for r in files.symbols),
        ]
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

    def _download(self, req: FlashRequest, cancel: CancelToken) -> None:
        # power_cycle only when Switch Debugger is on: the call is then exactly what it was before B1.
        extra = {"power_cycle": req.power_cycle} if req.power_cycle is not None else {}

        def on_program(active: bool) -> None:
            # PROGRAM: Cancel locks (the real adapter); back to DOWNLOAD when a retry is decided.
            self._step(Step.PROGRAM if active else Step.DOWNLOAD)

        self.adapter.download(self._on_progress, cancel, req.timeout_s, on_program=on_program, **extra)

    def _finish(self, req: FlashRequest) -> None:
        if req.verify:
                # The flash has happened and nothing is rolled back: a failed check leaves what was written.
            self._step(Step.VERIFY)
            self.adapter.verify_flash(self._on_progress)
        if req.reset:
            self._step(Step.RESET)
            self.adapter.reset(run=req.run)

    def _mark_failure(self, exc: WFlashError) -> None:
        if self._written and not exc.hint.startswith(KEPT_HINT):
            exc.hint = KEPT_HINT + exc.hint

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
        raise FlashError("Restoring the winIDEA file lists failed.", hint=MIXED_HINT if writing else "") from exc
    step(Step.DONE)
