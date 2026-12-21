import logging
import sys

import pytest

from tests.fake_isystem import DATA_UMI_DEVICE, DEVICE, WORKSPACE, World, install, use_data_umi_root
from wflash.core.errors import WinIDEAError
from wflash.core.winidea_adapter import DOWNLOAD_FIELDS, DOWNLOADS, RealWinIDEAAdapter, symbols_of, tick_field


@pytest.fixture
def world(monkeypatch):
    world = World()
    install(monkeypatch, world)
    return world


@pytest.fixture
def adapter(world):
    adapter = RealWinIDEAAdapter()
    adapter.list_instances()
    return adapter


@pytest.fixture
def connected(adapter):
    adapter.connect("5315")
    yield adapter
    adapter.disconnect()


def test_list_instances_uses_the_port_as_id_because_winidea_gives_an_empty_id(world):
    [info] = RealWinIDEAAdapter().list_instances()
    assert (info.instance_id, info.workspace, info.tcp_port) == ("5315", WORKSPACE, 5315)
    assert info.label() == "SUZ_7G5_M7.xjrf (5315)"


def test_list_instances_returns_empty_when_the_module_is_missing(monkeypatch):
    monkeypatch.setitem(sys.modules, "isystem.connect", None)
    assert RealWinIDEAAdapter().list_instances() == []


def test_connect_reports_the_root_cause_when_the_module_cannot_load(monkeypatch):
    monkeypatch.setitem(sys.modules, "isystem.connect", None)
    with pytest.raises(WinIDEAError) as err:
        RealWinIDEAAdapter().connect("5315")
    assert "isystem.connect" in str(err.value)
    assert "bitness" in err.value.hint
    assert isinstance(err.value.__cause__, ImportError)


def test_connect_refuses_when_winidea_attached_to_another_workspace(adapter, world):
    world.workspace = "C:/other/Other.xjrf"
    with pytest.raises(WinIDEAError) as err:
        adapter.connect("5315")
    assert "Other.xjrf" in str(err.value)
    assert "Close" in err.value.hint
    with pytest.raises(WinIDEAError):
        adapter.get_info()  # the session was dropped


def test_connect_accepts_the_same_workspace_written_with_other_slashes(adapter, world):
    world.workspace = "C:\\WS\\suz_7g5_m7.xjrf"
    adapter.connect("5315")
    assert adapter.get_info()["workspace"] == "C:\\WS\\suz_7g5_m7.xjrf"


def test_connect_fails_when_not_attached(adapter, world):
    world.attached = False
    with pytest.raises(WinIDEAError):
        adapter.connect("5315")


def test_connect_wraps_a_connection_failure(adapter, world):
    world.connect_error = OSError("no winIDEA")
    with pytest.raises(WinIDEAError) as err:
        adapter.connect("5315")
    assert isinstance(err.value.__cause__, OSError)


def test_connect_to_an_unknown_instance_fails(adapter):
    with pytest.raises(WinIDEAError):
        adapter.connect("9999")


def test_get_info_reports_versions(connected):
    info = connected.get_info()
    assert info["winidea_version"] == "9.21.408.1.260751"
    assert info["isystem_connect"] == "9.21.408.1"
    assert info["adapter"] == "real"


def test_version_mismatch_is_a_warning_not_a_block(adapter, world, caplog):
    world.module_version = "9.26.11.2"
    with caplog.at_level(logging.WARNING):
        adapter.connect("5315")
        adapter.get_info()
    assert any("does not match" in r.getMessage() and r.levelno == logging.WARNING for r in caplog.records)


def test_download_is_not_cancellable():
    assert RealWinIDEAAdapter.download_cancellable is False


from tests.fake_isystem import DEVICE
from wflash.core.errors import MappingError

ROW1 = f"{DEVICE}.DownloadFiles[1].Path"
ELF = "/IDE/System.Debug.Applications[0].SymbolFiles.File[0].Path"


def test_read_programs_names_rows_after_their_file(connected):
    assert {e.name: e.path for e in connected.read_programs()} == {
        "Radar_SUZ05_Gen7.s3 (disabled)": "Radar_SUZ05_Gen7.s3",
        "RAD_SUZ05_FFI.s3": "../debug/out/FFI/RAD_SUZ05_FFI.s3",
        "20260623_CAL_T008.sre": "20260623_CAL_T008.sre",
    }


def test_read_programs_does_not_guess_between_two_enabled_rows_with_one_name(connected, world):
    world.options[f"{DEVICE}.DownloadFiles[2].Path"] = "other/RAD_SUZ05_FFI.s3"
    names = [e.name for e in connected.read_programs()]
    assert "RAD_SUZ05_FFI.s3" not in names
    assert "RAD_SUZ05_FFI.s3 #1" in names and "RAD_SUZ05_FFI.s3 #2" in names
    with pytest.raises(WinIDEAError):
        connected.set_program_path("RAD_SUZ05_FFI.s3", "C:/new/RAD_SUZ05_FFI.s3")


@pytest.mark.parametrize("option", ["Enabled", "ProgramAtDownload"])
def test_read_programs_refuses_a_device_that_would_not_be_programmed(connected, world, option):
    world.options[f"{DEVICE}.{option}"] = "false"
    with pytest.raises(WinIDEAError) as err:
        connected.read_programs()
    assert "Configure" in err.value.hint


def test_read_applications_lists_every_symbol_file_and_ends_at_out_of_range(connected):
    assert {e.name: e.path for e in connected.read_applications()} == {
        "App_M7/Radar_SUZ05_Gen7.elf": "../debug/out/bin/Radar_SUZ05_Gen7.elf",
        "App_BBE/BBE_Core_Gen7.elf": "BBE_Core_Gen7.elf",
        "App_A53/RAD_A53_Perception_Core.elf #0": "RAD_A53_Perception_Core.elf",
        "App_A53/RAD_A53_Perception_Core.elf #1": "Y:\\out\\RAD_A53_Perception_Core.elf",
    }


def test_set_program_path_writes_only_that_row_and_reads_back(connected, world):
    connected.read_programs()
    before = dict(world.options)
    connected.set_program_path("RAD_SUZ05_FFI.s3", "C:/new/RAD_SUZ05_FFI.s3")
    changed = {k for k in world.options if world.options[k] != before[k]}
    assert changed == {ROW1}
    assert world.options[ROW1] == "C:/new/RAD_SUZ05_FFI.s3"


def test_set_symbol_path_writes_only_that_file(connected, world):
    connected.read_applications()
    connected.set_symbol_path("App_M7/Radar_SUZ05_Gen7.elf", "C:/new/Radar_SUZ05_Gen7.elf")
    assert world.options[ELF] == "C:/new/Radar_SUZ05_Gen7.elf"
    assert world.options["/IDE/System.Debug.Applications[1].SymbolFiles.File[0].Path"] == "BBE_Core_Gen7.elf"


