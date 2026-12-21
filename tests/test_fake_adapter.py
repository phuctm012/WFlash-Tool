import pytest

from wflash.core.cancel import CancelToken
from wflash.core.errors import CancelledError, FlashError, WinIDEAError
from wflash.core.fake_adapter import INSTANCE_ID, FakeWinIDEAAdapter
from wflash.core.winidea_adapter import DOWNLOADS, FileEntry, InstanceInfo, create_adapter, symbols_of


def connected(**kwargs):
    adapter = FakeWinIDEAAdapter(download_seconds=0.02, **kwargs)
    adapter.connect("fake-1")
    return adapter


def test_instance_label_uses_workspace_file_name():
    info = InstanceInfo("id-7", r"C:\ws\SAF85xx.xjrf", 5313)
    assert info.label() == "SAF85xx.xjrf (id-7)"


def test_requires_connection():
    with pytest.raises(WinIDEAError, match="Not connected"):
        FakeWinIDEAAdapter().read_programs()


def test_connect_unknown_instance():
    with pytest.raises(WinIDEAError, match="No winIDEA instance"):
        FakeWinIDEAAdapter().connect("other")


def test_list_and_read_defaults():
    adapter = FakeWinIDEAAdapter()
    assert [i.instance_id for i in adapter.list_instances()] == ["fake-1"]
    adapter.connect("fake-1")
    assert [e.name for e in adapter.read_programs()] == ["App"]
    assert [e.name for e in adapter.read_applications()] == ["CM7_0", "CM7_1"]
    assert adapter.get_info()["adapter"] == "fake"


def test_set_paths_download_reset():
    adapter = connected()
    adapter.set_program_path("App", "/new/App.s3")
    adapter.set_symbol_path("CM7_0", "/new/a.elf")
    assert FileEntry("App", "/new/App.s3") in adapter.read_programs()
    progress = []
    adapter.download(lambda p, m: progress.append(p), CancelToken(), timeout_s=60)
    assert progress[-1] == 100
    adapter.reset(run=False)
    assert adapter.target_state == "halted"
    adapter.reset(run=True)
    assert adapter.target_state == "running"


def test_set_unknown_entry():
    with pytest.raises(WinIDEAError, match="Unknown program entry"):
        connected().set_program_path("Nope", "/x")


def test_injected_download_failure_mid_way():
    adapter = connected(fail_on={"download"})
    progress = []
    with pytest.raises(FlashError, match="injected"):
        adapter.download(lambda p, m: progress.append(p), CancelToken(), timeout_s=60)
    assert progress and progress[-1] < 100


def test_injected_reset_failure():
    with pytest.raises(WinIDEAError, match="injected in 'reset'"):
        connected(fail_on={"reset"}).reset(run=False)


def test_cancel_during_download():
    adapter = connected()
    token = CancelToken()
    with pytest.raises(CancelledError):
        adapter.download(lambda p, m: token.cancel(), token, timeout_s=60)


def test_timeout():
    with pytest.raises(FlashError, match="timed out"):
        connected().download(lambda p, m: None, CancelToken(), timeout_s=0)


def test_from_env(monkeypatch):
    monkeypatch.setenv("WFLASH_FAKE_FAIL", "download, reset")
    monkeypatch.setenv("WFLASH_FAKE_DOWNLOAD_S", "0.5")
    adapter = FakeWinIDEAAdapter.from_env()
    assert adapter.fail_on == {"download", "reset"}
    assert adapter.download_seconds == 0.5


def test_create_adapter():
    assert isinstance(create_adapter("fake"), FakeWinIDEAAdapter)
    with pytest.raises(ValueError):
        create_adapter("other")


def test_list_instances_failure_returns_empty():
    adapter = FakeWinIDEAAdapter(fail_on={"list_instances"})
    assert adapter.list_instances() == []


def test_connection_lost_after_successful_connect():
    adapter = connected(fail_on={"connection_lost"})
    assert adapter.connected_to == "fake-1"
    lost = "Connection to winIDEA lost"
    with pytest.raises(WinIDEAError, match=lost):
        adapter.get_info()
    with pytest.raises(WinIDEAError, match=lost):
        adapter.read_programs()
    with pytest.raises(WinIDEAError, match=lost):
        adapter.read_applications()
    with pytest.raises(WinIDEAError, match=lost):
        adapter.set_program_path("App", "/x")
    with pytest.raises(WinIDEAError, match=lost):
        adapter.set_symbol_path("CM7_0", "/x")
    with pytest.raises(WinIDEAError, match=lost):
        adapter.download(lambda p, m: None, CancelToken(), timeout_s=60)
    with pytest.raises(WinIDEAError, match=lost):
        adapter.reset(run=True)
    adapter.disconnect()
    assert adapter.connected_to is None


