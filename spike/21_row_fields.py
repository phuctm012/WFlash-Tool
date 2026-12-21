"""Spike 21: mọi trường của từng dòng Download Files (Winbond) và Symbol Files. CHỈ ĐỌC, không flash.

Đọc file workspace (.xjrf) và liệt kê các trường mà workspace lưu cho mỗi dòng (winIDEA chỉ lưu những gì
khác mặc định), rồi đọc lại từng trường bằng getOptionStr. Mục tiêu: biết đổi chỗ hai dòng download thì
phải chép những trường nào, và dòng symbol của bạn khác dòng mặc định ở đâu.
Không ghi option nào, không dùng getOptionJSON. Chỉ dùng thư viện chuẩn.
"""
import re
import xml.etree.ElementTree as ET

from _common import Report, base_args, connect, try_call

DEVICE_ROOTS = ("/iOPEN/UMIConfig.Devices.Devices", "/iOPEN/Data.UMI.Devices.Devices")  # spike 19
APPS = "/IDE/System.Debug.Applications"
LIST_ITEM = re.compile(r"^__\.(\d+)$")


def leaves(element, prefix=""):
    """Yield (relative option path, text) for every leaf under element; list items become [n]."""
    for child in element:
        item = LIST_ITEM.match(child.tag)
        path = f"{prefix.rstrip('.')}[{item.group(1)}]." if item else f"{prefix}{child.tag}."
        if len(child):
            yield from leaves(child, path)
        else:
            yield path.rstrip("."), (child.text or "").strip()


def items(element):
    """The list items (__.N children) of a list element, in order."""
    return [c for c in element if LIST_ITEM.match(c.tag)]


def ancestry(root, target):
    parents = {c: p for p in root.iter() for c in p}
    names, node = [], target
    while node is not None:
        names.append(node.tag)
        node = parents.get(node)
    return ".".join(reversed(names))


def read(ide, url):
    try:
        return ide.getOptionStr(url)
    except Exception as exc:  # noqa: BLE001 - a spike reports everything
        text = str(exc)
        for line in text.splitlines():
            if "__StringOut__" in line:
                return f"<{line.split(':', 1)[1].strip()[:90]}>"
        return f"<{type(exc).__name__}>"


def dump_list(report, ide, root, element, url):
    report.line(f"XML: {ancestry(root, element)}  ->  {url}")
    keys = []
    for n, item in enumerate(items(element)):
        fields = list(leaves(item))
        report.line(f"  [{n}] XML fields: {len(fields)}")
        for key, text in fields:
            report.line(f"      {key} = {text!r}")
            if key not in keys:
                keys.append(key)
    if url is None:
        return
    report.line(f"  getOptionStr of every field seen in any row ({len(keys)}):")
    for n in range(len(items(element))):
        values = {k: read(ide, f"{url}[{n}].{k}") for k in keys}
        report.line(f"  [{n}] {values}")


def main() -> None:
    parser = base_args(__doc__)
    parser.add_argument("--workspace", help="Đường dẫn file .xjrf (mặc định: lấy từ winIDEA)")
    args = parser.parse_args()
    report = Report("21_row_fields")
    try:
        ic, cmgr = connect(report, args.instance)
        ide = ic.CIDEController(cmgr)
        workspace = args.workspace or ide.getPath(ic.CIDEController.WORKSPACE_FILE_NAME)
        report.line(f"workspace: {workspace}")
        root = ET.parse(workspace).getroot()

        device_url = None
        for candidate in DEVICE_ROOTS:
            size = try_call(report, f"getDynamicOptionSize({candidate}[0].DownloadFiles)",
                            lambda c=candidate: ide.getDynamicOptionSize(f"{c}[0].DownloadFiles"))
            if isinstance(size, int):
                device_url = f"{candidate}[0].DownloadFiles"
                break

        report.section("DownloadFiles lists in the workspace XML")
        for element in root.iter("DownloadFiles"):
            path = ancestry(root, element)
            # Only the device list WFlash edits is read back; others are listed for reference.
            url = device_url if ("UMIConfig" in path or "UMI" in path) and "Devices" in path else None
            dump_list(report, ide, root, element, url)

        report.section("SymbolFiles lists in the workspace XML")
        apps = try_call(report, "getDynamicOptionSize(Applications)", lambda: ide.getDynamicOptionSize(APPS))
        names = [read(ide, f"{APPS}[{a}].Name") for a in range(apps if isinstance(apps, int) else 0)]
        report.line(f"applications: {names}")
        for element in root.iter("SymbolFiles"):
            files = element.find("File")
            if files is None:
                continue
            path = ancestry(root, element)
            url = None
            match = re.search(r"Applications\.__\.(\d+)", path)
            if match:
                url = f"{APPS}[{match.group(1)}].SymbolFiles.File"
            dump_list(report, ide, root, files, url)
    except Exception:  # noqa: BLE001
        report.exc("fatal")
    finally:
        report.close()


if __name__ == "__main__":
    main()
