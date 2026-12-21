"""Read the winIDEA workspace file (.xjrf) for what the option API cannot list: the fields of a symbol file.

Parsed the way spike 21 did (docs/winidea_api_notes.md, Round 23). Plain standard library, read only.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

LIST_ITEM = re.compile(r"^__\.(\d+)$")
# Round 23: the nested lists of a symbol file, empty in every row. An empty one is a childless element in the
# XML, which `leaves` cannot tell from a scalar, so they are named here and never reported as fields.
NESTED_LISTS = ("PreProcessor.ExplicitFiles", "Association.Associations")


def _is_nested_list(key: str) -> bool:
    return "[" in key or any(key == name or key.startswith((name + ".", name + "[")) for name in NESTED_LISTS)


def leaves(element: ET.Element, prefix: str = ""):
    """Yield (relative option path, text) for every leaf under element; list items become [n]."""
    for child in element:
        item = LIST_ITEM.match(child.tag)
        path = f"{prefix.rstrip('.')}[{item.group(1)}]." if item else f"{prefix}{child.tag}."
        if len(child):
            yield from leaves(child, path)
        else:
            yield path.rstrip("."), (child.text or "").strip()


def items(element: ET.Element) -> list[ET.Element]:
    """The list items (__.N children) of a list element, in order."""
    return [c for c in element if LIST_ITEM.match(c.tag)]


def ancestry(root: ET.Element, target: ET.Element) -> str:
    parents = {c: p for p in root.iter() for c in p}
    names, node = [], target
    while node is not None:
        names.append(node.tag)
        node = parents.get(node)
    return ".".join(reversed(names))


def symbol_fields(workspace_file: Path, app_index: int) -> tuple[str, ...]:
    """Every field the workspace stores for a symbol file of application `app_index`, in first-seen order.

    Keys of nested lists (with "[", or in NESTED_LISTS) are left out: they were empty in every row of Round 23. No symbol file
    list for that application gives (). OSError and ET.ParseError reach the caller.
    """
    root = ET.parse(workspace_file).getroot()
    application = re.compile(rf"(^|\.)Applications\.__\.{app_index}(\.|$)")
    for element in root.iter("SymbolFiles"):
        files = element.find("File")
        if files is None or not application.search(ancestry(root, element)):
            continue
        keys: dict[str, None] = {}
        for item in items(files):
            for key, _text in leaves(item):
                if not _is_nested_list(key):
                    keys.setdefault(key)
        return tuple(keys)
    return ()
