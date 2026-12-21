"""Spike 20: thêm và xoá dòng Download Files (Winbond) và Symbol Files bằng API. KHÔNG flash.

Không tham số: CHỈ ĐỌC. In tài liệu của addDynamicOption / removeDynamicOption / getDynamicOptionSize /
getDynamicOptions / commitOptions, rồi liệt kê mọi dòng Download Files và Symbol Files với các trường của nó.

--add-remove: CHẠY TRÊN BẢN COPY CỦA WORKSPACE. Hỏi YES, rồi với mỗi danh sách:
  1. đếm số dòng và chụp lại các dòng đang có,
  2. addDynamicOption thêm một dòng, đọc các trường mặc định của dòng mới,
  3. TẮT tick dòng mới trước (Enabled / Load = false), rồi đặt Path = file giả trong results\\,
  4. đọc lại, rồi removeDynamicOption xoá đúng dòng đó (kiểm tra Path trước khi xoá),
  5. đếm lại và so các dòng cũ: phải y như lúc đầu.
Không gọi download, begin_program, umi.write/erase/flush hay getOptionJSON. Dòng mới luôn tắt tick,
nên kể cả khi xoá thất bại thì nó cũng không được nạp; xoá tay trong winIDEA nếu còn sót.
"""
import pathlib
import pydoc

from _common import OUT_DIR, Report, base_args, connect, try_call

DEVICE_ROOTS = ("/iOPEN/UMIConfig.Devices.Devices", "/iOPEN/Data.UMI.Devices.Devices")  # spike 19
APPS = "/IDE/System.Debug.Applications"
ROW_FIELDS = ("Path", "Enabled", "Offset", "Type", "Format", "FileFormat", "Size", "Options.Offset")
SYMBOL_FIELDS = ("Path", "Load", "Options.LoadSymbols", "Options.LoadCode", "Options.Offset", "Type")
METHODS = ("addDynamicOption", "removeDynamicOption", "getDynamicOptionSize", "getDynamicOptions", "commitOptions")


def read(ide, url):
    try:
        return ide.getOptionStr(url)
    except Exception as exc:  # noqa: BLE001 - a spike reports everything
        return f"<{type(exc).__name__}: {str(exc).splitlines()[-1] if str(exc) else ''}>"


def find_download_list(report, ide):
    for root in DEVICE_ROOTS:
        url = f"{root}[0].DownloadFiles"
        size = try_call(report, f"getDynamicOptionSize({url})", lambda u=url: ide.getDynamicOptionSize(u))
        if isinstance(size, int):
            return url
    return None


def dump_rows(report, ide, url, fields):
    size = ide.getDynamicOptionSize(url)
    rows = []
    for i in range(size):
        row = {f: read(ide, f"{url}[{i}].{f}") for f in fields}
        rows.append(row)
        report.line(f"[{i}] {row}")
    return rows


def symbol_lists(report, ide):
    lists = []
    try:
        apps = ide.getDynamicOptionSize(APPS)
    except Exception:  # noqa: BLE001
        report.exc("getDynamicOptionSize(Applications)")
        apps = 0
    report.line(f"Applications: {apps}")
    for a in range(apps):
        report.line(f"Applications[{a}].Name = {read(ide, f'{APPS}[{a}].Name')!r}")
        lists.append(f"{APPS}[{a}].SymbolFiles.File")
    return lists


