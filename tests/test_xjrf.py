import xml.etree.ElementTree as ET

import pytest

from wflash.core.xjrf import symbol_fields

XML = """<?xml version="1.0"?>
<Workspace><IDE><System><Debug><Applications>
  <__.0><Name>App_M7</Name><SymbolFiles><File>
    <__.0><Path>a.elf</Path><Load>true</Load>
      <Options><Elf><LoadCodeFrom>Program Headers - Virtual</LoadCodeFrom></Elf></Options>
      <Association><Associations><__.0><Name>x</Name></__.0></Associations></Association>
    </__.0>
    <__.1><Path>b.elf</Path><Area>Code</Area><Load>false</Load></__.1>
  </File></SymbolFiles></__.0>
  <__.1><Name>App_BBE</Name><SymbolFiles><File>
    <__.0><Path>c.elf</Path><TargetDir>T</TargetDir></__.0>
  </File></SymbolFiles></__.1>
  <__.2><Name>App_Empty</Name></__.2>
</Applications></Debug></System></IDE></Workspace>
"""


@pytest.fixture
def workspace(tmp_path):
    path = tmp_path / "ws.xjrf"
    path.write_text(XML, encoding="utf-8")
    return path


def test_fields_are_the_union_over_the_rows_in_first_seen_order_without_nested_lists(workspace):
    assert symbol_fields(workspace, 0) == ("Path", "Load", "Options.Elf.LoadCodeFrom", "Area")


def test_fields_of_another_application(workspace):
    assert symbol_fields(workspace, 1) == ("Path", "TargetDir")


def test_an_application_without_symbol_files_has_no_fields(workspace):
    assert symbol_fields(workspace, 2) == ()
    assert symbol_fields(workspace, 7) == ()


def test_errors_reach_the_caller(tmp_path):
    with pytest.raises(OSError):
        symbol_fields(tmp_path / "missing.xjrf", 0)
    broken = tmp_path / "broken.xjrf"
    broken.write_text("<a><b></a>", encoding="utf-8")
    with pytest.raises(ET.ParseError):
        symbol_fields(broken, 0)


def test_empty_nested_lists_are_not_fields(tmp_path):
    path = tmp_path / "ws.xjrf"
    path.write_text("""<?xml version="1.0"?>
<Workspace><Applications><__.0><Name>App_M7</Name><SymbolFiles><File>
  <__.0><Path>a.elf</Path><PreProcessor><ExplicitFiles/><Mode>None</Mode></PreProcessor>
    <Association><Associations></Associations></Association></__.0>
</File></SymbolFiles></__.0></Applications></Workspace>
""", encoding="utf-8")
    assert symbol_fields(path, 0) == ("Path", "PreProcessor.Mode")
