import pytest

from wflash.core.backups import BackupStore
from wflash.core.cancel import CancelToken
from wflash.core.debug_bundle import DebugContext
from wflash.core.errors import BenchSwitchError, CancelledError as _Cancelled, FlashError, WinIDEAError
from wflash.core.fake_adapter import SYMBOL_APP as _APP, FakeWinIDEAAdapter
from wflash.core.file_list import DownloadRow, FileList, SymbolFile
from wflash.core.flash_workflow import (
    KEPT_HINT,
    MIXED_HINT,
    UNEXPECTED_MESSAGE,
    FlashRequest,
    FlashWorkflow,
    Step,
    restore_file_list,
)
from wflash.core.winidea_adapter import DOWNLOADS
from wflash.core.winidea_files import snapshot as _snapshot

OLD_APP = r"C:\fake\old\App.s3"

# -- Load to winIDEA, Flash without rollback, Restore (spec 2026-12-21) --

NEW_FILES = FileList(
    (DownloadRow(r"C:\new\FFI.s3", True, 0x400000), DownloadRow(r"C:\new\BM.s3", False, 0)),
    (SymbolFile(r"C:\new\App.elf", True),),
)


def run_files(adapter, *, program=True, backups=None, cancel=None, on_step=None, **kwargs):
    ctx = DebugContext()
    steps = []

    def step(s):
        steps.append(s)
        if on_step is not None:
            on_step(s)

    wf = FlashWorkflow(adapter, ctx, on_step=step)
    error = None
    try:
        wf.run(FlashRequest("fake-1", files=NEW_FILES, symbol_app=_APP, program=program, backups=backups,
                            **kwargs), cancel or CancelToken())
    except Exception as exc:  # returned for assertions
        error = exc
    return ctx, steps, error


def download_paths(adapter):
    return [r["Path"] for r in adapter.lists[DOWNLOADS]]


def test_load_writes_the_list_and_never_programs(tmp_path):
    adapter = FakeWinIDEAAdapter(download_seconds=0.02)
    ctx, steps, error = run_files(adapter, program=False, backups=BackupStore(tmp_path))
    assert error is None
    assert download_paths(adapter) == [r"C:\new\FFI.s3", r"C:\new\BM.s3"]
    assert adapter.lists[DOWNLOADS][0]["Offset"] == "0x400000"
    assert not {"download", "verify_flash", "reset"} & set(adapter.calls)
    assert steps == [Step.CONNECT, Step.BACKUP, Step.WRITE, Step.CHECK, Step.DONE]
    assert adapter.connected_to is None


def test_flash_writes_then_downloads(tmp_path):
    adapter = FakeWinIDEAAdapter(download_seconds=0.02)
    _ctx, steps, error = run_files(adapter, backups=BackupStore(tmp_path))
    assert error is None
    assert download_paths(adapter) == [r"C:\new\FFI.s3", r"C:\new\BM.s3"]
    assert steps == [Step.CONNECT, Step.BACKUP, Step.WRITE, Step.CHECK, Step.DOWNLOAD, Step.PROGRAM,
                     Step.RESET, Step.DONE]
    assert adapter.target_state == "halted"


def test_download_failure_keeps_the_written_list():
    adapter = FakeWinIDEAAdapter(download_seconds=0.02, fail_on={"download"})
    _ctx, steps, error = run_files(adapter)
    assert isinstance(error, FlashError)
    assert error.hint.startswith(KEPT_HINT)
    assert error.hint.count(KEPT_HINT) == 1
    assert download_paths(adapter) == [r"C:\new\FFI.s3", r"C:\new\BM.s3"]
    assert Step.DONE not in steps


def test_download_timeout_keeps_the_written_list():
    adapter = FakeWinIDEAAdapter(download_seconds=0.5)
    _ctx, steps, error = run_files(adapter, timeout_s=0)
    assert isinstance(error, FlashError) and "timed out" in str(error)
    assert error.hint.startswith(KEPT_HINT) and error.hint.count(KEPT_HINT) == 1
    assert download_paths(adapter) == [r"C:\new\FFI.s3", r"C:\new\BM.s3"]
    assert Step.DONE not in steps


