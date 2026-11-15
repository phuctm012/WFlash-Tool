"""Setting tab Switch Debugger group and the Tools menu power/JTAG actions."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication, QMessageBox

from tests.gui_stubs import GITLAB_URL, TOKEN, FakeGitLabSession, SessionClientFactory, patch_keyring, write_profiles
from wflash.core import bench_switch
from wflash.core.errors import BenchSwitchError
from wflash.core.fake_adapter import FakeWinIDEAAdapter
from wflash.core.settings import AppSettings
from wflash.gui import bench_strip
from wflash.gui.main_window import MainWindow
from wflash.gui.style import apply_theme

pytestmark = pytest.mark.gui


@pytest.fixture
def env(qtbot, tmp_path, monkeypatch):
    monkeypatch.setattr(QMessageBox, "critical", lambda *a: None)
    patch_keyring(monkeypatch, {GITLAB_URL: TOKEN})
    sent = []
    monkeypatch.setattr(bench_switch, "send_tcp", lambda host, port, line: sent.append((host, port, line)))
    monkeypatch.setattr(bench_switch.BenchSwitch, "_wait", lambda self, seconds, is_cancelled: None)
    reads = []  # USB relay read-back of benches 1 and 4: no board here, answer "powered"
    monkeypatch.setattr(bench_strip, "_read_power", lambda config, _ctx: reads.append(config.power_relay) or True)
    settings = AppSettings(gitlab_url=GITLAB_URL, profiles_dir=str(write_profiles(tmp_path / "profiles")),
                           cache_dir=str(tmp_path / "cache"))
    window = MainWindow(settings, FakeWinIDEAAdapter(download_seconds=0.2),
                        client_factory=SessionClientFactory(FakeGitLabSession()), settings_path=tmp_path / "settings.json")
    qtbot.addWidget(window)
    qtbot.waitUntil(lambda: window.ui.comboBox_instance.count() == 1, timeout=3000)
    yield SimpleNamespace(window=window, sent=sent, tmp=tmp_path, reads=reads)
    apply_theme(QApplication.instance(), False)
    QApplication.instance().setStyleSheet("")


def lines(env):
    return [line for _h, _p, line in env.sent]


def test_gui_bench_is_off_by_default(env):
    ui = env.window.ui
    assert not ui.checkBox_benchEnabled.isChecked()
    assert not ui.comboBox_benchEcu.isEnabled()
    for action in (ui.action_powerCycle, ui.action_jtagConnect, ui.action_jtagDisconnect):
        assert not action.isEnabled()
    assert ui.comboBox_benchEcu.currentIndex() == 1
    assert ui.comboBox_benchName.currentText() == "Bench 2"
    assert not ui.comboBox_benchName.isEnabled()
    assert ui.frame_bench.isHidden()  # the strip shows only when bench control is on


def test_gui_bench_combo_items_match_the_benches(env):
    # Mockup artboard 15: short names; the wiring is on its own line.
    combo = env.window.ui.comboBox_benchName
    assert [combo.itemText(i) for i in range(combo.count())] == list(bench_switch.BENCHES)
    ecus = env.window.ui.comboBox_benchEcu
    assert [ecus.itemText(i) for i in range(ecus.count())] == ["ECU 0", "ECU 1"]
    assert env.window.ui.label_benchWiring.text() == \
        "JTAG: Switch Debugger CH-D  ·  Power: Switch Debugger relay 2 (relay off = power on)"


def test_gui_wiring_follows_the_bench_and_ecu_and_saves(env):
    ui = env.window.ui
    ui.checkBox_benchEnabled.setChecked(True)
    ui.comboBox_benchName.setCurrentIndex(list(bench_switch.BENCHES).index("Bench 3"))
    assert ui.label_benchWiring.text() == "JTAG: Switch Debugger CH-B  ·  Power: Switch Debugger relay 2 (relay off = power on)"
    ui.comboBox_benchEcu.setCurrentIndex(0)
    assert ui.label_benchWiring.text() == "JTAG: Switch Debugger CH-A  ·  Power: Switch Debugger relay 1 (relay off = power on)"
    ui.comboBox_benchEcu.setCurrentIndex(1)
    saved = json.loads((env.tmp / "settings.json").read_text())
    assert saved["bench_name"] == "Bench 3"
    assert env.window.settings.bench_config().jtag_port == "B"


def test_gui_bench_settings_save_at_once(env):
    ui = env.window.ui
    ui.checkBox_benchEnabled.setChecked(True)
    ui.comboBox_benchEcu.setCurrentIndex(0)
    saved = json.loads((env.tmp / "settings.json").read_text())
    assert saved["bench_enabled"] is True and saved["bench_ecu"] == 0
    assert "bench_boot_s" not in saved and "bench_host" not in saved
    assert ui.action_powerCycle.isEnabled()


def test_gui_power_cycle_switches_only_the_chosen_ecu(env, qtbot):
    w = env.window
    w.ui.checkBox_benchEnabled.setChecked(True)
    w.ui.comboBox_benchEcu.setCurrentIndex(0)  # port C, relay 1
    w.ui.action_powerCycle.trigger()
    qtbot.waitUntil(lambda: not w.tools_busy(), timeout=3000)
    assert lines(env) == ["SwitchDebugger6Sensor4Relay;On;Relay;0\n", "SwitchDebugger6Sensor4Relay;Off;Relay;0\n"]
    assert env.sent[0][:2] == ("127.11.0.1", 1101)


def test_gui_jtag_connect_and_disconnect(env, qtbot):
    w = env.window
    w.ui.checkBox_benchEnabled.setChecked(True)
    w.ui.action_jtagConnect.trigger()
    qtbot.waitUntil(lambda: not w.tools_busy(), timeout=3000)
    w.ui.action_jtagDisconnect.trigger()
    qtbot.waitUntil(lambda: not w.tools_busy(), timeout=3000)
    assert lines(env) == ["SwitchDebugger6Sensor4Relay;On;Sensor;3\n", "SwitchDebugger6Sensor4Relay;Off_All;Sensor;_\n"]


def test_gui_bench_does_nothing_while_off(env):
    env.window.power_cycle_ecu()
    assert env.sent == []


def test_gui_bench_does_nothing_while_flashing(env, monkeypatch):
    w = env.window
    w.ui.checkBox_benchEnabled.setChecked(True)
    monkeypatch.setattr(w, "flash_active", lambda: True)
    w._update_flash_controls()
    assert not w.ui.action_powerCycle.isEnabled() and not w.ui.groupBox_bench.isEnabled()
    w.power_cycle_ecu()
    assert env.sent == []
    monkeypatch.setattr(w, "flash_active", lambda: False)  # else closing the window asks "Quit anyway?"


def test_gui_bench_failure_is_logged_with_its_hint(env, qtbot, monkeypatch, caplog):
    def refuse(host, port, line):
        raise BenchSwitchError("Switch Debugger refused the connection.", hint="Open Switch Debugger and press Start.")

    monkeypatch.setattr(bench_switch, "send_tcp", refuse)
    w = env.window
    w.ui.checkBox_benchEnabled.setChecked(True)
    w.ui.action_jtagConnect.trigger()
    qtbot.waitUntil(lambda: not w.tools_busy(), timeout=3000)
    assert "press Start" in caplog.text


def test_gui_flash_power_cycle_only_when_switch_debugger_is_on(env, qtbot):
    # B1 (2026-11-12): the flash request carries the power cycle of the chosen ECU only when it is on.
    w = env.window
    assert w._flash_power_cycle() is None
    w.ui.checkBox_benchEnabled.setChecked(True)
    w.ui.comboBox_benchEcu.setCurrentIndex(0)
    power_cycle = w._flash_power_cycle()
    assert power_cycle is not None
    power_cycle()
    assert lines(env) == ["SwitchDebugger6Sensor4Relay;On;Relay;0\n", "SwitchDebugger6Sensor4Relay;Off;Relay;0\n"]


def test_gui_usb_relay_bench_shows_its_wiring_and_reads_the_power(env, qtbot):
    ui = env.window.ui
    ui.checkBox_benchEnabled.setChecked(True)
    ui.comboBox_benchName.setCurrentIndex(list(bench_switch.BENCHES).index("Bench 4"))
    assert ui.label_benchWiring.text() == "JTAG: Switch Debugger CH-B  ·  Power: USB relay 2 (relay on = power on)"
    qtbot.waitUntil(lambda: ui.label_benchPower.text().startswith("Power on (read "), timeout=3000)
    assert env.reads == [2]
    assert ui.label_benchPowerDot.property("state") == "on"
    ui.comboBox_benchName.setCurrentIndex(list(bench_switch.BENCHES).index("Bench 2"))
    assert ui.label_benchPower.text() == "Power unknown"  # another bench: nothing known about it yet
    assert env.reads == [2]  # Switch Debugger cannot be read


# Bench strip on the Flash tab (mockup artboard 16, 2026-11-15).
def test_gui_strip_shows_when_bench_control_is_on(env):
    ui = env.window.ui
    ui.checkBox_benchEnabled.setChecked(True)
    assert not ui.frame_bench.isHidden()
    assert ui.label_benchStripName.text() == "Bench 2 · ECU 1"
    assert ui.label_benchPower.text() == "Power unknown" and ui.label_benchJtag.text() == "JTAG unknown"
    assert ui.pushButton_benchPowerCycle.isEnabled() and ui.toolButton_benchJtag.isEnabled()
    menu = ui.toolButton_benchJtag.menu()
    assert [a.text() for a in menu.actions()] == ["Connect JTAG", "Disconnect JTAG"]
    ui.checkBox_benchEnabled.setChecked(False)
    assert ui.frame_bench.isHidden()


def test_gui_strip_power_cycle_button_shows_the_sent_state(env, qtbot):
    ui = env.window.ui
    ui.checkBox_benchEnabled.setChecked(True)
    ui.pushButton_benchPowerCycle.click()
    qtbot.waitUntil(lambda: ui.label_benchPower.text().startswith("Power on (sent "), timeout=3000)
    assert ui.label_benchPower.text().endswith(", not read back)")
    assert lines(env) == ["SwitchDebugger6Sensor4Relay;On;Relay;1\n", "SwitchDebugger6Sensor4Relay;Off;Relay;1\n"]


def test_gui_strip_jtag_menu_shows_connected_and_disconnected(env, qtbot):
    w = env.window
    ui = w.ui
    ui.checkBox_benchEnabled.setChecked(True)
    ui.action_jtagConnect.trigger()
    qtbot.waitUntil(lambda: ui.label_benchJtag.text().startswith("JTAG CH-D connected (sent "), timeout=3000)
    assert ui.label_benchJtagDot.property("state") == "on"
    qtbot.waitUntil(lambda: not w.tools_busy(), timeout=3000)
    ui.action_jtagDisconnect.trigger()
    qtbot.waitUntil(lambda: ui.label_benchJtag.text().startswith("JTAG disconnected (sent "), timeout=3000)
    assert ui.label_benchJtagDot.property("state") == "off"


def test_gui_strip_failed_command_shows_unknown(env, qtbot, monkeypatch):
    from wflash.core.errors import BenchSwitchError

    def refuse(host, port, line):
        raise BenchSwitchError("refused", hint="Open Switch Debugger and press Start.")

    monkeypatch.setattr(bench_switch, "send_tcp", refuse)
    ui = env.window.ui
    ui.checkBox_benchEnabled.setChecked(True)
    ui.action_jtagConnect.trigger()
    qtbot.waitUntil(lambda: not env.window.tools_busy(), timeout=3000)
    assert ui.label_benchJtag.text() == "JTAG unknown"


def test_gui_strip_buttons_are_off_while_flashing(env):
    w = env.window
    ui = w.ui
    ui.checkBox_benchEnabled.setChecked(True)
    w.flash_active = lambda: True
    w._update_flash_controls()
    assert not ui.pushButton_benchPowerCycle.isEnabled() and not ui.toolButton_benchJtag.isEnabled()
    w.flash_active = lambda: False  # closeEvent would ask otherwise
    w._update_flash_controls()
    assert ui.pushButton_benchPowerCycle.isEnabled()
