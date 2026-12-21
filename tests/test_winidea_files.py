import copy

import pytest

from wflash.core.errors import WinIDEAError
from wflash.core.fake_adapter import DOWNLOAD_DEFAULTS, INSTANCE_ID, SYMBOL_APP, SYMBOL_DEFAULTS, FakeWinIDEAAdapter
from wflash.core.file_list import DownloadRow, FileList, SymbolFile
from wflash.core.winidea_adapter import DOWNLOADS, symbols_of
from wflash.core.winidea_files import (
    check_written, download_items, file_list_of, restore_snapshot, snapshot, symbol_items, symbol_template,
    write_file_list, write_items,
)

SYMBOLS = symbols_of(SYMBOL_APP)


def downloads(*paths):
    return [{**DOWNLOAD_DEFAULTS, "Path": p} for p in paths]


def symbols(*paths):
    return [{**SYMBOL_DEFAULTS, "Path": p, "Options.Elf.LoadCodeFrom": "Program Headers - Virtual"} for p in paths]


def connected(downloads_list, symbols_list=None, **kwargs):
    lists = {DOWNLOADS: downloads_list, SYMBOLS: symbols_list if symbols_list is not None else symbols(r"C:\a.elf")}
    adapter = FakeWinIDEAAdapter(lists=lists, **kwargs)
    adapter.connect(INSTANCE_ID)
    adapter.calls.clear()
    return adapter


def test_items_from_rows():
    rows = (DownloadRow(r"C:\x\FFI.s3", True, 0x400000), DownloadRow(r"C:\x\BM.s3", False, 0))
    assert download_items(rows) == [
        {"Enabled": "true", "Offset": "0x400000", "OffsetSub": "0x0", "Partition": "0", "Type": "Auto",
         "Path": r"C:\x\FFI.s3"},
        {"Enabled": "false", "Offset": "0x0", "OffsetSub": "0x0", "Partition": "0", "Type": "Auto",
         "Path": r"C:\x\BM.s3"},
    ]
    assert symbol_items((SymbolFile(r"C:\a.elf", False),)) == [{"Load": "false", "Path": r"C:\a.elf"}]


def test_fewer_rows_removes_from_the_highest_index_down():
    adapter = connected(downloads("a.s3", "b.s3", "c.s3", "d.s3"))
    write_items(adapter, DOWNLOADS, download_items((DownloadRow("a.s3", True, 0),)))
    removes = [c for c in adapter.calls if c == "remove_item"]
    assert len(removes) == 3
    assert [r["Path"] for r in adapter.lists[DOWNLOADS]] == ["a.s3"]


def test_remove_order_is_descending(caplog):
    caplog.set_level("DEBUG", logger="wflash.calls")
    adapter = connected(downloads("a.s3", "b.s3", "c.s3", "d.s3"))
    write_items(adapter, DOWNLOADS, download_items((DownloadRow("a.s3", True, 0),)))
    order = [r.getMessage() for r in caplog.records if r.getMessage().startswith("fake.remove_item")]
    assert order == [f"fake.remove_item {DOWNLOADS} 3", f"fake.remove_item {DOWNLOADS} 2",
                     f"fake.remove_item {DOWNLOADS} 1"]


def test_same_length_writes_only_differing_fields():
    adapter = connected(downloads("a.s3", "b.s3"))
    wanted = download_items((DownloadRow("a.s3", True, 0), DownloadRow("B2.s3", False, 0x10)))
    write_items(adapter, DOWNLOADS, wanted)
    # row 1: Enabled, Offset, Path differ; row 0 matches
    assert adapter.calls.count("write_list") == 3
    assert "add_item" not in adapter.calls and "remove_item" not in adapter.calls
    assert adapter.lists[DOWNLOADS][1] == {**DOWNLOAD_DEFAULTS, "Path": "B2.s3", "Enabled": "false", "Offset": "0x10"}


def test_unchanged_list_writes_nothing():
    adapter = connected(downloads("a.s3"))
    write_items(adapter, DOWNLOADS, download_items((DownloadRow("a.s3", True, 0),)))
    assert "write_list" not in adapter.calls


def test_more_rows_tick_before_path_and_template_copied(caplog):
    caplog.set_level("DEBUG", logger="wflash.calls")
    adapter = connected(downloads("a.s3"), symbols(r"C:\a.elf"))
    template = symbol_template(snapshot(adapter, SYMBOL_APP))
    assert template["Options.Elf.LoadCodeFrom"] == "Program Headers - Virtual"
    assert "Path" not in template and "Load" not in template
    caplog.clear()
    wanted = symbol_items((SymbolFile(r"C:\a.elf", True), SymbolFile(r"C:\b.elf", False)))
    write_items(adapter, SYMBOLS, wanted, template)
    new = adapter.lists[SYMBOLS][1]
    assert new["Path"] == r"C:\b.elf" and new["Load"] == "false"
    assert new["Options.Elf.LoadCodeFrom"] == "Program Headers - Virtual"
    writes = [r.getMessage() for r in caplog.records if r.getMessage().startswith("fake.write_list")]
    fields = [w.split("]", 1)[1] for w in writes]
    assert fields[0].startswith(".Load=") and fields[-1].startswith(".Path=")