def test_connection_lost_after_writing_keeps_the_written_list():
    adapter = FakeWinIDEAAdapter(download_seconds=0.02)

    def drop_at_download(step):
        if step is Step.DOWNLOAD:
            adapter.fail_on.add("connection_lost")

    _ctx, steps, error = run_files(adapter, on_step=drop_at_download)
    assert isinstance(error, WinIDEAError) and "Connection to winIDEA lost" in str(error)
    assert error.hint.startswith(KEPT_HINT) and error.hint.count(KEPT_HINT) == 1
    assert download_paths(adapter) == [r"C:\new\FFI.s3", r"C:\new\BM.s3"]
    assert "download" not in adapter.calls  # the connection was gone before anything was programmed
    assert Step.DONE not in steps


def test_unexpected_error_after_writing_is_wrapped_with_the_kept_hint(caplog):
    import logging

    class Broken(FakeWinIDEAAdapter):
        def download(self, progress, cancel, timeout_s, **_kwargs):
            raise RuntimeError("COM error")

    with caplog.at_level(logging.ERROR, logger="wflash"):
        error = run_files(Broken())[2]
    assert isinstance(error, FlashError)
    assert str(error) == UNEXPECTED_MESSAGE  # binding text stays out of the popup
    assert isinstance(error.__cause__, RuntimeError)
    assert error.hint.startswith(KEPT_HINT) and error.hint.count(KEPT_HINT) == 1
    assert error.hint != KEPT_HINT  # the advice for the error itself follows
    assert any(r.exc_info and "COM error" in str(r.exc_info[1]) for r in caplog.records)


def test_unexpected_error_before_writing_has_advice_but_no_kept_hint():
    class Broken(FakeWinIDEAAdapter):
        def get_info(self):
            raise RuntimeError("COM error")

    error = run_files(Broken())[2]
    assert isinstance(error, FlashError) and str(error) == UNEXPECTED_MESSAGE
    assert error.hint and KEPT_HINT not in error.hint


def test_failure_while_writing_has_the_kept_hint():
    adapter = FakeWinIDEAAdapter(download_seconds=0.02, fail_on={"write_list"})
    error = run_files(adapter)[2]
    assert isinstance(error, WinIDEAError) and error.hint.startswith(KEPT_HINT)
    assert "download" not in adapter.calls


def test_connect_failure_has_no_kept_hint(tmp_path):
    adapter = FakeWinIDEAAdapter(fail_on={"connect"})
    error = run_files(adapter, backups=BackupStore(tmp_path))[2]
    assert isinstance(error, WinIDEAError) and KEPT_HINT not in error.hint
    assert list(tmp_path.glob("*.json")) == []


def test_cancel_after_backup_writes_nothing_and_has_no_kept_hint(tmp_path):
    adapter = FakeWinIDEAAdapter(download_seconds=0.02)
    token = CancelToken()
    _ctx, steps, error = run_files(adapter, backups=BackupStore(tmp_path), cancel=token,
                                   on_step=lambda s: s == Step.BACKUP and token.cancel())
    assert isinstance(error, _Cancelled) and KEPT_HINT not in error.hint
    assert download_paths(adapter) == [OLD_APP]
    assert Step.WRITE not in steps
    assert len(list(tmp_path.glob("*.json"))) == 1  # the backup is taken before the first write


def test_read_back_mismatch_does_not_program(tmp_path):
    store = BackupStore(tmp_path)
    adapter = FakeWinIDEAAdapter(download_seconds=0.02, fail_on={"readback"})
    _ctx, steps, error = run_files(adapter, backups=store)
    assert isinstance(error, WinIDEAError) and error.hint.startswith(KEPT_HINT)
    assert "download" not in adapter.calls
    assert Step.DOWNLOAD not in steps
    assert store.last_written(adapter.workspace_file) is None  # recorded only after a good read-back


def test_two_loads_of_the_same_table_back_up_once(tmp_path):
    store = BackupStore(tmp_path)
    adapter = FakeWinIDEAAdapter(download_seconds=0.02)
    assert run_files(adapter, program=False, backups=store)[2] is None
    assert run_files(adapter, program=False, backups=store)[2] is None
    assert len(store.list()) == 1


def test_cancel_during_download_takes_the_normal_error_path():
    adapter = FakeWinIDEAAdapter(download_seconds=0.5)
    token = CancelToken()
    wf = FlashWorkflow(adapter, DebugContext(), on_progress=lambda p, m: token.cancel())
    with pytest.raises(_Cancelled) as info:
        wf.run(FlashRequest("fake-1", files=NEW_FILES, symbol_app=_APP), token)
    assert info.value.hint.startswith(KEPT_HINT)
    assert download_paths(adapter) == [r"C:\new\FFI.s3", r"C:\new\BM.s3"]
    assert adapter.connected_to is None


