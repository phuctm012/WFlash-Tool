"""Flash mixin: winIDEA instance list, Flash / Load to winIDEA, Cancel, step, progress, ETA/speed.

Flash and Load to winIDEA both run `FlashWorkflow` (core) in one worker named "flash", so every
lock that waits for a flash (Tools, the bench, closing the window) waits for a Load too. The
workflow backs up winIDEA's lists, writes the table's list and reads it back; Flash then
programs, Load stops there. Nothing is rolled back (user decision 2026-12-21): a failure leaves
winIDEA with what WFlash wrote, and the error's hint (KEPT_HINT) says how to recover.

One button does both jobs: "Flash" when idle, a red "Cancel" (dynamic property
state="flashing", styled by the theme) while the worker runs, for a Flash and a Load alike.

Host contract: `self.ui`, `self.adapter`, `self.profile`, `self.settings`, `self.ctx`,
`self._workers`, `self._closing`, `self.show_error()`, `self.statusBar()`; from PartRowsMixin
`self.parts`, `self.file_list()`, `self.rows_block_reason()`, `self.program_rows()`,
`self.symbol_rows()`, `self.winidea_note()`, `self.rebuild_part_rows()`,
`self.part_rows_instance_changed()`; from MainWindow `self.source_busy()`,
`self.sync_parts_flashing()`.
"""
from __future__ import annotations

import time
from pathlib import Path

from wflash.core.backups import BackupStore
from wflash.core.bench_switch import BenchSwitch, ecu_label
from wflash.core.errors import BenchSwitchError, CancelledError, WFlashError, WinIDEAError
from wflash.core.file_list import FileList
from wflash.core.flash_history import append_flash
from wflash.core.flash_workflow import FlashRequest, FlashWorkflow, Step
from wflash.core.logging_setup import get_logger
from wflash.core.progress import CALCULATING_TEXT, IDLE_TEXT, ProgressEstimator
from wflash.core.winidea_adapter import InstanceInfo, WinIDEAAdapter
from wflash.gui.style import repolish
from wflash.gui.workers import WorkerContext

log = get_logger("ui.flash")

STEP_PREFIX = "Step: "
LOADED_TEXT = "Loaded into winIDEA"
# History columns of each part (columns unchanged since the GitLab tab: "app" holds FFI).
HISTORY_COLUMN = {"ffi": "app", "bm": "bm", "fbl": "fbl", "cal": "cal"}


def safe_list_instances(adapter: WinIDEAAdapter) -> list[InstanceInfo]:
    """No winIDEA, no running instance and no probe are normal states, never exceptions."""
    try:
        return list(adapter.list_instances())
    except Exception as exc:
        log.warning("Listing winIDEA instances failed: %s", exc, exc_info=True)
        return []


def instance_data(info: InstanceInfo) -> dict:
    """What the instance combo stores; read back with currentData(), never from the text."""
    return {"instance_id": info.instance_id, "workspace": info.workspace, "tcp_port": info.tcp_port}


def program_bytes(files: FileList) -> int:
    """Size of the enabled download rows: the (estimated) amount the download moves."""
    total = 0
    for row in files.downloads:
        if row.enabled:
            try:
                total += Path(row.path).stat().st_size
            except OSError:
                pass  # the read-back or the download reports it
    return total