def test_set_path_refuses_a_file_with_another_name(connected, world):
    connected.read_programs()
    with pytest.raises(MappingError) as err:
        connected.set_program_path("RAD_SUZ05_FFI.s3", "C:/new/Other.s3")
    assert "Other.s3" in str(err.value)
    assert world.options[ROW1] == "../debug/out/FFI/RAD_SUZ05_FFI.s3"


def test_set_path_file_name_check_ignores_case_like_windows(connected, world):
    connected.read_programs()
    connected.set_program_path("RAD_SUZ05_FFI.s3", "C:/new/rad_suz05_ffi.S3")
    assert world.options[ROW1] == "C:/new/rad_suz05_ffi.S3"


def test_set_path_fails_when_the_read_back_differs(connected, world):
    connected.read_programs()
    world.set_stores = "something else"
    with pytest.raises(WinIDEAError):
        connected.set_program_path("RAD_SUZ05_FFI.s3", "C:/new/RAD_SUZ05_FFI.s3")


def test_set_path_for_a_disabled_row_fails(connected):
    connected.read_programs()
    with pytest.raises(WinIDEAError):
        connected.set_program_path("Radar_SUZ05_Gen7.s3 (disabled)", "C:/new/Radar_SUZ05_Gen7.s3")


def test_lost_connection_is_reported_as_such(connected, world):
    world.routing_lost = True
    with pytest.raises(WinIDEAError) as err:
        connected.read_programs()
    assert "lost" in str(err.value)


from wflash.core import winidea_adapter
from wflash.core.cancel import CancelToken
from wflash.core.debug_bundle import DebugContext
from wflash.core.errors import CancelledError, FlashError
from wflash.core.file_matcher import MappingRow
from wflash.core.flash_workflow import FlashRequest, FlashWorkflow, Step


def test_download_calls_begin_program_once(connected, world):
    connected.download(lambda p, m: None, CancelToken(), 600)
    assert world.calls.count("begin_program") == 1


def test_download_cancel_before_programming_writes_nothing(connected, world):
    # User decision (2026-11-12): Cancel works until begin_program starts.
    token = CancelToken()
    token.cancel()
    with pytest.raises(CancelledError):
        connected.download(lambda p, m: None, token, 600)
    assert "begin_program" not in world.calls


def test_download_ignores_cancel_once_programming_runs(connected, world):
    token = CancelToken()
    world.begin_program_hook = token.cancel  # cancelled while begin_program runs: it cannot be stopped
    phases = []
    connected.download(lambda p, m: None, token, 600, on_program=phases.append)
    assert world.calls.count("begin_program") == 1
    assert phases == [True]


def test_download_reports_estimated_progress_below_100(connected, world, monkeypatch):
    monkeypatch.setattr(winidea_adapter, "PROGRESS_TICK_S", 0.01)
    monkeypatch.setattr(winidea_adapter, "EXPECTED_PROGRAM_S", 0.02)
    world.begin_program_hook = lambda: __import__("time").sleep(0.1)
    seen = []
    connected.download(lambda p, m: seen.append((p, m)), CancelToken(), 600)
    assert seen and all(0 <= p <= winidea_adapter.MAX_ESTIMATED_PERCENT for p, _m in seen)
    assert "estimated" in seen[0][1]


def test_download_survives_a_failing_progress_callback(connected, world, monkeypatch):
    monkeypatch.setattr(winidea_adapter, "PROGRESS_TICK_S", 0.01)
    world.begin_program_hook = lambda: __import__("time").sleep(0.05)

    def boom(_p, _m):
        raise RuntimeError("signal source deleted")

    connected.download(boom, CancelToken(), 600)
    assert world.calls.count("begin_program") == 1


def test_download_past_the_timeout_warns_and_keeps_waiting(connected, world, monkeypatch, caplog):
    monkeypatch.setattr(winidea_adapter, "PROGRESS_TICK_S", 0.01)
    world.begin_program_hook = lambda: __import__("time").sleep(0.05)
    with caplog.at_level(logging.WARNING):
        connected.download(lambda p, m: None, CancelToken(), 0)
    assert any("cannot be stopped" in r.getMessage() for r in caplog.records)


def test_download_failure_warns_that_the_flash_may_be_erased(connected, world):
    world.begin_program_error = OSError("probe lost")
    with pytest.raises(FlashError) as err:
        connected.download(lambda p, m: None, CancelToken(), 600)
    assert "erased" in err.value.hint
    assert isinstance(err.value.__cause__, OSError)


def test_reset_halts_and_confirms_with_is_stopped(connected, world):
    connected.reset(run=False)
    assert world.calls[-1] == "reset"


def test_reset_with_run_runs(connected, world):
    connected.reset(run=True)
    assert world.calls[-2:] == ["reset", "run"]


def test_reset_fails_when_the_target_does_not_stop(connected, world, monkeypatch):
    monkeypatch.setattr(winidea_adapter, "HALT_WAIT_S", 0.05)
    monkeypatch.setattr(winidea_adapter, "HALT_POLL_S", 0.01)
    world.stopped_after_reset = False
    with pytest.raises(WinIDEAError) as err:
        connected.reset(run=False)
    assert "flash finished" in err.value.hint


def _rows(tmp_path):
    s3 = tmp_path / "RAD_SUZ05_FFI.s3"
    elf = tmp_path / "Radar_SUZ05_Gen7.elf"
    s3.write_text("S0\n")
    elf.write_text("x")
    return [
        MappingRow(kind="program", target="RAD_SUZ05_FFI.s3", pattern="**/RAD_SUZ05_FFI.s3", selected=s3),
        MappingRow(kind="application", target="App_M7/Radar_SUZ05_Gen7.elf", pattern="**/Radar_SUZ05_Gen7.elf", selected=elf),
    ]


def test_workflow_changes_only_the_two_paths_then_programs_once(adapter, world, tmp_path):
    before = dict(world.options)
    rows = _rows(tmp_path)
    FlashWorkflow(adapter, DebugContext()).run(FlashRequest("5315", rows), CancelToken())
    changed = {k for k in world.options if world.options[k] != before[k]}
    assert changed == {ROW1, ELF}
    assert world.options[ROW1] == str(rows[0].selected.resolve())
    assert world.calls.count("begin_program") == 1
    assert world.calls[-1] == "reset"


def test_workflow_rolls_back_both_paths_when_programming_fails(adapter, world, tmp_path):
    before = dict(world.options)
    world.begin_program_error = OSError("probe lost")
    with pytest.raises(FlashError):
        FlashWorkflow(adapter, DebugContext()).run(FlashRequest("5315", _rows(tmp_path)), CancelToken())
    assert world.options == before


def test_workflow_stops_before_programming_when_the_profile_names_a_missing_row(adapter, world, tmp_path):
    rows = _rows(tmp_path)
    rows[0] = MappingRow(kind="program", target="Nope.s3", pattern="*", selected=rows[0].selected)
    with pytest.raises(MappingError):
        FlashWorkflow(adapter, DebugContext()).run(FlashRequest("5315", rows), CancelToken())
    assert "begin_program" not in world.calls