def test_new_download_rows_appended():
    adapter = connected(downloads("a.s3"))
    rows = (DownloadRow("a.s3", True, 0), DownloadRow("b.s3", True, 0x200), DownloadRow("c.s3", False, 0))
    write_items(adapter, DOWNLOADS, download_items(rows))
    assert file_list_of({"symbol_app": SYMBOL_APP, "downloads": adapter.lists[DOWNLOADS], "symbols": []}).downloads == rows


def test_add_item_at_unexpected_index_raises():
    adapter = connected(downloads("a.s3"))
    adapter.add_item = lambda which: 5
    with pytest.raises(WinIDEAError, match="expected 1") as info:
        write_items(adapter, DOWNLOADS, download_items((DownloadRow("a.s3", True, 0), DownloadRow("b.s3", True, 0))))
    assert "Restore winIDEA files" in info.value.hint


def test_file_list_of_parses_snapshot():
    snap = {"symbol_app": SYMBOL_APP, "downloads": downloads("a.s3") + [{**DOWNLOAD_DEFAULTS, "Path": "b.s3",
                                                                         "Enabled": "false", "Offset": "0x1F0"}],
            "symbols": [{**SYMBOL_DEFAULTS, "Path": "x.elf", "Load": "false"}]}
    assert file_list_of(snap) == FileList(
        (DownloadRow("a.s3", True, 0), DownloadRow("b.s3", False, 0x1F0)), (SymbolFile("x.elf", False),))


def test_symbol_template_none_without_symbol_files(caplog):
    assert symbol_template({"symbol_app": SYMBOL_APP, "downloads": [], "symbols": []}) is None
    assert any(r.levelname == "WARNING" for r in caplog.records)


def test_write_file_list_round_trip():
    adapter = connected(downloads("old.s3", "old2.s3", "old3.s3"), symbols(r"C:\old.elf"))
    template = symbol_template(snapshot(adapter, SYMBOL_APP))
    files = FileList((DownloadRow("FFI.s3", True, 0x400000), DownloadRow("CAL.sre", True, 0)),
                     (SymbolFile(r"C:\ffi.elf", True), SymbolFile(r"C:\bm.elf", False)))
    after = write_file_list(adapter, files, SYMBOL_APP, template)
    assert after == snapshot(adapter, SYMBOL_APP)
    assert file_list_of(after) == files
    check_written(files, after)


def test_readback_mismatch_raises():
    adapter = connected(downloads("old.s3"), fail_on={"readback"})
    files = FileList((DownloadRow("FFI.s3", True, 0),), (SymbolFile(r"C:\a.elf", True),))
    after = write_file_list(adapter, files, SYMBOL_APP, None)
    with pytest.raises(WinIDEAError, match="different file list") as info:
        check_written(files, after)
    assert "Nothing was programmed" in info.value.hint


def test_check_written_counts_rows():
    files = FileList((DownloadRow("a.s3", True, 0),), ())
    after = {"symbol_app": SYMBOL_APP, "downloads": downloads("a.s3", "b.s3"), "symbols": []}
    with pytest.raises(WinIDEAError, match="download row 2"):
        check_written(files, after)


def test_partial_write_keeps_first_rows():
    adapter = connected(downloads("a.s3", "b.s3", "c.s3"), fail_on={"write_list"})
    wanted = download_items((DownloadRow("A.s3", True, 0), DownloadRow("B.s3", True, 0), DownloadRow("C.s3", True, 0)))
    with pytest.raises(WinIDEAError):
        write_items(adapter, DOWNLOADS, wanted)
    assert [r["Path"] for r in adapter.lists[DOWNLOADS]] == ["A.s3", "B.s3", "c.s3"]


def test_restore_puts_every_field_back():
    adapter = connected(downloads("a.s3", "b.s3"), symbols(r"C:\a.elf", r"C:\b.elf"))
    before = snapshot(adapter, SYMBOL_APP)
    original = copy.deepcopy(adapter.lists)
    files = FileList((DownloadRow("X.s3", False, 0x10), DownloadRow("Y.s3", True, 0), DownloadRow("Z.s3", True, 0)),
                     (SymbolFile(r"C:\x.elf", False),))
    write_file_list(adapter, files, SYMBOL_APP, None)
    adapter.lists[SYMBOLS][0]["Options.Offset"] = "0x99"
    restore_snapshot(adapter, before)
    assert adapter.lists == original


def test_restore_mismatch_raises():
    adapter = connected(downloads("a.s3"))
    before = snapshot(adapter, SYMBOL_APP)
    adapter.lists[DOWNLOADS][0]["Path"] = "other.s3"
    adapter.fail_on.add("readback")
    with pytest.raises(WinIDEAError):
        restore_snapshot(adapter, before)