def test_snapshots_before_and_after_go_to_the_bundle():
    adapter = FakeWinIDEAAdapter(download_seconds=0.02)
    ctx, _steps, error = run_files(adapter, program=False)
    assert error is None
    assert ctx.snapshots["before"]["downloads"][0]["Path"] == OLD_APP
    assert ctx.snapshots["after_set"]["downloads"][0]["Path"] == r"C:\new\FFI.s3"


def test_restore_puts_the_backup_back():
    adapter = FakeWinIDEAAdapter(download_seconds=0.02)
    adapter.connect("fake-1")
    snap = _snapshot(adapter, _APP)
    adapter.disconnect()
    assert run_files(adapter, program=False)[2] is None
    steps = []
    restore_file_list(adapter, "fake-1", adapter.workspace_file.replace("\\", "/").upper(), snap, steps.append)
    assert download_paths(adapter) == [OLD_APP]
    assert steps == [Step.CONNECT, Step.WRITE, Step.DONE]
    assert adapter.connected_to is None


def test_restore_refuses_another_workspace():
    adapter = FakeWinIDEAAdapter(download_seconds=0.02)
    assert run_files(adapter, program=False)[2] is None
    adapter.calls.clear()
    snap = {"symbol_app": _APP, "downloads": [], "symbols": []}
    with pytest.raises(WinIDEAError) as info:
        restore_file_list(adapter, "fake-1", r"C:\other\Other.xjrf", snap)
    assert "Other.xjrf" in str(info.value)
    assert info.value.hint == "Open that workspace in winIDEA, or choose another backup."
    assert not {"read_list", "write_list", "add_item", "remove_item"} & set(adapter.calls)
    assert download_paths(adapter) == [r"C:\new\FFI.s3", r"C:\new\BM.s3"]
    assert adapter.connected_to is None


def test_restore_refuses_when_winidea_reports_no_workspace():
    adapter = FakeWinIDEAAdapter(download_seconds=0.02, workspace="")
    snap = {"symbol_app": _APP, "downloads": [], "symbols": []}
    with pytest.raises(WinIDEAError) as info:
        restore_file_list(adapter, "fake-1", r"C:\fake\SAF85xx\SAF85xx.xjrf", snap)
    assert "no workspace" in str(info.value)
    assert not {"read_list", "write_list", "add_item", "remove_item"} & set(adapter.calls)
    assert adapter.connected_to is None


def test_restore_refuses_a_backup_without_a_workspace():
    adapter = FakeWinIDEAAdapter(download_seconds=0.02)
    snap = {"symbol_app": _APP, "downloads": [], "symbols": []}
    with pytest.raises(WinIDEAError) as info:
        restore_file_list(adapter, "fake-1", "", snap)
    assert "names no workspace" in str(info.value)
    assert not {"read_list", "write_list", "add_item", "remove_item"} & set(adapter.calls)


def test_restore_failing_half_way_says_winidea_may_hold_a_mix():
    from wflash.core.flash_workflow import MIXED_HINT

    adapter = FakeWinIDEAAdapter(download_seconds=0.02)
    adapter.connect("fake-1")
    snap = _snapshot(adapter, _APP)
    adapter.disconnect()
    assert run_files(adapter, program=False)[2] is None
    adapter.fail_on = {"write_list"}
    adapter.calls.clear()
    with pytest.raises(WinIDEAError) as info:
        restore_file_list(adapter, "fake-1", adapter.workspace_file, snap)
    assert info.value.hint.startswith(MIXED_HINT)
    assert "mix of the old and the new" in info.value.hint
    assert adapter.connected_to is None


def test_restore_refused_before_writing_has_no_mix_hint():
    from wflash.core.flash_workflow import MIXED_HINT

    adapter = FakeWinIDEAAdapter(download_seconds=0.02)
    snap = {"symbol_app": _APP, "downloads": [], "symbols": []}
    with pytest.raises(WinIDEAError) as info:
        restore_file_list(adapter, "fake-1", r"C:\other\Other.xjrf", snap)
    assert MIXED_HINT not in info.value.hint


