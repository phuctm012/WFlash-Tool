from pathlib import Path

import pytest

from wflash.core.errors import MappingError
from wflash.core.file_list import Row, State, block_reason, build_file_list, mark_missing
from wflash.core.file_matcher import find_files


def row(key, path, ticked=True, state=State.READY, **kw):
    return Row(key, key.upper(), Path(path) if path else None, ticked, state, **kw)


def test_order_kept_unticked_disabled_and_no_path_skipped():
    progs = [row("a", "/x/a.s3", offset=None), row("b", "/x/b.s3", ticked=False), row("c", None, ticked=False)]
    syms = [row("sym:a", "/x/a.elf"), row("sym:b", "/x/b.elf", ticked=False), row("sym:c", None, ticked=False)]
    fl = build_file_list(progs, syms)
    # str(Path): the separator is the platform's (a backslash on Windows), as winIDEA gets it
    assert [(d.path, d.enabled, d.offset) for d in fl.downloads] == [
        (str(Path("/x/a.s3")), True, 0), (str(Path("/x/b.s3")), False, 0)]
    assert [(s.path, s.load) for s in fl.symbols] == [(str(Path("/x/a.elf")), True), (str(Path("/x/b.elf")), False)]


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


def test_ticked_ready_program_without_path_blocks():
    r = row("a", None)
    assert block_reason([r], []) == "A: no file chosen."
    with pytest.raises(MappingError, match="no file chosen"):
        build_file_list([r], [])


def test_ticked_symbol_rows_block():
    ok = row("a", "/x/a.s3")
    assert block_reason([ok], [row("sym:a", "/x/a.elf", state=State.MISSING, problem="File not found: /x/a.elf")]) == (
        "SYM:A: File not found: /x/a.elf"
    )
    assert block_reason([ok], [row("sym:a", "/x/a.elf", state=State.FAILED)]) == "SYM:A: not ready"
    assert block_reason([ok], [row("sym:a", None)]) == "SYM:A: no file chosen."
    assert block_reason([ok], [row("sym:a", None, ticked=False)]) == ""
    with pytest.raises(MappingError):
        build_file_list([ok], [row("sym:a", None)])


def test_block_order_not_ready_before_no_file_programs_before_symbols():
    assert block_reason([row("a", None, state=State.FAILED, problem="boom")], []) == "A: boom"
    assert block_reason([row("a", None), row("b", "/x/b.s3", state=State.FAILED)], []) == "A: no file chosen."
    assert block_reason([row("a", "/x/a.s3", offset=None)], [row("s", None)]) == "S: no file chosen."
    assert block_reason([row("a", None)], [row("s", "/x/s.elf", state=State.FAILED)]) == "A: no file chosen."
    assert block_reason([row("a", "/x/a.bin", offset=None)], [row("s", None)]) == "S: no file chosen."