def test_workflow_stops_before_programming_when_the_file_is_named_differently(adapter, world, tmp_path):
    before = dict(world.options)
    other = tmp_path / "Other.s3"
    other.write_text("S0\n")
    rows = _rows(tmp_path)
    rows[0] = MappingRow(kind="program", target="RAD_SUZ05_FFI.s3", pattern="*", selected=other)
    with pytest.raises(MappingError):
        FlashWorkflow(adapter, DebugContext()).run(FlashRequest("5315", rows), CancelToken())
    assert "begin_program" not in world.calls
    assert world.options == before


def _prepare_flash(world, tmp_path, corrupt=False):
    world.workspace_dir = str(tmp_path)
    world.options[f"{DEVICE}.DownloadFiles[1].Path"] = "RAD_SUZ05_FFI.s3"
    world.options[f"{DEVICE}.DownloadFiles[2].Path"] = "CAL.hex"
    (tmp_path / "RAD_SUZ05_FFI.s3").write_text(_s3(0x100, b"\x11" * 16) + "\n")
    world.flash = {0x100 + i: 0x11 for i in range(16)}
    if corrupt:
        world.flash[0x105] = 0xFF


def _s3(address, data):
    body = bytes([4 + len(data) + 1]) + address.to_bytes(4, "big") + data
    return "S3" + body.hex().upper() + f"{(~sum(body)) & 0xFF:02X}"


def test_verify_flash_passes_and_skips_disabled_and_non_srec_rows(connected, world, tmp_path):
    _prepare_flash(world, tmp_path)
    seen = []
    connected.verify_flash(lambda p, m: seen.append(p))
    assert [c for c in world.calls if c.startswith("read")] == ["read 0 0x100 16"]
    assert seen[-1] == 100


def test_verify_flash_reports_the_first_difference(connected, world, tmp_path):
    _prepare_flash(world, tmp_path, corrupt=True)
    with pytest.raises(FlashError) as err:
        connected.verify_flash(lambda p, m: None)
    assert "0x000105" in str(err.value)
    assert "Flash again" in err.value.hint


def test_verify_flash_applies_the_row_offset(connected, world, tmp_path):
    _prepare_flash(world, tmp_path)
    world.options[f"{DEVICE}.DownloadFiles[1].Offset"] = "0x1000"
    world.flash = {0x1100 + i: 0x11 for i in range(16)}
    connected.verify_flash(lambda p, m: None)
    assert "read 0 0x1100 16" in world.calls


def test_verify_flash_read_failure_logs_the_device_error(connected, world, tmp_path, caplog):
    _prepare_flash(world, tmp_path)
    world.read_error = OSError("CUMIController::read failed!")
    with caplog.at_level(logging.ERROR), pytest.raises(WinIDEAError):
        connected.verify_flash(lambda p, m: None)
    assert any("Operation failed" in r.getMessage() for r in caplog.records)


def test_verify_flash_with_a_missing_file_fails(connected, world, tmp_path):
    _prepare_flash(world, tmp_path)
    (tmp_path / "RAD_SUZ05_FFI.s3").unlink()
    with pytest.raises(FlashError):
        connected.verify_flash(lambda p, m: None)


def test_a_cancel_raised_by_the_progress_callback_cannot_stop_programming_or_verify(connected, world, tmp_path, monkeypatch, caplog):
    # WorkerContext.progress raises CancelledError once the token is set, e.g. Cancel just before the lock.
    monkeypatch.setattr(winidea_adapter, "PROGRESS_TICK_S", 0.01)
    world.begin_program_hook = lambda: __import__("time").sleep(0.05)

    def cancelled(_p, _m):
        raise CancelledError("cancelled")

    with caplog.at_level(logging.WARNING):
        connected.download(cancelled, CancelToken(), 600)
    assert world.calls.count("begin_program") == 1
    assert not any("Progress callback failed" in r.getMessage() for r in caplog.records)
    _prepare_flash(world, tmp_path)
    connected.verify_flash(cancelled)


from wflash.core.winidea_adapter import create_adapter


def test_create_adapter_real_builds_without_importing_isystem(monkeypatch):
    monkeypatch.setitem(sys.modules, "isystem.connect", None)
    assert isinstance(create_adapter("real"), RealWinIDEAAdapter)


MONITOR_ERROR = "001 - Operation failed! [fpcErrCode=0x39] [extErrCode=0x0000] [Error loading monitor]"


def test_programming_monitor_failure_advises_a_power_cycle(connected, world):
    world.begin_program_error = OSError("Device 'Program' feature: 'Error loading monitor'")
    with pytest.raises(FlashError) as err:
        connected.download(lambda p, m: None, CancelToken(), 600)
    assert err.value.hint.startswith("Turn the ECU power off and on, then flash again.")
    assert "Error loading monitor" not in str(err.value)


def test_verify_monitor_failure_says_the_flash_finished_and_advises_a_power_cycle(connected, world, tmp_path, caplog):
    _prepare_flash(world, tmp_path)
    world.read_error = OSError("CUMIController::read failed! Error code unknown to isystem.connect facade: 39")
    world.umi_last_error = MONITOR_ERROR
    with caplog.at_level(logging.ERROR), pytest.raises(WinIDEAError) as err:
        connected.verify_flash(lambda p, m: None)
    assert "Error loading monitor" not in str(err.value)
    assert any("Error loading monitor" in r.getMessage() for r in caplog.records)
    assert "power off and on" in err.value.hint
    assert "programming finished" in err.value.hint.lower()


def test_other_verify_read_failure_still_says_the_flash_finished(connected, world, tmp_path):
    _prepare_flash(world, tmp_path)
    world.read_error = OSError("probe lost")
    with pytest.raises(WinIDEAError) as err:
        connected.verify_flash(lambda p, m: None)
    assert "programming finished" in err.value.hint.lower()
    assert "power off and on" not in err.value.hint


def test_download_programs_without_a_reset_when_every_core_is_accessible(connected, world):
    # User decision (2026-11-09): check the cores first, reset only when one is NOT ACCESSIBLE.
    connected.download(lambda p, m: None, CancelToken(), 600)
    assert "reset" not in world.calls
    assert world.calls.index("get_status") < world.calls.index("begin_program")


def test_download_still_programs_when_the_reset_before_it_fails(connected, world, caplog):
    world.core_status_error = OSError("get_status not supported")  # unknown states: reset once first
    world.reset_error = OSError("reset refused")
    with caplog.at_level(logging.WARNING):
        connected.download(lambda p, m: None, CancelToken(), 600)
    assert world.calls.count("begin_program") == 1
    assert any("before programming" in r.getMessage() for r in caplog.records)


def test_download_still_programs_when_the_target_does_not_stop_after_the_reset(connected, world, monkeypatch, caplog):
    monkeypatch.setattr(winidea_adapter, "HALT_WAIT_S", 0.05)
    monkeypatch.setattr(winidea_adapter, "HALT_POLL_S", 0.01)
    world.core_status_error = OSError("get_status not supported")  # unknown states: reset once first
    world.stopped_after_reset = False
    with caplog.at_level(logging.WARNING):
        connected.download(lambda p, m: None, CancelToken(), 600)
    assert world.calls.count("begin_program") == 1
    assert any("before programming" in r.getMessage() for r in caplog.records)