def add_remove(report, ide, url, tick_field, dummy):
    report.section(f"add + remove on {url}")
    before = dump_rows(report, ide, url, ("Path", tick_field, "Offset"))
    n = len(before)
    added = try_call(report, f"addDynamicOption({url!r})", lambda: ide.addDynamicOption(url))
    size = try_call(report, "size after add", lambda: ide.getDynamicOptionSize(url))
    if not isinstance(size, int) or size != n + 1:
        report.line("!! size did not grow by one -> stop for this list (nothing else written)")
        return
    new = n if not isinstance(added, int) or added < 0 or added > n else added
    report.line(f"new row index (assumed): {new}")
    report.line(f"new row defaults: { {f: read(ide, f'{url}[{new}].{f}') for f in ROW_FIELDS + SYMBOL_FIELDS} }")
    old_rows_now = [{f: read(ide, f"{url}[{i}].{f}") for f in ("Path", tick_field, "Offset")}
                    for i in range(size) if i != new]
    report.line(f"old rows unchanged after add: {old_rows_now == before}")
    try_call(report, f"setOption [{new}].{tick_field} = false",
             lambda: ide.setOption(f"{url}[{new}].{tick_field}", "false"))
    try_call(report, f"setOption [{new}].Path = {dummy}", lambda: ide.setOption(f"{url}[{new}].Path", str(dummy)))
    report.line(f"new row now: Path={read(ide, f'{url}[{new}].Path')!r} {tick_field}={read(ide, f'{url}[{new}].{tick_field}')!r}"
                f" Offset={read(ide, f'{url}[{new}].Offset')!r}")
    if dummy.name not in read(ide, f"{url}[{new}].Path"):
        report.line("!! the row at the assumed index is not ours -> NOT removing anything; remove it by hand")
        return
    removed = False
    for label, call in ((f"removeDynamicOption({url}[{new}])", lambda: ide.removeDynamicOption(f"{url}[{new}]")),
                        (f"removeDynamicOption({url}, {new})", lambda: ide.removeDynamicOption(url, new))):
        try:
            report.line(f"{label} -> {call()!r}")
        except Exception:  # noqa: BLE001
            report.exc(label)
            continue
        removed = ide.getDynamicOptionSize(url) == n
        report.line(f"size after remove: {ide.getDynamicOptionSize(url)} (expected {n})")
        if removed:
            break
    after = dump_rows(report, ide, url, ("Path", tick_field, "Offset"))
    report.line(f"RESULT {url}: removed={removed} old rows identical={after == before}")


def main() -> None:
    parser = base_args(__doc__)
    parser.add_argument("--add-remove", action="store_true", help="thêm rồi xoá một dòng (chỉ trên bản copy workspace)")
    args = parser.parse_args()
    report = Report("20_add_remove_rows")
    try:
        ic, cmgr = connect(report, args.instance)
        ide = ic.CIDEController(cmgr)
        report.section("API docs")
        for name in METHODS:
            fn = getattr(ide, name, None)
            report.line(f"--- {name}")
            report.line(pydoc.render_doc(fn, renderer=pydoc.plaintext) if fn else "(missing)")
        report.section("workspace")
        try_call(report, "WORKSPACE_FILE_NAME", lambda: ide.getPath(ide.WORKSPACE_FILE_NAME))
        report.section("download rows")
        download = find_download_list(report, ide)
        if download:
            dump_rows(report, ide, download, ROW_FIELDS)
        report.section("symbol files")
        lists = symbol_lists(report, ide)
        for url in lists:
            report.line(f"-- {url}")
            try:
                dump_rows(report, ide, url, SYMBOL_FIELDS)
            except Exception:  # noqa: BLE001
                report.exc(url)
        if not args.add_remove:
            return
        report.section("add + remove")
        report.line("Chỉ chạy trên BẢN COPY của workspace. Không flash; dòng mới luôn tắt tick.")
        if input("Gõ YES để thêm rồi xoá một dòng ở Download Files và Symbol Files của Applications[0]: ") != "YES":
            report.line("not confirmed -> nothing written")
            return
        OUT_DIR.mkdir(exist_ok=True)
        s3 = pathlib.Path(OUT_DIR / "spike20_dummy.s3").resolve()
        elf = pathlib.Path(OUT_DIR / "spike20_dummy.elf").resolve()
        s3.write_text("S00F000068656C6C6F202020202000003C\n")
        elf.write_bytes(b"\x7fELF")
        if download:
            add_remove(report, ide, download, "Enabled", s3)
        if lists:
            add_remove(report, ide, lists[0], "Load", elf)
    except Exception:  # noqa: BLE001
        report.exc("fatal")
    finally:
        report.close()


if __name__ == "__main__":
    main()
