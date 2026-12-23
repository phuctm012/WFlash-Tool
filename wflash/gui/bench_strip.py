"""Mixin: the bench strip on the Flash tab (mockup artboards 22-23, user, 2026-12-23).

Shown only while bench control is on in Setting. It names the bench and ECU and holds two buttons,
Power and JTAG, that are the state as well: green on, red off, grey unknown. A press switches it;
unknown counts as off, so the first press turns it on (the safe way: power on, JTAG connected).
Power-cycle ECU stays in the Tools menu. Every switch is logged with its time in Information.

What the buttons can know:
- Switch Debugger (benches 2, 3, 5) never reports its state, so a button shows the last command
  WFlash sent. Grey until WFlash has sent one since it started or the bench or ECU changed.
- The USB relay board (benches 1, 4) is read back: after every switch, and when the strip is shown
  or the bench changes (a short "tools-" worker), so its Power button has its colour at once.

Host contract: `self.ui`, `self.settings`, `self._workers`, `self._closing`, `self.flash_active()`,
`self.tools_busy()`, and from menu_actions `switch_bench_power`, `connect_jtag`, `disconnect_jtag`.
"""
from __future__ import annotations

from functools import partial

from wflash.core.bench_switch import USB_RELAY, BenchConfig, power_of
from wflash.core.logging_setup import get_logger
from wflash.gui.style import repolish
from wflash.gui.workers import WorkerContext

log = get_logger("ui.bench")

READ_KEY = "tools-bench-read"
UNKNOWN, ON, OFF, BUSY = "unknown", "on", "off", "busy"


class BenchStripMixin:
    def _init_bench_strip(self) -> None:
        self._bench_power = UNKNOWN
        self._bench_jtag = UNKNOWN
        self.ui.pushButton_benchPower.clicked.connect(self.toggle_bench_power)
        self.ui.pushButton_benchJtag.clicked.connect(self.toggle_bench_jtag)
        self.refresh_bench_strip()

    # -- state ---------------------------------------------------------------------
    def bench_forget(self) -> None:
        """Bench or ECU changed: what was sent to the old one says nothing about the new one."""
        self._bench_power = UNKNOWN
        self._bench_jtag = UNKNOWN
        self.refresh_bench_strip()

    def bench_note_power(self, state: str) -> None:
        self._bench_power = state
        self.refresh_bench_strip()

    def bench_note_jtag(self, state: str) -> None:
        self._bench_jtag = state
        self.refresh_bench_strip()

    # -- the two buttons -------------------------------------------------------------
    def toggle_bench_power(self, *_args) -> None:
        """On -> off; off or unknown -> on."""
        if self._bench_power != BUSY:
            self.switch_bench_power(self._bench_power != ON)

    def toggle_bench_jtag(self, *_args) -> None:
        if self._bench_jtag == BUSY:
            return
        if self._bench_jtag == ON:
            self.disconnect_jtag()
        else:
            self.connect_jtag()

    # -- view ----------------------------------------------------------------------
    def refresh_bench_strip(self) -> None:
        ui = self.ui
        s = self.settings
        ui.frame_bench.setVisible(s.bench_enabled)
        if not s.bench_enabled:
            return
        ui.label_benchStripName.setText(f"{s.bench_name} · ECU {s.bench_ecu}")
        try:
            port = s.bench_config().jtag_port
        except Exception:  # noqa: BLE001 - a wrong setting is reported when a command is sent
            port = ""
        _show(ui.pushButton_benchPower, power_text(self._bench_power), self._bench_power)
        _show(ui.pushButton_benchJtag, jtag_text(self._bench_jtag, port), self._bench_jtag)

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
            self.bench_note_power(ON if powered else OFF)

    def _on_bench_power_read_failed(self, _key: str, exc: BaseException) -> None:
        if self._closing:
            return
        hint = getattr(exc, "hint", "")
        log.warning("Could not read the USB relay: %s%s", exc, f" (hint: {hint})" if hint else "")
        self.bench_note_power(UNKNOWN)


def _read_power(config: BenchConfig, _ctx: WorkerContext) -> bool:
    from wflash.core.usb_relay import UsbRelayBoard

    mask = UsbRelayBoard().status()
    return bool(mask & (1 << (config.power_relay - 1)))  # relay on = power on (benches 1 and 4)


def power_text(state: str) -> str:
    return {ON: "Power ON", OFF: "Power OFF", BUSY: "Power\u2026"}.get(state, "Power ?")


def jtag_text(state: str, port: str) -> str:
    if state == ON:
        return f"JTAG CH-{port}" if port else "JTAG ON"
    return {OFF: "JTAG OFF", BUSY: "JTAG\u2026"}.get(state, "JTAG ?")


def _show(button, text: str, state: str) -> None:
    """The colour comes from the stylesheet's [state] rules; busy shows grey until the switch is done."""
    button.setText(text)
    button.setProperty("state", state if state in (ON, OFF) else UNKNOWN)
    repolish(button)