def test_download_confirms_programming_by_reading_the_flash_once(connected, world):
    connected.download(lambda p, m: None, CancelToken(), 600)
    assert world.calls[-2:] == ["begin_program", f"read 0 0x0 {winidea_adapter.PROBE_BYTES}"]


def _silent_monitor_failure(world):
    # Observed: begin_program returns normally after 4.8 s, the next read fails with code 39.
    world.read_error = OSError("CUMIController::read failed! Error code unknown to isystem.connect facade: 39")
    world.umi_last_error = MONITOR_ERROR


def test_download_reports_a_program_that_failed_silently_in_every_try(connected, world, caplog):
    _silent_monitor_failure(world)
    with caplog.at_level(logging.INFO), pytest.raises(FlashError) as err:
        connected.download(lambda p, m: None, CancelToken(), 600)
    assert str(err.value) == "Flash failed: winIDEA could not start programming in 3 tries."
    assert err.value.hint == "Turn the ECU power off and on, then flash again."
    assert any("Error loading monitor" in r.getMessage() for r in caplog.records)
    assert world.calls.count("begin_program") == winidea_adapter.MAX_PROGRAM_ATTEMPTS == 3
    assert world.calls.count("reset") == 2  # the cores look fine: no reset for the first try, one per retry
    assert sum("trying again" in r.getMessage() for r in caplog.records) == 2


def test_download_tries_again_after_a_quick_silent_failure_and_succeeds(connected, world, caplog):
    _silent_monitor_failure(world)

    def heal_on_second_try():
        if world.calls.count("begin_program") == 2:
            world.read_error = None

    world.begin_program_hook = heal_on_second_try
    with caplog.at_level(logging.INFO):
        connected.download(lambda p, m: None, CancelToken(), 600)
    order = [c for c in world.calls if c in ("reset", "begin_program")]
    assert order == ["begin_program", "reset", "begin_program"]  # the retry starts with a reset
    assert any("trying again, 2 of 3" in r.getMessage() for r in caplog.records)
    assert any("try 2 of 3" in r.getMessage() for r in caplog.records)  # "Programming finished … (try 2 of 3)"


def test_download_does_not_try_again_after_a_slow_failure(connected, world, monkeypatch, caplog):
    monkeypatch.setattr(winidea_adapter, "QUICK_FAIL_S", 0.0)  # every failure counts as slow
    _silent_monitor_failure(world)
    with caplog.at_level(logging.ERROR), pytest.raises(FlashError) as err:
        connected.download(lambda p, m: None, CancelToken(), 600)
    assert str(err.value) == "Flash failed: winIDEA could not start programming."
    assert world.calls.count("begin_program") == 1
    assert any("may be erased" in r.getMessage() for r in caplog.records)


def test_download_does_not_try_again_when_the_resets_are_used_up(connected, world, monkeypatch, caplog):
    monkeypatch.setattr(winidea_adapter, "CORE_WAIT_S", 0.02)
    monkeypatch.setattr(winidea_adapter, "HALT_POLL_S", 0.01)
    world.cores = INACCESSIBLE
    world.cores_after_reset = [INACCESSIBLE] * 9 + [list(World().cores)]  # the 10th reset clears it
    _silent_monitor_failure(world)
    with caplog.at_level(logging.ERROR), pytest.raises(FlashError):
        connected.download(lambda p, m: None, CancelToken(), 600)
    assert world.calls.count("reset") == 10 and world.calls.count("begin_program") == 1
    assert any("resets for this flash are used up" in r.getMessage() for r in caplog.records)


def test_download_resets_share_one_budget_across_tries(connected, world, monkeypatch):
    monkeypatch.setattr(winidea_adapter, "CORE_WAIT_S", 0.02)
    monkeypatch.setattr(winidea_adapter, "HALT_POLL_S", 0.01)
    good = list(World().cores)
    # First try: the cores start inaccessible, 7 resets keep them so, the 8th clears it;
    # the retry resets first, and both remaining resets leave them inaccessible.
    world.cores = INACCESSIBLE
    world.cores_after_reset = [INACCESSIBLE] * 7 + [good, INACCESSIBLE, INACCESSIBLE]
    _silent_monitor_failure(world)
    with pytest.raises(FlashError) as err:
        connected.download(lambda p, m: None, CancelToken(), 600)
    assert str(err.value) == "Flash not started: A53, BBE32EP still not accessible after 10 resets."
    assert world.calls.count("reset") == 10 and world.calls.count("begin_program") == 1


def test_download_does_not_try_again_after_another_read_failure(connected, world):
    world.read_error = OSError("probe lost")
    world.umi_last_error = "001 - Operation failed!"
    with pytest.raises(FlashError) as err:
        connected.download(lambda p, m: None, CancelToken(), 600)
    assert str(err.value) == "The flash could not be confirmed."
    assert world.calls.count("begin_program") == 1


def test_workflow_restores_the_paths_and_does_not_finish_after_a_silent_failure(adapter, world, tmp_path):
    before = dict(world.options)
    _silent_monitor_failure(world)
    steps = []
    with pytest.raises(FlashError):
        FlashWorkflow(adapter, DebugContext(), on_step=steps.append).run(FlashRequest("5315", _rows(tmp_path)), CancelToken())
    assert world.options == before
    assert Step.DONE not in steps and Step.RESET not in steps


def test_download_logs_the_target_status_after_programming(connected, world, caplog):
    with caplog.at_level(logging.INFO):
        connected.download(lambda p, m: None, CancelToken(), 600)
    assert any("stopped=True" in r.getMessage() for r in caplog.records)


def test_binding_errors_stay_out_of_the_message_and_go_to_the_log(connected, world, caplog):
    world.options.pop("/iOPEN/UMIConfig.Devices.Devices[0].Enabled")
    with caplog.at_level(logging.ERROR), pytest.raises(WinIDEAError) as err:
        connected.read_programs()
    assert "E_INVALIDARG" not in str(err.value)
    assert any("E_INVALIDARG" in r.getMessage() for r in caplog.records)


def test_verify_compares_only_what_a_later_row_did_not_overwrite(connected, world, tmp_path):
    world.workspace_dir = str(tmp_path)
    world.options[f"{DEVICE}.DownloadFiles[1].Path"] = "RAD_SUZ05_FFI.s3"
    world.options[f"{DEVICE}.DownloadFiles[2].Path"] = "BM.bin"
    world.options[f"{DEVICE}.DownloadFiles[2].Offset"] = "0x104"
    (tmp_path / "RAD_SUZ05_FFI.s3").write_text(_s3(0x100, b"\x11" * 16) + "\n")
    (tmp_path / "BM.bin").write_bytes(b"\x22" * 4)
    world.flash = {0x100 + i: 0x11 for i in range(16)}
    world.flash.update({0x104 + i: 0x22 for i in range(4)})
    connected.verify_flash(lambda p, m: None)  # no false difference where BM covers the FFI
    world.flash[0x105] = 0xFF
    with pytest.raises(FlashError) as err:
        connected.verify_flash(lambda p, m: None)
    assert "0x000105" in str(err.value) and "BM.bin" in str(err.value)


