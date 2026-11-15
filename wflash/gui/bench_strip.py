"""Mixin: the bench strip on the Flash tab (mockup artboard 16, user, 2026-11-15).

Shown only while bench control is on in Setting. It names the bench and ECU, shows the power and
JTAG state, and holds Power-cycle ECU and the JTAG menu (the same actions as Tools).

What the dots can know:
- Switch Debugger (benches 2, 3, 5) never reports its state, so a dot is the last command WFlash
  sent, with its time and "not read back". Grey until WFlash has sent one since it started.
- The USB relay board (benches 1, 4) is read back: after every switch, and when the strip is shown
  or the bench changes (a short "tools-" worker), so its power dot says "read".

Host contract: `self.ui`, `self.settings`, `self._workers`, `self._closing`, `self.flash_active()`,
`self.tools_busy()`, `self.power_cycle_ecu`, `TOOLS_PREFIX` users in menu_actions.
"""
from __future__ import annotations

import time
from functools import partial

from PySide6.QtWidgets import QMenu

from wflash.core.bench_switch import USB_RELAY, BenchConfig, power_of
from wflash.core.logging_setup import get_logger
from wflash.gui.style import repolish
from wflash.gui.workers import WorkerContext

log = get_logger("ui.bench")

READ_KEY = "tools-bench-read"
UNKNOWN, ON, OFF, BUSY = "unknown", "on", "off", "busy"


class BenchStripMixin:
    def _init_bench_strip(self) -> None:
        ui = self.ui
        # (state, text after "Power"/"JTAG", "HH:MM", read back from the hardware)
        self._bench_power = (UNKNOWN, "", "", False)
        self._bench_jtag = (UNKNOWN, "", "", False)
        menu = QMenu(ui.toolButton_benchJtag)  # built on the GUI thread; Designer cannot attach a menu
        menu.addAction(ui.action_jtagConnect)
        menu.addAction(ui.action_jtagDisconnect)
        ui.toolButton_benchJtag.setMenu(menu)
        ui.pushButton_benchPowerCycle.clicked.connect(self.power_cycle_ecu)
        self.refresh_bench_strip()

    # -- state ---------------------------------------------------------------------
    def bench_forget(self) -> None:
        """Bench or ECU changed: what was sent to the old one says nothing about the new one."""
        self._bench_power = (UNKNOWN, "", "", False)
        self._bench_jtag = (UNKNOWN, "", "", False)
        self.refresh_bench_strip()

    def bench_note_power(self, state: str, read_back: bool | None = None) -> None:
        if read_back is None:
            read_back = power_of(self.settings.bench_name) == USB_RELAY
        self._bench_power = (state, "", time.strftime("%H:%M"), read_back)
        self.refresh_bench_strip()

    def bench_note_jtag(self, state: str) -> None:
        port = self.settings.bench_config().jtag_port if state == ON else ""
        self._bench_jtag = (state, port, time.strftime("%H:%M"), False)
        self.refresh_bench_strip()

    # -- view ----------------------------------------------------------------------
    def refresh_bench_strip(self) -> None:
        ui = self.ui
        s = self.settings
        ui.frame_bench.setVisible(s.bench_enabled)
        if not s.bench_enabled:
            return
        ui.label_benchStripName.setText(f"{s.bench_name} · ECU {s.bench_ecu}")
        state, _extra, when, read_back = self._bench_power
        ui.label_benchPower.setText(_power_text(state, when, read_back))
        _dot(ui.label_benchPowerDot, state)
        state, port, when, _read = self._bench_jtag
        ui.label_benchJtag.setText(_jtag_text(state, port, when))
        _dot(ui.label_benchJtagDot, state)

    # -- USB relay read-back (benches 1 and 4) ---------------------------------------
    def read_bench_power(self, *_args) -> None:
        """Read the power relay of a USB relay bench, off the GUI thread; nothing on other benches."""
        s = self.settings
        if (not s.bench_enabled or power_of(s.bench_name) != USB_RELAY or self._closing
                or self.flash_active() or self.tools_busy()):
            return
        try:
            config = s.bench_config()
        except Exception as exc:  # noqa: BLE001 - a wrong setting is shown elsewhere
            log.debug("No bench read: %s", exc)
            return
        self._workers.start(READ_KEY, partial(_read_power, config), on_succeeded=self._on_bench_power_read,
                            on_failed=self._on_bench_power_read_failed, on_finished=self._on_tool_finished)

    def _on_bench_power_read(self, _key: str, powered: bool) -> None:
        if not self._closing:
            self.bench_note_power(ON if powered else OFF, read_back=True)

    def _on_bench_power_read_failed(self, _key: str, exc: BaseException) -> None:
        if self._closing:
            return
        hint = getattr(exc, "hint", "")
        log.warning("Could not read the USB relay: %s%s", exc, f" (hint: {hint})" if hint else "")
        self._bench_power = (UNKNOWN, "", "", False)
        self.refresh_bench_strip()


def _read_power(config: BenchConfig, _ctx: WorkerContext) -> bool:
    from wflash.core.usb_relay import UsbRelayBoard

    mask = UsbRelayBoard().status()
    return bool(mask & (1 << (config.power_relay - 1)))  # relay on = power on (benches 1 and 4)


def _power_text(state: str, when: str, read_back: bool) -> str:
    if state == BUSY:
        return "Power-cycling…"
    if state == UNKNOWN:
        return "Power unknown"
    return f"Power {state} ({'read' if read_back else 'sent'} {when}{'' if read_back else ', not read back'})"


def _jtag_text(state: str, port: str, when: str) -> str:
    if state == BUSY:
        return "JTAG switching…"
    if state == UNKNOWN:
        return "JTAG unknown"
    what = f"CH-{port} connected" if state == ON else "disconnected"
    return f"JTAG {what} (sent {when})"


def _dot(label, state: str) -> None:
    label.setProperty("state", state)
    repolish(label)