def test_restore_logs_the_traceback_of_an_unexpected_error(caplog):
    import logging

    class Broken(FakeWinIDEAAdapter):
        def read_list(self, which):
            raise RuntimeError("binding exploded")

    adapter = Broken(download_seconds=0.02)
    snap = {"symbol_app": _APP, "downloads": [], "symbols": []}
    with caplog.at_level(logging.ERROR, logger="wflash"):
        with pytest.raises(FlashError) as info:
            restore_file_list(adapter, "fake-1", adapter.workspace_file, snap)
    assert isinstance(info.value.__cause__, RuntimeError)
    assert str(info.value) == "Restoring the winIDEA file lists failed."  # binding text stays out of the message
    assert any(r.exc_info and "binding exploded" in str(r.exc_info[1]) for r in caplog.records)


def test_run_after_reset():
    adapter = FakeWinIDEAAdapter(download_seconds=0.02)
    assert run_files(adapter, run=True)[2] is None
    assert adapter.target_state == "running"


def test_no_reset():
    adapter = FakeWinIDEAAdapter(download_seconds=0.02)
    _ctx, steps, error = run_files(adapter, reset=False)
    assert error is None
    assert "reset" not in adapter.calls
    assert Step.RESET not in steps


def test_the_bundle_records_the_rows_written():
    ctx, _steps, error = run_files(FakeWinIDEAAdapter(download_seconds=0.02), program=False)
    assert error is None
    assert ctx.rows == [
        {"kind": "program", "path": r"C:\new\FFI.s3", "enabled": True, "offset": 0x400000},
        {"kind": "program", "path": r"C:\new\BM.s3", "enabled": False, "offset": 0},
        {"kind": "symbol", "path": r"C:\new\App.elf", "load": True},
    ]


def test_inaccessible_core_refuses_programming_and_keeps_the_written_list():
    adapter = FakeWinIDEAAdapter(download_seconds=0.02, fail_on={"core_inaccessible"})
    _ctx, steps, error = run_files(adapter)
    assert isinstance(error, FlashError)
    assert "A53, BBE32EP still not accessible" in str(error)
    assert "Nothing was written" in error.hint
    assert Step.DONE not in steps


def _verify_run(adapter, verify):
    return run_files(adapter, verify=verify)


def test_verify_runs_between_download_and_reset_when_requested():
    _ctx, steps, error = _verify_run(FakeWinIDEAAdapter(download_seconds=0.01), True)
    assert error is None
    assert steps.index(Step.DOWNLOAD) < steps.index(Step.VERIFY) < steps.index(Step.RESET)


def test_verify_is_skipped_by_default():
    _ctx, steps, _error = _verify_run(FakeWinIDEAAdapter(download_seconds=0.01), False)
    assert Step.VERIFY not in steps


def test_verify_failure_keeps_the_written_list():
    adapter = FakeWinIDEAAdapter(download_seconds=0.01, fail_on=["verify"])
    _ctx, steps, error = _verify_run(adapter, True)
    assert isinstance(error, FlashError) and error.hint.startswith(KEPT_HINT)
    assert download_paths(adapter) == [r"C:\new\FFI.s3", r"C:\new\BM.s3"]
    assert Step.RESET not in steps


# B1 (user, 2026-11-12): with Switch Debugger on, the adapter power-cycles the ECU instead of resetting it.
def test_power_cycle_reaches_the_adapter_when_the_cores_run():
    adapter = FakeWinIDEAAdapter(download_seconds=0.02, fail_on={"cores_running"})
    cycles = []
    _ctx, steps, error = run_files(adapter, power_cycle=lambda: cycles.append(1))
    assert error is None and Step.DONE in steps
    assert cycles == [1] and adapter.program_stats["power_cycles"] == 1


def test_no_power_cycle_without_switch_debugger():
    adapter = FakeWinIDEAAdapter(download_seconds=0.02, fail_on={"cores_running"})
    _ctx, _steps, error = run_files(adapter)
    assert error is None and adapter.program_stats["power_cycles"] == 0


def test_failed_power_cycle_programs_nothing_and_keeps_the_written_list():
    def refuse():
        raise BenchSwitchError("refused", hint="Open Switch Debugger and press Start in its TCP/IP box, then try again.")

    adapter = FakeWinIDEAAdapter(download_seconds=0.02, fail_on={"cores_running"})
    _ctx, steps, error = run_files(adapter, power_cycle=refuse)
    assert isinstance(error, FlashError) and str(error) == "Flash not started: the ECU power cycle failed."
    assert "Nothing was written" in error.hint and "press Start" in error.hint
    assert Step.DONE not in steps