def test_read_program_and_symbol_rows(connected, world):
    world.options["/IDE/System.Debug.Applications[0].SymbolFiles.File[0].Load"] = "true"
    world.options["/IDE/System.Debug.Applications[1].SymbolFiles.File[0].Load"] = "false"
    world.options["/IDE/System.Debug.Applications[2].SymbolFiles.File[0].Load"] = "true"
    world.options["/IDE/System.Debug.Applications[2].SymbolFiles.File[1].Load"] = "true"
    rows = connected.read_program_rows()
    assert [(r.index, r.name, r.enabled, r.offset) for r in rows][:2] == [
        (0, "Radar_SUZ05_Gen7.s3", False, 0x1AA000), (1, "RAD_SUZ05_FFI.s3", True, 0)]
    symbols = connected.read_symbol_rows()
    assert (symbols[0].name, symbols[0].enabled) == ("App_M7/Radar_SUZ05_Gen7.elf", True)
    assert symbols[1].enabled is False


def test_set_program_row_writes_path_and_tick_and_reads_back(connected, world):
    connected.set_program_row(1, path="C:/new/RAD_SUZ05_FFI.s3", tick=False)
    assert world.options[f"{DEVICE}.DownloadFiles[1].Path"] == "C:/new/RAD_SUZ05_FFI.s3"
    assert world.options[f"{DEVICE}.DownloadFiles[1].Enabled"] == "false"


def test_set_symbol_row_writes_the_load_field(connected, world):
    world.options["/IDE/System.Debug.Applications[0].SymbolFiles.File[0].Load"] = "false"
    connected.set_symbol_row(0, 0, tick=True)
    assert world.options["/IDE/System.Debug.Applications[0].SymbolFiles.File[0].Load"] == "true"


def test_a_tick_winidea_does_not_keep_is_an_error(connected, world):
    world.set_stores = "true"
    with pytest.raises(WinIDEAError):
        connected.set_program_row(1, tick=False)


INACCESSIBLE = [("M7_0", 2, "STOP"), ("M7_RFE", 3, "RUN"), ("A53", 1, "NOT ACCESSIBLE"),
                ("SPT", 5, "IDLE"), ("BBE32EP", 1, "NOT ACCESSIBLE")]  # spike 16, flashing failed


def test_download_logs_the_core_states_and_programs_when_none_is_inaccessible(connected, world, caplog):
    with caplog.at_level(logging.INFO):
        connected.download(lambda p, m: None, CancelToken(), 600)
    assert "reset" not in world.calls
    assert world.calls.index("get_status") < world.calls.index("begin_program")
    assert any("M7_0 STOP" in r.getMessage() and "BBE32EP RUN" in r.getMessage() for r in caplog.records)


def test_download_resets_again_until_no_core_is_inaccessible(connected, world, monkeypatch, caplog):
    monkeypatch.setattr(winidea_adapter, "CORE_WAIT_S", 0.02)
    monkeypatch.setattr(winidea_adapter, "HALT_POLL_S", 0.01)
    world.cores = INACCESSIBLE  # seen by the first check: reset
    world.cores_after_reset = [INACCESSIBLE, list(World().cores)]  # the second reset clears it
    with caplog.at_level(logging.INFO):
        connected.download(lambda p, m: None, CancelToken(), 600)
    order = [c for c in world.calls if c in ("get_status", "reset", "begin_program")]
    assert order[0] == "get_status"  # checked before any reset
    assert world.calls.count("reset") == 2 and world.calls.count("begin_program") == 1
    assert world.calls.index("begin_program") > max(i for i, c in enumerate(world.calls) if c == "reset")
    assert sum("; resetting" in r.getMessage() and "again" not in r.getMessage() for r in caplog.records) == 1
    assert sum("resetting again" in r.getMessage() for r in caplog.records) == 1  # after reset 1
    assert any("Cores before programming: M7_0 STOP" in r.getMessage() for r in caplog.records)


def test_download_gives_up_after_the_maximum_resets(connected, world, monkeypatch, caplog):
    monkeypatch.setattr(winidea_adapter, "CORE_WAIT_S", 0.02)
    monkeypatch.setattr(winidea_adapter, "HALT_POLL_S", 0.01)
    world.cores = INACCESSIBLE
    world.cores_after_reset = [INACCESSIBLE]
    with caplog.at_level(logging.ERROR), pytest.raises(FlashError) as err:
        connected.download(lambda p, m: None, CancelToken(), 600)
    assert world.calls.count("reset") == winidea_adapter.MAX_CORE_RESETS == 10
    assert "begin_program" not in world.calls
    assert str(err.value) == "Flash not started: A53, BBE32EP still not accessible after 10 resets."
    assert "Session Explorer" in err.value.hint and "Nothing was written" in err.value.hint
    assert "Power-cycle ECU" in err.value.hint
    assert any("NOT ACCESSIBLE" in r.getMessage() for r in caplog.records)


FRESH = [("M7_0", 2, "STOP"), ("M7_RFE", 2, "STOP"), ("A53", 1, "NOT ACCESSIBLE"),
         ("SPT", 1, "NOT ACCESSIBLE"), ("BBE32EP", 1, "NOT ACCESSIBLE")]  # round 16, right after power on
AFTER_RESET = [("M7_0", 2, "STOP"), ("M7_RFE", 3, "RUN"), ("A53", 3, "RUN"),
               ("SPT", 5, "IDLE"), ("BBE32EP", 3, "RUN")]  # round 16, WFlash's reset started the firmware


def test_download_programs_at_once_right_after_power_on(connected, world, caplog):
    # Round 16: a reset in this state started the firmware and programming failed; by hand it always works.
    world.cores = FRESH
    world.cores_after_reset = [AFTER_RESET]
    with caplog.at_level(logging.INFO):
        connected.download(lambda p, m: None, CancelToken(), 600)
    assert "reset" not in world.calls
    assert world.calls.count("begin_program") == 1
    assert world.calls.index("get_status") < world.calls.index("begin_program")
    assert any("just powered on" in r.getMessage() for r in caplog.records)


def test_a_retry_after_power_on_still_resets_first(connected, world, monkeypatch):
    # A quick failure in the fresh state keeps the old retry: reset, check, program (unchanged).
    monkeypatch.setattr(winidea_adapter, "CORE_WAIT_S", 0.02)
    monkeypatch.setattr(winidea_adapter, "HALT_POLL_S", 0.01)
    world.cores = FRESH
    world.cores_after_reset = [AFTER_RESET]
    real_read_back = winidea_adapter.RealWinIDEAAdapter._read_back
    failures = iter([("error loading monitor", OSError("Error loading monitor"))])

    def read_back(self, ic, cmgr):
        return next(failures, None) or real_read_back(self, ic, cmgr)

    monkeypatch.setattr(winidea_adapter.RealWinIDEAAdapter, "_read_back", read_back)
    connected.download(lambda p, m: None, CancelToken(), 600)
    order = [c for c in world.calls if c in ("reset", "begin_program")]
    assert order == ["begin_program", "reset", "begin_program"]