class FlashMixin:
    def _init_flash(self) -> None:
        self._flash_key: str | None = None
        self._flash_cancel_requested = False
        self._flash_locked = False
        self._flash_error_during_close: BaseException | None = None
        self._instances_key: str | None = None
        self._estimator: ProgressEstimator | None = None
        self._flash_total_bytes = 0
        self._flash_button_state = ""
        self._flash_program = True  # what the running worker does: Flash (True) or Load to winIDEA
        self._step_text = ""
        self._flash_record: dict | None = None
        self.ui.progressBar_flash.setRange(0, 100)
        self.ui.progressBar_flash.setValue(0)
        self._set_step("Idle")
        self.ui.label_flashStats.setText(IDLE_TEXT)
        self._set_bar_state("")
        self._set_flash_button(flashing=False)
        self.ui.pushButton_flash.clicked.connect(self._on_flash_button_clicked)
        self.ui.pushButton_loadWinidea.clicked.connect(self.load_to_winidea)
        self.ui.pushButton_refreshInstances.clicked.connect(self.refresh_instances)
        self.ui.comboBox_instance.currentIndexChanged.connect(self._update_flash_controls)
        self.ui.checkBox_reset.toggled.connect(self._update_flash_controls)

    # -- state ------------------------------------------------------------------------
    def flash_active(self) -> bool:
        return self._workers.is_running(self._flash_key)

    def _flash_power_cycle(self):
        """Switch Debugger on: the power cycle the adapter uses instead of a reset (B1, 2026-11-12)."""
        if not self.settings.bench_enabled:
            return None
        try:
            switch = BenchSwitch(self.settings.bench_config())
        except BenchSwitchError as exc:
            log.warning("Switch Debugger settings are not valid, flashing without it: %s", exc)
            return None
        log.info("Switch Debugger on: WFlash power-cycles %s, %s before programming unless it was just powered on",
                 self.settings.bench_name, ecu_label(self.settings.bench_ecu, self.settings.bench_name))
        return switch.power_cycle

    def flash_locked(self) -> bool:
        """Programming has started and cannot be stopped safely; Cancel stays disabled."""
        return self._flash_locked

    def selected_instance(self) -> dict | None:
        data = self.ui.comboBox_instance.currentData()
        return data if isinstance(data, dict) else None

    def current_step(self) -> str:
        """The step itself, without the " · not loaded into winIDEA yet" note."""
        return self._step_text

    def _set_step(self, text: str) -> None:
        self._step_text = text
        self._show_step()

    def _show_step(self) -> None:
        """While nothing runs, the Step line says when the table is not what winIDEA holds (spec 3.1)."""
        note = ""
        if not self.flash_active() and not self._closing and getattr(self, "_side_saved", None) is None:
            note = self.winidea_note()
        self.ui.label_step.setText(STEP_PREFIX + self._step_text + note)

    def _set_bar_state(self, state: str) -> None:
        bar = self.ui.progressBar_flash
        if bar.property("state") != state:
            bar.setProperty("state", state)
            repolish(bar)

    def _set_flash_button(self, flashing: bool) -> None:
        state = "flashing" if flashing else "idle"
        if state == self._flash_button_state:
            return
        self._flash_button_state = state
        button = self.ui.pushButton_flash
        button.setText("Cancel" if flashing else "Flash")
        button.setProperty("state", state)
        repolish(button)

    def _can_write(self) -> bool:
        """Flash and Load to winIDEA may start: nothing else talks to winIDEA, GitLab or git."""
        return (
            not self.flash_active()
            and not self._closing
            and not self._workers.is_running(self._instances_key)  # the real adapter may not be thread-safe
            and self.profile is not None
            and self.selected_instance() is not None
            and not self.source_busy()
            and not self._workers.has_running("tools-")  # Check winIDEA cores, Restore… use the adapter
            and not self.rows_block_reason()
        )

    def _update_flash_controls(self, *_args) -> None:
        """Enable what may run now. Never redraws the tables (rebuild_part_rows calls this)."""
        flashing = self.flash_active()
        can_write = self._can_write()
        self._set_flash_button(flashing)
        # While working the Flash button cancels, for a Load too; after one cancel it waits.
        self.ui.pushButton_flash.setEnabled(
            can_write or (flashing and not self._flash_cancel_requested and not self._flash_locked)
        )
        self.ui.pushButton_loadWinidea.setEnabled(can_write)
        for widget in (
            self.ui.groupBox_profile,
            self.ui.groupBox_gitlab,
            self.ui.tableWidget_programFiles,
            self.ui.tableWidget_symbolFiles,
            self.ui.comboBox_instance,
            self.ui.checkBox_reset,
            self.ui.checkBox_verifyFlash,
            self.ui.pushButton_exportBundle,
            self.ui.action_exportBundle,
            self.ui.action_testGitlab,
            self.ui.action_checkCores,
            self.ui.action_restoreFiles,
        ):
            widget.setEnabled(not flashing)
        # A refresh replaces the adapter's instances: never while Restore, Check cores or the ticks use it.
        for widget in (self.ui.pushButton_refreshInstances, self.ui.action_refreshInstances):
            widget.setEnabled(not flashing and not self.tools_busy())
        self.sync_parts_flashing()
        self.ui.checkBox_run.setEnabled(not flashing and self.ui.checkBox_reset.isChecked())
        # Switch Debugger: never while a flash runs (power off during programming empties the flash).
        bench_on = self.ui.checkBox_benchEnabled.isChecked()
        self.ui.groupBox_bench.setEnabled(not flashing)
        for widget in (self.ui.comboBox_benchName, self.ui.comboBox_benchEcu):
            widget.setEnabled(bench_on)
        for action in (self.ui.action_powerCycle, self.ui.action_jtagConnect, self.ui.action_jtagDisconnect):
            action.setEnabled(bench_on and not flashing)
        for button in (self.ui.pushButton_benchPower, self.ui.pushButton_benchJtag):
            button.setEnabled(bench_on and not flashing and not self.tools_busy())
        self._show_step()
        if self._closing:
            self.lock_menus()  # a worker finishing during the close wait must not re-enable them

    # -- downloads and checkouts on the Flash bar (spec 4.4) ------------------------------
    def show_side_progress(self, percent, text: str) -> None:
        """Only while no flash runs: the bar and the Step line belong to the flash then.

        What the bar showed before (a flash's Done or Failed) comes back afterwards.
        """
        if self.flash_active():
            return
        bar = self.ui.progressBar_flash
        if getattr(self, "_side_saved", None) is None:
            self._side_saved = (self.current_step(), bar.minimum(), bar.maximum(), bar.value(), bar.property("state") or "")
        self._set_bar_state("")
        if percent is None:
            bar.setRange(0, 0)
        else:
            bar.setRange(0, 100)
            bar.setValue(percent)
        self._set_step(text)

    def clear_side_progress(self) -> None:
        saved, self._side_saved = getattr(self, "_side_saved", None), None
        if self.flash_active():
            return
        step, low, high, value, state = saved or ("Idle", 0, 100, 0, "")
        bar = self.ui.progressBar_flash
        bar.setRange(low, high if high > low else 100)
        bar.setValue(value)
        self._set_bar_state(state)
        self._set_step(step)  # after _side_saved went: the note comes back

    # -- instances --------------------------------------------------------------------
    def refresh_instances(self, *_args) -> None:
        if (self._workers.is_running(self._instances_key) or self.flash_active() or self._closing
                or self.tools_busy()):  # Restore, Check cores and the ticks use the adapter
            return
        adapter = self.adapter

        def job(ctx: WorkerContext) -> list[InstanceInfo]:
            return safe_list_instances(adapter)

        self._instances_key = self._workers.start(
            "winidea-instances",
            job,
            on_succeeded=self._on_instances_loaded,
            on_failed=self._on_instances_failed,
            on_finished=self._on_instances_finished,
        )
        self._update_flash_controls()

    def _on_instances_loaded(self, _key: str, instances: list[InstanceInfo]) -> None:
        if self._closing:
            return
        combo = self.ui.comboBox_instance
        previous = self.selected_instance()
        combo.blockSignals(True)
        combo.clear()
        for info in instances:
            combo.addItem(info.label(), instance_data(info))
        if previous is not None:
            for index in range(combo.count()):
                if combo.itemData(index)["instance_id"] == previous["instance_id"]:
                    combo.setCurrentIndex(index)
        combo.blockSignals(False)
        if instances:
            log.info("Found %d winIDEA instance(s)", len(instances))
        else:
            log.warning("No running winIDEA instance found. Open winIDEA with the SAF85xx workspace and click Refresh.")
        # The combo was filled with its signals blocked: the rows learn of the instance here.
        self.part_rows_instance_changed()
        self._update_flash_controls()

    def _on_instances_finished(self, _key: str) -> None:
        if not self._closing:
            self._update_flash_controls()  # the worker only stops counting as running now

    def _on_instances_failed(self, _key: str, exc: BaseException) -> None:
        # safe_list_instances never raises; this only catches a bug in the job itself.
        if self._closing:
            return
        log.error("Instance refresh failed: %s", exc)

    # -- flash ------------------------------------------------------------------------
    def _on_flash_button_clicked(self, *_args) -> None:
        if self.flash_active():
            self.cancel_flash()
        else:
            self.start_flash()

    def start_flash(self, *_args) -> None:
        self._start_write(True)

    def load_to_winidea(self, *_args) -> None:
        """Write the table's list into winIDEA and stop: nothing is programmed (spec 4.2)."""
        self._start_write(False)

    def _start_write(self, program: bool) -> None:
        """Flash (program=True) or Load to winIDEA, both under the worker key "flash"."""
        if not self._can_write():
            return
        instance = self.selected_instance()
        if instance is None:
            self.show_error(WinIDEAError("No winIDEA instance selected"))
            return
        try:
            files = self.file_list()
        except WFlashError as exc:  # rows_block_reason() said yes, the files said no: show why
            log.error("%s", exc)
            self.show_error(exc)
            return
        request = FlashRequest(
            instance_id=instance["instance_id"],
            files=files,
            symbol_app=self.profile.symbol_app,
            program=program,
            backups=BackupStore(self.settings.resolved_cache_dir() / "winidea_backups"),
            reset=program and self.ui.checkBox_reset.isChecked(),
            run=program and self.ui.checkBox_reset.isChecked() and self.ui.checkBox_run.isChecked(),
            timeout_s=self.profile.timeouts.download_s,
            verify=program and self.ui.checkBox_verifyFlash.isChecked(),
            power_cycle=self._flash_power_cycle() if program else None,
        )
        adapter, debug_ctx = self.adapter, self.ctx
        debug_ctx.source = self._bundle_sources()  # GUI thread, before the worker starts

        def job(wctx: WorkerContext) -> None:
            def on_step(step: Step) -> None:
                wctx.step(step.value)

            FlashWorkflow(adapter, debug_ctx, on_step=on_step, on_progress=wctx.progress).run(request, wctx.cancel)

        self._flash_program = program
        self._flash_cancel_requested = False
        self._flash_locked = False
        self._side_saved = None  # the flash owns the bar now
        self._flash_record = self._history_row(request, instance) if program else None
        self._flash_total_bytes = program_bytes(files)
        self._estimator = ProgressEstimator(time.monotonic())
        self._set_step("Starting")
        self.ui.label_flashStats.setText(CALCULATING_TEXT if program else IDLE_TEXT)
        self.ui.progressBar_flash.setRange(0, 100)
        self.ui.progressBar_flash.setValue(0)
        self._set_bar_state("")
        log.info("%s requested on %s (%d download row(s), %d symbol file(s))",
                 "Flash" if program else "Load to winIDEA", instance["instance_id"],
                 len(files.downloads), len(files.symbols))
        self._flash_key = self._workers.start(
            "flash",
            job,
            on_succeeded=self._on_flash_succeeded,
            on_failed=self._on_flash_failed,
            on_finished=self._on_flash_finished,
            on_progress=self._on_flash_progress,
            on_step=self._on_flash_step,
        )
        self.rebuild_part_rows()  # locks the rows; also updates the buttons

    def _bundle_sources(self) -> dict:
        """What the debug bundle's source.json shows: every part's loaded artifacts and every row's file."""
        sources: dict = {}
        for role, part in self.parts.items():
            for kind, (folder, source) in part.loaded.items():
                sources[f"{role}:{kind}"] = {**source.to_dict(), "folder": str(folder)}
        sources["rows"] = [
            {"key": row.key, "label": row.label, "path": str(row.path), "ticked": row.ticked,
             **({"offset": f"0x{row.offset:X}"} if row.offset is not None else {})}
            for row in [*self.program_rows(), *self.symbol_rows()] if row.path is not None
        ]
        return sources

    def cancel_flash(self, *_args) -> None:
        if not self.flash_active() or self._flash_cancel_requested or self._flash_locked:
            return
        # Guard first (threading rule 4), then the token the workflow checks inside download().
        self._flash_cancel_requested = True
        log.warning("Cancel requested; winIDEA keeps the file list WFlash wrote so far")
        self._set_step("Cancelling")
        self._workers.cancel(self._flash_key)
        self._update_flash_controls()

    def _on_flash_step(self, text: str) -> None:
        if self._closing:
            return
        if text == Step.DOWNLOAD.value and self._flash_locked:
            # A retry was decided after a quick failure: nothing is programming, Cancel works again.
            self._flash_locked = False
            log.info("Programming will be tried again; Cancel works until it starts")
            self._update_flash_controls()
        if text == Step.PROGRAM.value:
            if self._estimator is not None:
                self._estimator.start(self._flash_total_bytes, time.monotonic())
                self.ui.label_flashStats.setText(self._estimator.running_text())
            if not self.adapter.download_cancellable:
                self._flash_locked = True
                log.info("Programming started; Cancel is locked until it finishes")
                self._update_flash_controls()
        if self._flash_cancel_requested:
            return  # keep "Cancelling" visible until the worker ends
        self._set_step(text)

    def _on_flash_progress(self, percent, message: str) -> None:
        if self._closing:
            return
        bar = self.ui.progressBar_flash
        bar.setToolTip(message)
        if percent is None:
            bar.setRange(0, 0)  # busy: winIDEA does not say how far it is
        else:
            bar.setRange(0, 100)
            bar.setValue(percent)
        if self._estimator is not None and self._estimator.transferring:
            self._estimator.update(percent, time.monotonic())
            self.ui.label_flashStats.setText(self._estimator.running_text())

    def _on_flash_succeeded(self, _key: str, _result) -> None:
        if self._closing:
            return
        if self._flash_cancel_requested:
            log.warning("The work completed before the cancel took effect")
        self.ui.progressBar_flash.setRange(0, 100)
        self.ui.progressBar_flash.setValue(100)
        self._set_bar_state("done")
        if not self._flash_program:
            # Ruling R8: a Load does not flash, so no history row and no "flash done" notification.
            log.info("%s: nothing was programmed", LOADED_TEXT)
            self._set_step(LOADED_TEXT)
            self.statusBar().showMessage(LOADED_TEXT, 10000)
            return
        self._set_step(Step.DONE.value)
        if self._estimator is not None:
            self.ui.label_flashStats.setText(self._estimator.done_text(time.monotonic()))
        log.info("Flash completed successfully")
        self.statusBar().showMessage("Flash completed", 10000)
        self._finish_history("Done", "")
        self._notify(f"Flash done — {self.profile.name if self.profile else ''}".rstrip(" —"))

    def _on_flash_failed(self, _key: str, exc: BaseException) -> None:
        if self._closing:
            # No dialogs while closing; closeEvent records it after the wait.
            self._flash_error_during_close = exc
            return
        self.ctx.add_error(exc)  # the workflow has returned; nothing else writes ctx now
        self.ui.progressBar_flash.setRange(0, 100)
        now = time.monotonic()
        cancelled = isinstance(exc, CancelledError)
        self._set_bar_state("cancelled" if cancelled else "failed")
        if self._estimator is not None and self._flash_program:
            text = self._estimator.cancelled_text(now) if cancelled else self._estimator.failed_text(now)
            self.ui.label_flashStats.setText(text)
        what = "Flash" if self._flash_program else "Load to winIDEA"
        if self._flash_program:
            self._finish_history("Cancelled" if cancelled else "Failed", "" if cancelled else str(exc))
            self._notify("Flash cancelled" if cancelled else f"Flash failed: {exc}")
        if cancelled:
            log.warning("%s cancelled; winIDEA keeps the file list WFlash wrote so far", what)
            self._set_step("Cancelled")
            return
        self._set_step("Failed")
        self.show_error(exc)  # message + hint; the hint says what winIDEA now holds (KEPT_HINT)

    def _on_flash_finished(self, key: str) -> None:
        if key == self._flash_key:
            self._flash_key = None
        self._flash_locked = False
        if self._closing:
            return
        stats = getattr(self.adapter, "program_stats", {}) or {}
        if self._flash_program and stats.get("power_cycles") and hasattr(self, "bench_note_power"):
            self.bench_note_power("on")  # the flash power-cycled the ECU; a power cycle ends with power on
        self.rebuild_part_rows()  # unlocks the rows, redraws the note; also updates the buttons

    # -- flash history (spec 4.10) ------------------------------------------------------
    def _history_row(self, request, instance: dict) -> dict:
        """What is known when Flash is pressed; the result is added when it ends.

        Each ticked part: "<label>: <source> <commit8 or file name>" in its column; local rows
        and HPS have no column.
        """
        from datetime import datetime

        row = {
            "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "profile": self.profile.name if self.profile else "",
            "winidea": self.ui.comboBox_instance.currentText() or instance.get("instance_id", ""),
            "verify": "on" if request.verify else "off",
        }
        for part_row in self.program_rows():
            column = HISTORY_COLUMN.get(part_row.key)
            if column is None or not part_row.ticked:
                continue
            source = self._source_text(part_row)
            what = part_row.commit[:8] or (part_row.path.name if part_row.path is not None else "")
            row[column] = f"{part_row.label}: {source} {what}".strip()
            if column != "cal":
                row[f"{column}_mode"] = source
        return row

    def _notify(self, text: str) -> None:
        notify = getattr(self, "notify", None)  # MenuActionsMixin; absent in single-mixin test hosts
        if notify is not None:
            notify(text)

    def _finish_history(self, result: str, error: str) -> None:
        row = getattr(self, "_flash_record", None)
        if row is None:
            return
        self._flash_record = None
        stats = getattr(self.adapter, "program_stats", {}) or {}
        row.update({"resets": stats.get("resets", ""), "tries": stats.get("tries", ""),
                    "program_s": stats.get("program_s", ""), "result": result, "error": error})
        append_flash(row)