def test_verify_flash_passes_and_can_fail():
    connected().verify_flash(lambda p, m: None)
    failing = FakeWinIDEAAdapter(fail_on=["verify"])
    failing.connect(INSTANCE_ID)
    with pytest.raises(FlashError):
        failing.verify_flash(lambda p, m: None)


def test_core_states_and_program_stats():
    adapter = connected()
    assert ("M7_0", "STOP") in adapter.core_states()
    adapter.download_seconds = 0.01
    adapter.download(lambda p, m: None, CancelToken(), 60)
    assert adapter.program_stats == {"resets": 0, "tries": 1, "program_s": 0.0, "power_cycles": 0}
    with pytest.raises(WinIDEAError):
        connected(fail_on={"core_states"}).core_states()


def test_list_defaults_follow_programs_and_applications():
    adapter = connected()
    rows = adapter.read_list(DOWNLOADS)
    assert rows == [{"Path": r"C:\fake\old\App.s3", "Enabled": "true", "Offset": "0x0",
                     "OffsetSub": "0x0", "Partition": "0", "Type": "Auto"}]
    symbols = adapter.read_list(symbols_of("App_M7"))
    assert [r["Path"] for r in symbols] == [r"C:\fake\old\cm7_0.elf", r"C:\fake\old\cm7_1.elf"]
    assert all(r["Load"] == "true" and r["Options.Elf.LoadCodeFrom"] == "Program Headers - Virtual" for r in symbols)
    assert adapter.list_fields(DOWNLOADS) == ("Path", "Enabled", "Offset", "OffsetSub", "Partition", "Type")


def test_unknown_list_raises_with_hint():
    with pytest.raises(WinIDEAError) as err:
        connected().read_list(symbols_of("Nope"))
    assert err.value.hint


def test_read_list_is_a_copy():
    adapter = connected()
    adapter.read_list(DOWNLOADS)[0]["Path"] = "changed"
    assert adapter.lists[DOWNLOADS][0]["Path"] == r"C:\fake\old\App.s3"


def test_add_then_remove_leaves_list_unchanged():
    adapter = connected()
    before = adapter.read_list(DOWNLOADS)
    index = adapter.add_item(DOWNLOADS)
    assert index == 1 and adapter.read_list(DOWNLOADS)[1]["Enabled"] == "true"
    adapter.remove_item(DOWNLOADS, index)
    assert adapter.read_list(DOWNLOADS) == before


def test_added_symbol_row_loads_physical():
    adapter = connected()
    index = adapter.add_item(symbols_of("App_M7"))
    assert adapter.read_list(symbols_of("App_M7"))[index]["Options.Elf.LoadCodeFrom"] == "Program Headers - Physical"


def test_remove_negative_index_asserts():
    with pytest.raises(AssertionError):
        connected().remove_item(DOWNLOADS, -1)


def test_set_field_writes_and_needs_connection():
    adapter = connected()
    adapter.set_field(DOWNLOADS, 0, "Path", "x.s3")
    assert adapter.lists[DOWNLOADS][0]["Path"] == "x.s3"
    with pytest.raises(WinIDEAError, match="Not connected"):
        FakeWinIDEAAdapter().set_field(DOWNLOADS, 0, "Path", "x")


def test_write_list_injection_fails_on_third_call():
    adapter = connected(fail_on=["write_list"])
    adapter.set_field(DOWNLOADS, 0, "Path", "a")
    adapter.set_field(DOWNLOADS, 0, "Offset", "0x10")
    with pytest.raises(WinIDEAError, match="write_list"):
        adapter.set_field(DOWNLOADS, 0, "Enabled", "false")
    row = adapter.lists[DOWNLOADS][0]
    assert row["Path"] == "a" and row["Offset"] == "0x10" and row["Enabled"] == "true"


def test_readback_injection_corrupts_path_silently():
    adapter = connected(fail_on=["readback"])
    adapter.set_field(DOWNLOADS, 0, "Path", "a.s3")
    adapter.set_field(DOWNLOADS, 0, "Offset", "0x10")
    row = adapter.read_list(DOWNLOADS)[0]
    assert row["Path"] == "a.s3.bad" and row["Offset"] == "0x10"


def test_add_and_remove_injection():
    adapter = connected(fail_on=["add_item", "remove_item"])
    with pytest.raises(WinIDEAError, match="add_item") as err:
        adapter.add_item(DOWNLOADS)
    assert err.value.hint
    with pytest.raises(WinIDEAError, match="remove_item") as err:
        adapter.remove_item(DOWNLOADS, 0)
    assert err.value.hint
    assert len(adapter.lists[DOWNLOADS]) == 1