@pytest.mark.parametrize("states, fresh", [
    (FRESH, True),
    (AFTER_RESET, False),
    (INACCESSIBLE, False),  # M7_RFE RUN: the firmware runs, the old check applies
    ([("M7_0", 2, "STOP"), ("M7_RFE", 2, "STOP"), ("A53", 2, "STOP"), ("SPT", 5, "IDLE"), ("BBE32EP", 3, "RUN")], False),
    ([("M7_0", 1, "NOT ACCESSIBLE")], False),  # no core stopped
    ([], False),
])
def test_just_powered_on(states, fresh):
    assert winidea_adapter.just_powered_on([s for _n, s, _t in states]) is fresh
    assert winidea_adapter.just_powered_on_text([t for _n, _s, t in states]) is fresh


def test_download_programs_when_the_cores_become_accessible_within_the_grace(connected, world, monkeypatch):
    monkeypatch.setattr(winidea_adapter, "CORE_WAIT_S", 5.0)
    monkeypatch.setattr(winidea_adapter, "HALT_POLL_S", 0.01)
    world.cores = INACCESSIBLE
    world.cores_after_reset = [INACCESSIBLE]

    def recover_on_third_read():  # read 1: the check before any reset; reads 2-3: after the reset
        if world.calls.count("get_status") == 3:
            world.cores = [("M7_0", 2, "STOP"), ("A53", 2, "STOP")]

    world.get_status_hook = recover_on_third_read
    connected.download(lambda p, m: None, CancelToken(), 600)
    assert world.calls.count("reset") == 1  # recovered without another reset
    assert world.calls.count("begin_program") == 1


def test_download_programs_anyway_when_the_core_states_cannot_be_read(connected, world, caplog):
    world.core_status_error = OSError("get_status not supported")
    with caplog.at_level(logging.WARNING):
        connected.download(lambda p, m: None, CancelToken(), 600)
    assert world.calls.count("reset") == 1  # unknown states: one reset, as before the check existed
    assert world.calls.count("begin_program") == 1
    assert any("Cannot read the core states" in r.getMessage() for r in caplog.records)




def test_core_states_reads_the_session_status_only(connected, world):
    assert connected.core_states()[0] == ("M7_0", "STOP")
    assert "reset" not in world.calls and "begin_program" not in world.calls


def test_core_states_failure_is_a_short_winidea_error(connected, world):
    world.core_status_error = OSError("ICONNECT_E_ROUTING: can not access winIDEA")
    with pytest.raises(WinIDEAError) as err:
        connected.core_states()
    assert str(err.value) == "Connection to winIDEA lost while reading the core states."


def test_program_stats_count_resets_tries_and_seconds(connected, world, monkeypatch):
    monkeypatch.setattr(winidea_adapter, "CORE_WAIT_S", 0.02)
    monkeypatch.setattr(winidea_adapter, "HALT_POLL_S", 0.01)
    world.cores = INACCESSIBLE
    world.cores_after_reset = [INACCESSIBLE, list(World().cores)]
    _silent_monitor_failure(world)

    def heal_on_second_try():
        if world.calls.count("begin_program") == 2:
            world.read_error = None

    world.begin_program_hook = heal_on_second_try
    connected.download(lambda p, m: None, CancelToken(), 600)
    stats = connected.program_stats
    assert stats["resets"] == 3 and stats["tries"] == 2 and stats["program_s"] >= 0


# B1 (user, 2026-11-12): Switch Debugger on, a power cycle takes the place of the reset before programming.
class PowerSwitch:
    """Stands in for BenchSwitch.power_cycle: after it, the cores show `after` (default: just powered on)."""

    def __init__(self, world, after=None, error=None):
        self.world, self.after, self.error, self.count = world, after, error, 0

    def __call__(self):
        self.count += 1
        self.world.calls.append("power_cycle")
        if self.error:
            raise self.error
        self.world.cores = list(self.after or FRESH)


def test_b1_programs_at_once_right_after_power_on(connected, world):
    world.cores = FRESH
    switch = PowerSwitch(world)
    connected.download(lambda p, m: None, CancelToken(), 600, power_cycle=switch)
    assert switch.count == 0 and "reset" not in world.calls
    assert world.calls.count("begin_program") == 1


def test_b1_power_cycles_instead_of_resetting_when_a_core_runs(connected, world, caplog):
    world.cores = AFTER_RESET
    world.cores_after_reset = [AFTER_RESET]
    switch = PowerSwitch(world)
    with caplog.at_level(logging.INFO):
        connected.download(lambda p, m: None, CancelToken(), 600, power_cycle=switch)
    order = [c for c in world.calls if c in ("power_cycle", "reset", "begin_program")]
    assert order == ["power_cycle", "begin_program"]
    assert connected.program_stats["power_cycles"] == 1 and connected.program_stats["resets"] == 0
    assert any("Cores after power cycle 1 of 3" in r.getMessage() for r in caplog.records)


def test_b1_retry_power_cycles_instead_of_resetting(connected, world, monkeypatch):
    world.cores = FRESH
    world.cores_after_reset = [AFTER_RESET]
    real_read_back = winidea_adapter.RealWinIDEAAdapter._read_back
    failures = iter([("error loading monitor", OSError("Error loading monitor"))])
    monkeypatch.setattr(winidea_adapter.RealWinIDEAAdapter, "_read_back",
                        lambda self, ic, cmgr: next(failures, None) or real_read_back(self, ic, cmgr))
    switch = PowerSwitch(world)
    connected.download(lambda p, m: None, CancelToken(), 600, power_cycle=switch)
    order = [c for c in world.calls if c in ("power_cycle", "reset", "begin_program")]
    assert order == ["begin_program", "power_cycle", "begin_program"]


def test_b1_at_most_one_power_cycle_per_try(connected, world, monkeypatch):
    world.cores = FRESH
    monkeypatch.setattr(winidea_adapter.RealWinIDEAAdapter, "_read_back",
                        lambda self, ic, cmgr: ("error loading monitor", OSError("Error loading monitor")))
    switch = PowerSwitch(world)
    with pytest.raises(FlashError):
        connected.download(lambda p, m: None, CancelToken(), 600, power_cycle=switch)
    assert world.calls.count("begin_program") == winidea_adapter.MAX_PROGRAM_ATTEMPTS == 3
    assert switch.count == 2  # before tries 2 and 3; try 1 started just powered on
    assert "reset" not in world.calls


M7_0_LOST = [("M7_0", 1, "NOT ACCESSIBLE"), ("M7_RFE", 3, "RUN"), ("A53", 1, "NOT ACCESSIBLE"),
             ("SPT", 1, "NOT ACCESSIBLE"), ("BBE32EP", 1, "NOT ACCESSIBLE")]  # round 18, 3 of 6 power cycles
