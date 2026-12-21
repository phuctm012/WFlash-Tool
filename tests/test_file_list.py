from pathlib import Path

import pytest

from wflash.core.errors import MappingError
from wflash.core.file_list import Row, State, block_reason, build_file_list, mark_missing
from wflash.core.file_matcher import find_files


def row(key, path, ticked=True, state=State.READY, **kw):
    return Row(key, key.upper(), Path(path) if path else None, ticked, state, **kw)


def test_order_kept_unticked_disabled_and_no_path_skipped():
    progs = [row("a", "/x/a.s3", offset=None), row("b", "/x/b.s3", ticked=False), row("c", None)]
    syms = [row("sym:a", "/x/a.elf"), row("sym:b", "/x/b.elf", ticked=False), row("sym:c", None)]
    fl = build_file_list(progs, syms)
    assert [(d.path, d.enabled, d.offset) for d in fl.downloads] == [("/x/a.s3", True, 0), ("/x/b.s3", False, 0)]
    assert [(s.path, s.load) for s in fl.symbols] == [("/x/a.elf", True), ("/x/b.elf", False)]


def test_offset_is_written():
    fl = build_file_list([row("a", "/x/a.bin", offset=0x1000)], [])
    assert fl.downloads[0].offset == 0x1000


def test_block_reasons_in_order():
    assert block_reason([], []) == "Tick at least one program file."
    assert block_reason([row("a", "/x/a.s3", ticked=False)], []) == "Tick at least one program file."
    bad = row("a", "/x/a.s3", state=State.FAILED, problem="boom")
    assert block_reason([bad], []) == "A: boom"
    assert block_reason([row("a", None, state=State.WAITING)], []) == "A: not ready"
    binr = row("a", "/x/a.BIN", offset=None)
    assert block_reason([binr], []) == "A: a .bin file needs an offset."
    assert block_reason([row("a", "/x/a.s3", offset=None)], []) == ""
    with pytest.raises(MappingError, match="Tick at least"):
        build_file_list([], [])


def test_mark_missing_after_delete(tmp_path):
    f = tmp_path / "a.s3"
    f.write_text("x")
    r = row("a", f)
    mark_missing([r, row("b", None)])
    assert r.state is State.READY
    f.unlink()
    mark_missing([r])
    assert r.state is State.MISSING and r.problem == f"File not found: {f}"


def test_offset_changed_and_tickable():
    assert row("a", "/a", offset=0x1000, default_offset=0).offset_changed
    assert not row("a", "/a", offset=0, default_offset=0).offset_changed
    assert not row("a", "/a", offset=0x1000, default_offset=None).offset_changed
    assert row("a", "/a", offset=None, default_offset=0).offset_changed
    assert not row("a", None, state=State.NOT_SET).tickable
    assert row("a", None, state=State.LOADING).tickable


def test_find_files_ignores_marker(tmp_path):
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "a.s3").write_text("x")
    (tmp_path / ".complete").write_text("")
    assert find_files(tmp_path, "**/*.s3") == [tmp_path / "sub" / "a.s3"]
    assert tmp_path / ".complete" not in find_files(tmp_path, "**/*")