NOT_FRESH = [("M7_0", 2, "STOP"), ("M7_RFE", 3, "RUN"), ("A53", 2, "STOP"), ("SPT", 5, "IDLE"), ("BBE32EP", 3, "RUN")]


def test_b1_m7_0_lost_after_the_power_cycle_stops_with_the_recovery_steps(connected, world, monkeypatch):
    # User decision (2026-11-12): no more power cycles or resets; the user recovers the session by hand.
    monkeypatch.setattr(winidea_adapter, "POWER_ON_WAIT_S", 0.05)
    monkeypatch.setattr(winidea_adapter, "HALT_POLL_S", 0.01)
    world.cores = AFTER_RESET
    switch = PowerSwitch(world, after=M7_0_LOST)
    with pytest.raises(FlashError) as err:
        connected.download(lambda p, m: None, CancelToken(), 600, power_cycle=switch)
    assert switch.count == 1 and "reset" not in world.calls and "begin_program" not in world.calls
    assert str(err.value) == "Flash not started: M7_0 is not accessible after the power cycle."
    hint = err.value.hint
    assert hint.startswith("Nothing was written to the flash.")
    for step in ("Debug > End Session", "Disconnect JTAG", "Power-cycle ECU", "Connect JTAG",
                 "Attach the debugger", "Check winIDEA cores", "Flash again"):
        assert step in hint
    assert hint.index("End Session") < hint.index("Disconnect JTAG") < hint.index("Power-cycle ECU") \
        < hint.index("Connect JTAG") < hint.index("Attach") < hint.index("Check winIDEA cores")


def test_b1_power_cycles_again_when_not_fresh(connected, world, monkeypatch):
    monkeypatch.setattr(winidea_adapter, "POWER_ON_WAIT_S", 0.05)
    monkeypatch.setattr(winidea_adapter, "HALT_POLL_S", 0.01)
    world.cores = AFTER_RESET
    states = iter([NOT_FRESH, FRESH])

    class Switch(PowerSwitch):
        def __call__(self):
            super().__call__()
            self.world.cores = list(next(states))

    switch = Switch(world)
    connected.download(lambda p, m: None, CancelToken(), 600, power_cycle=switch)
    assert switch.count == 2 and "reset" not in world.calls
    assert world.calls.count("begin_program") == 1


def test_b1_refuses_after_the_maximum_power_cycles(connected, world, monkeypatch):
    monkeypatch.setattr(winidea_adapter, "POWER_ON_WAIT_S", 0.05)
    monkeypatch.setattr(winidea_adapter, "HALT_POLL_S", 0.01)
    world.cores = AFTER_RESET
    switch = PowerSwitch(world, after=NOT_FRESH)
    with pytest.raises(FlashError) as err:
        connected.download(lambda p, m: None, CancelToken(), 600, power_cycle=switch)
    assert switch.count == winidea_adapter.MAX_POWER_CYCLES == 3
    assert "reset" not in world.calls and "begin_program" not in world.calls
    assert "after 3 power cycles" in str(err.value) and "Nothing was written" in err.value.hint


def test_b1_cancel_between_power_cycles_writes_nothing(connected, world, monkeypatch):
    # User decision (2026-11-12): Cancel stops a retry. The power cycle in progress runs to its end.
    monkeypatch.setattr(winidea_adapter, "POWER_ON_WAIT_S", 0.05)
    monkeypatch.setattr(winidea_adapter, "HALT_POLL_S", 0.01)
    world.cores = AFTER_RESET
    token = CancelToken()

    class Switch(PowerSwitch):
        def __call__(self):
            super().__call__()
            token.cancel()  # the user presses Cancel during the first power cycle

    switch = Switch(world, after=NOT_FRESH)
    with pytest.raises(CancelledError):
        connected.download(lambda p, m: None, token, 600, power_cycle=switch)
    assert switch.count == 1 and "begin_program" not in world.calls


def test_retry_unlocks_cancel_and_a_cancel_then_stops_it(connected, world, monkeypatch):
    world.cores = FRESH
    world.cores_after_reset = [AFTER_RESET]
    token = CancelToken()
    monkeypatch.setattr(winidea_adapter.RealWinIDEAAdapter, "_read_back",
                        lambda self, ic, cmgr: ("error loading monitor", OSError("Error loading monitor")))
    phases = []

    def on_program(active):
        phases.append(active)
        if not active:
            token.cancel()  # Cancel pressed once the retry is announced

    switch = PowerSwitch(world)
    with pytest.raises(CancelledError):
        connected.download(lambda p, m: None, token, 600, power_cycle=switch, on_program=on_program)
    assert phases == [True, False]
    assert world.calls.count("begin_program") == 1 and switch.count == 0


def test_b1_failed_power_cycle_does_not_program(connected, world):
    from wflash.core.errors import BenchSwitchError

    world.cores = AFTER_RESET
    switch = PowerSwitch(world, error=BenchSwitchError("refused", hint="Open Switch Debugger and press Start."))
    with pytest.raises(FlashError) as err:
        connected.download(lambda p, m: None, CancelToken(), 600, power_cycle=switch)
    assert "begin_program" not in world.calls
    assert str(err.value) == "Flash not started: the ECU power cycle failed."
    assert err.value.hint == "Nothing was written to the flash. Open Switch Debugger and press Start."


# Spike 19 (2026-11-12): workspace DD_05_02_01 on winIDEA 9.21.324 keeps the device list under /iOPEN/Data.UMI.
def test_data_umi_workspace_reads_and_writes_under_its_own_root(connected, world, caplog):
    from tests.fake_isystem import DATA_UMI_DEVICE, use_data_umi_root

    use_data_umi_root(world)
    with caplog.at_level(logging.INFO):
        names = [entry.name for entry in connected.read_programs()]
    assert "RAD_SUZ05_FFI.s3" in names and "20260623_CAL_T008.sre" in names
    assert any("/iOPEN/Data.UMI.Devices.Devices" in r.getMessage() for r in caplog.records)
    connected.set_program_path("RAD_SUZ05_FFI.s3", r"C:\new\RAD_SUZ05_FFI.s3")
    assert world.options[f"{DATA_UMI_DEVICE}.DownloadFiles[1].Path"] == r"C:\new\RAD_SUZ05_FFI.s3"
    assert not any("UMIConfig" in c for c in world.calls if c.startswith("setOption"))


def test_umiconfig_workspace_never_tries_the_other_root(connected, world):
    connected.read_programs()
    assert connected._devices == "/iOPEN/UMIConfig.Devices.Devices"


def test_no_device_root_is_a_short_winidea_error(connected, world):
    world.options = {k: v for k, v in world.options.items() if "Devices.Devices" not in k}
    with pytest.raises(WinIDEAError) as err:
        connected.read_programs()
    assert "reading the download files" in str(err.value)


# -- list API (Round 22: add/remove rows, Round 23: fields of a row) --
SYMBOLS_M7 = "/IDE/System.Debug.Applications[0].SymbolFiles.File"
SYMBOL_XJRF = """<?xml version="1.0"?>
<Workspace><Applications>
  <__.0><Name>App_M7</Name><SymbolFiles><File>
    <__.0><Path>a.elf</Path><Load>true</Load><Options><Elf><LoadCodeFrom>V</LoadCodeFrom></Elf></Options></__.0>
  </File></SymbolFiles></__.0>
</Applications></Workspace>
"""


def test_list_names_and_tick_fields():
    assert DOWNLOAD_FIELDS == ("Path", "Enabled", "Offset", "OffsetSub", "Partition", "Type")
    assert symbols_of("App_M7") == "symbols:App_M7"
    assert tick_field(DOWNLOADS) == "Enabled"
    assert tick_field(symbols_of("App_BBE")) == "Load"


def test_read_list_of_downloads_returns_the_six_fields_of_every_row(connected):
    rows = connected.read_list(DOWNLOADS)
    assert len(rows) == 3
    assert all(tuple(row) == DOWNLOAD_FIELDS for row in rows)
    assert rows[0] == {"Path": "Radar_SUZ05_Gen7.s3", "Enabled": "false", "Offset": "0x1AA000",
                       "OffsetSub": "0x0", "Partition": "0", "Type": "Auto"}


def test_read_list_leaves_out_a_field_a_row_does_not_resolve(connected, world, tmp_path):
    world.workspace = str(tmp_path / "missing.xjrf")
    rows = connected.read_list(symbols_of("App_M7"))
    assert rows == [{"Path": "../debug/out/bin/Radar_SUZ05_Gen7.elf", "Load": "true"}]
    assert connected.read_list(symbols_of("App_BBE")) == [{"Path": "BBE_Core_Gen7.elf"}]


def test_add_item_appends_and_returns_the_old_size(connected, world):
    assert connected.add_item(DOWNLOADS) == 3
    assert f"addDynamicOption {DEVICE}.DownloadFiles -1" in world.calls
    assert connected.read_list(DOWNLOADS)[3] == {"Path": "", "Enabled": "true", "Offset": "0x0",
                                                 "OffsetSub": "0x0", "Partition": "0", "Type": "Auto"}
    assert connected.add_item(symbols_of("App_M7")) == 1
    assert world.options[f"{SYMBOLS_M7}[1].Load"] == "true"


def test_add_item_refuses_when_winidea_puts_the_row_elsewhere(connected, world, monkeypatch):
    ide = connected._ide
    monkeypatch.setattr(ide, "addDynamicOption", lambda url, index=-1: 0, raising=False)
    with pytest.raises(WinIDEAError) as err:
        connected.add_item(DOWNLOADS)
    assert "0" in str(err.value) and "3" in str(err.value)
    assert "Restore winIDEA files" in err.value.hint


def test_add_item_failure_is_short_and_keeps_the_cause(connected, world):
    world.add_error = ValueError("E_FAIL fpcErrCode=0x39")
    with pytest.raises(WinIDEAError) as err:
        connected.add_item(DOWNLOADS)
    assert "0x39" not in str(err.value)
    assert isinstance(err.value.__cause__, ValueError)


def test_remove_item_shifts_the_rows_after_it_down(connected, world):
    before = connected.read_list(DOWNLOADS)
    connected.remove_item(DOWNLOADS, 1)
    assert f"removeDynamicOption {DEVICE}.DownloadFiles 1" in world.calls
    assert connected.read_list(DOWNLOADS) == [before[0], before[2]]


@pytest.mark.parametrize("index", [-1, 3])
def test_remove_item_refuses_a_row_that_does_not_exist(connected, world, index):
    with pytest.raises(WinIDEAError) as err:
        connected.remove_item(DOWNLOADS, index)
    assert f"Row {index} does not exist" in str(err.value)
    assert not any(call.startswith("removeDynamicOption") for call in world.calls)


def test_remove_item_failure_goes_through_the_short_message(connected, world):
    world.remove_error = AttributeError("ICONNECT_E_ROUTING: can not access winIDEA.")
    with pytest.raises(WinIDEAError) as err:
        connected.remove_item(DOWNLOADS, 0)
    assert "Connection to winIDEA lost" in str(err.value)


def test_set_field_writes_and_reads_back(connected, world):
    connected.set_field(DOWNLOADS, 2, "Enabled", "false")
    assert world.options[f"{DEVICE}.DownloadFiles[2].Enabled"] == "false"
    connected.set_field(symbols_of("App_A53"), 1, "Path", "Z:/new.elf")
    assert world.options["/IDE/System.Debug.Applications[2].SymbolFiles.File[1].Path"] == "Z:/new.elf"


def test_set_field_raises_when_winidea_stores_something_else(connected, world):
    world.set_stores = "other"
    with pytest.raises(WinIDEAError):
        connected.set_field(DOWNLOADS, 0, "Offset", "0x10")


def test_symbols_of_resolves_the_application_index(connected, world):
    connected.add_item(symbols_of("App_M7"))
    assert f"addDynamicOption {SYMBOLS_M7} -1" in world.calls


def test_an_unknown_application_raises_with_the_hint(connected):
    with pytest.raises(WinIDEAError) as err:
        connected.read_list(symbols_of("App_X"))
    assert "App_X" in str(err.value)
    assert "symbol_app" in err.value.hint


def test_list_fields_reads_the_symbol_fields_from_the_workspace_file(connected, world, tmp_path):
    xjrf = tmp_path / "ws.xjrf"
    xjrf.write_text(SYMBOL_XJRF, encoding="utf-8")
    world.workspace = str(xjrf)
    assert connected.list_fields(symbols_of("App_M7")) == ("Path", "Load", "Options.Elf.LoadCodeFrom")
    assert connected.list_fields(DOWNLOADS) == DOWNLOAD_FIELDS
    assert connected.read_list(symbols_of("App_M7")) == [{
        "Path": "../debug/out/bin/Radar_SUZ05_Gen7.elf", "Load": "true",
        "Options.Elf.LoadCodeFrom": "Program Headers - Virtual",
    }]


def test_list_fields_without_the_workspace_file_logs_and_keeps_path_and_load(connected, world, tmp_path, caplog):
    world.workspace = str(tmp_path / "missing.xjrf")
    with caplog.at_level(logging.WARNING, logger="wflash"):
        assert connected.list_fields(symbols_of("App_M7")) == ("Path", "Load")
    assert "Cannot read the symbol file fields" in caplog.text


def test_list_calls_work_on_the_data_umi_root(connected, world):
    use_data_umi_root(world)
    assert len(connected.read_list(DOWNLOADS)) == 3
    assert connected.add_item(DOWNLOADS) == 3
    connected.set_field(DOWNLOADS, 3, "Path", "C:/x.s3")
    assert world.options[f"{DATA_UMI_DEVICE}.DownloadFiles[3].Path"] == "C:/x.s3"
    connected.remove_item(DOWNLOADS, 0)
    assert len(connected.read_list(DOWNLOADS)) == 3
