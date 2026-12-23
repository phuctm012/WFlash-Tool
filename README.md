# WFlash Tool

Tool desktop (Python + PySide6) để flash ECU **NXP SAF85xx** qua **winIDEA 9.21** (`isystem.connect`):
mỗi part (FFI, CAL, BM, FBL, HPS hoặc file local) chọn nguồn riêng (commit đang checkout, job GitLab chọn tay hoặc file trên máy), ghi danh sách file vào workspace winIDEA đang mở, download vào external flash Winbond, reset + halt.

> Trạng thái: luồng "mỗi part một dòng" (Phase 5.0 trong `docs/walkthrough.md`) mới chạy trên macOS với fake adapter; **chưa chạy trên ECU**. Việc ghi/xoá/thêm dòng trong danh sách file của winIDEA, nạp một dòng thêm bằng API và workspace `Data.UMI` là những điều chưa được quan sát (`docs/winidea_api_notes.md`). Các bước thử trên Windows và cách gửi kết quả: `docs/windows_test_guide.md`, mục "Vòng 24". Luồng cũ (chỉ đổi path) đã đạt trên ECU tới Vòng 23.

## Chạy từ source

macOS (dev, fake adapter) — venv nằm **ngoài** OneDrive:

    python3 -m venv ~/.venvs/wflash          # Python 3.11 trở lên
    ~/.venvs/wflash/bin/pip install -e ".[dev]"
    ~/.venvs/wflash/bin/python -m wflash --adapter fake

Windows với conda (Miniforge), cách khuyến nghị: xem `docs/windows_test_guide.md` Phần 0 (`conda create -n wflash python=3.12`, `conda activate wflash`, `python -m pip install -e ".[dev]"`; chọn version Python khớp wheel `isystem.connect`). `scripts\build_windows.bat` dùng env conda đang active.

Windows với venv (Python cùng bitness với winIDEA, thường là 64-bit):

    py -3 -m venv %USERPROFILE%\.venvs\wflash
    %USERPROFILE%\.venvs\wflash\Scripts\python -m pip install -e ".[dev]"
    %USERPROFILE%\.venvs\wflash\Scripts\python -m wflash            (mặc định --adapter real)
    %USERPROFILE%\.venvs\wflash\Scripts\python -m wflash --adapter fake

> **Lưu ý khi flash thật:** chỉ mở một winIDEA, với đúng workspace đã chọn; nếu khác, tool báo lỗi và không flash. Tùy chọn mass erase theo cấu hình workspace. Cancel bị khóa từ lúc bắt đầu lập trình (khoảng 100 s), vì dừng giữa lúc xóa có thể để lại ECU trống. Không có winIDEA thì dùng `--adapter fake`.

`isystem.connect` **không** cài từ PyPI: cài từ thư mục cài đặt winIDEA 9.21 (xem `spike/README.md`) để version khớp với winIDEA.

Cũng có thể chạy bằng file `main.py` ở thư mục gốc repo (cùng app, cùng tham số; chạy được cả khi đứng ở thư mục khác):

    ~/.venvs/wflash/bin/python main.py --adapter fake                          (macOS)
    %USERPROFILE%\.venvs\wflash\Scripts\python main.py --adapter fake          (Windows)

Tham số: `--adapter real|fake`, `--verbose` (không cần nữa: lời gọi winIDEA luôn được ghi vào log file), `--smoke` (mở rồi tự đóng sau 1,5 s, để kiểm tra khởi động).

Fake adapter giả lập lỗi qua biến môi trường `WFLASH_FAKE_FAIL` (nối bằng dấu phẩy):
`list_instances` (không có instance), `connect`, `connection_lost`, `read_programs`, `read_applications`,
`write_list` (ghi danh sách file lỗi giữa chừng), `add_item`, `remove_item`, `readback` (đọc lại thấy khác), `download` (lỗi ở 50%), `reset`, `verify` (so mẫu flash lỗi), `no_cancel` (download không hủy được, giống adapter thật).
`WFLASH_FAKE_DOWNLOAD_S=10` đổi thời gian download giả lập.

## Cấu hình

Mọi cài đặt nằm ở tab **Setting** (không còn popup Preferences) và được lưu ngay khi rời ô:

1. **General**: profile luôn lấy từ thư mục `profiles` đi kèm app (hiện chỉ có `suz05.yaml`). Dòng chọn **Profile** (và **Reload**) chỉ hiện khi có từ hai profile trở lên. **Download folder** (để trống = mặc định `%LOCALAPPDATA%\WFlash\cache`; app giữ 10 bản tải gần nhất).
2. **GitLab connection**: **GitLab URL** gồm cả group (ví dụ `https://gitlab.hella.com/alm/projects_group/e-ad_group/e-ad_radar_cust_suz05_group`; profile có thể cho sẵn URL này) và **Access token** (scope `read_api`, lưu trong Windows Credential Manager / keychain theo host, không bao giờ ghi ra file). Chứng chỉ HTTPS luôn được kiểm tra theo kho chứng chỉ của Windows (thư viện `truststore`), nên chứng chỉ nội bộ mà IT đã cài vào Windows dùng được ngay.
3. **winIDEA**: instance (**Refresh**, hoặc F5) và **After flash**: Reset target, Run after reset, Verify samples.
4. **Profile** (`profiles/*.yaml`): danh sách `parts` có thứ tự (FFI, CAL, BM, FBL, HPS). Mỗi part có project GitLab (tên ngắn thì được ghép với group trong GitLab URL), job (hoặc `job_from` lấy tên job từ build variant), pattern file flash (`program`), offset mặc định và pattern file `.elf` (`symbol`); CAL không có project, file `.sre` lấy cạnh `.xjrf`. `builds` là các build variant của FFI. WFlash không còn tìm dòng theo tên: nó ghi cả danh sách Download Files của Winbond và Symbol Files của `App_M7` theo vị trí. Xem `profiles/suz05.yaml`.

Mở lại app thì mọi thứ của phiên trước được khôi phục: profile, nguồn, repo, job chọn tay, file local, offset và dấu tick của từng part, After flash, kích thước cửa sổ, tab đang mở. Firmware theo commit được tải lại (hoặc lấy từ cache); app **không bao giờ tự flash**.

## Giao diện

- Một cửa sổ duy nhất. Phần đầu: nút **Flash** lớn (khi đang flash, chính nút đó thành **Cancel** màu đỏ), nút **Load to winIDEA**, thanh tiến trình, nhãn `phần trăm | ETA | Speed` và `Step: …` (kèm "not loaded into winIDEA yet" khi bảng khác những gì WFlash ghi lần cuối). Thanh này cũng hiện tiến trình tải artifact và checkout; xong thì kết quả flash trước đó hiện lại.
- Thanh menu: **File** (Export debug bundle Ctrl+E, Open flash history, Open log folder, Open download folder, Exit Ctrl+Q), **View** (Dark mode, Flash/Setting Ctrl+1/2), **Tools** (Test GitLab connection, Check winIDEA cores — chỉ đọc, **Restore winIDEA files…**, Power-cycle ECU, Connect/Disconnect JTAG, Refresh winIDEA instances F5), **Help** (User Guide F1 — hướng dẫn HTML tiếng Anh, About WFlash).
- Hai tab, phần đầu và tab Information dùng chung:
  - **Flash**: bảng **Program Files** (FFI, CAL, BM, FBL, HPS cố định, rồi file local thêm bằng **+ Add local file…**, bỏ bằng **Remove**) và bảng **Symbol Files (App_M7)** (ELF của từng part, theo dòng program của part). Cột: tick · Part · Source · File (tên file, cắt ở giữa nếu dài; rê chuột xem đường dẫn; nền xanh lá = sẵn sàng, vàng = đang tải hoặc chờ pipeline, có %, xám nhạt = Not set, đỏ = có vấn đề) · Build (commit ngắn, ✓ hoặc ✗; ngoài hai dấu này mọi trạng thái đều ghi bằng chữ) · Offset (sửa được; màu cam khi khác mặc định, nhấp đúp để reset) · **Choose…**. Part chưa có nguồn là "Not set" và không tick được.
  - **Setting**: xem mục Cấu hình.
- Thanh trạng thái hiện version và tác giả. Theme **Teal** sáng (mặc định) hoặc tối (View → Dark mode). Speed/ETA chỉ là **ước lượng**: winIDEA chỉ báo phần trăm, còn số byte lấy từ tổng kích thước các file đang tick.
- Khi cửa sổ không được chọn: flash xong (Done/Failed/Cancelled) hoặc firmware đã sẵn sàng sau khi chờ pipeline thì app hiện thông báo khay hệ thống và nháy nút trên taskbar.

## Quy trình

1. Mỗi part bấm **Choose…** và chọn nguồn:
   - **From checked-out commit**: Repository (Browse…), commit đang đứng, Pipeline và job, rồi ngay trong trang: Branch, Fetch, bảng commit và nút **Checkout** (chạy ngay; không còn popup Checkout riêng). App tự tìm pipeline của đúng commit, tải job vào cache `cache/<branch>/<commit>_<build>/…`. Pipeline còn đang chạy (created, pending, running…) thì app chờ, hỏi lại mỗi 30 giây, tối đa 60 phút, và không tải trong lúc đang flash. Job `manual`, `skipped`, `failed` thì báo một lần, không tự thử lại cho tới khi bấm Reload. FFI có thêm **Build variant** (job FFI và ELF của App theo variant; trang Local không có).
   - **Manual**: chọn project, rồi tìm theo **Branch / tag** (bảng job thành công) hoặc theo **Commit** (gõ hash ngắn hoặc đầy đủ, **Find**: app đổi ra hash đầy đủ và liệt kê job thành công của đúng commit đó). Lựa chọn được nhớ qua lần mở app sau.
   - **Local**: file trên máy (offset sửa trên dòng, không sửa trong popup). CAL chỉ có **Workspace** (file `*_CAL_T008_*.sre` cạnh `.xjrf`) và **Local**.
   - Checkout: app **từ chối** khi repo có thay đổi chưa commit, và không bao giờ stash, reset hay force. **Fetch** chỉ chạy `git fetch --prune`. Muốn lấy commit mới nhất của branch đang dùng: bấm **Fetch**, chọn `origin/<branch>` và commit trên cùng (nút đổi thành **Pull changes**). Branch local được fast-forward (`merge --ff-only`); nếu đã phân nhánh thì app từ chối và không di chuyển gì.
2. Tick các dòng muốn flash, kiểm tra offset. Lần đầu mở một workspace, tick lấy theo winIDEA.
3. **Load to winIDEA** ghi danh sách file vào winIDEA và dừng (không flash). **Flash** làm đúng như vậy rồi nạp. WFlash ghi đè cả danh sách Download Files của Winbond và Symbol Files của `App_M7` cho khớp bảng: ghi đè dòng, thêm dòng ở cuối (tick trước, path sau), xoá dòng thừa từ index cao xuống thấp; không đụng device, verify, mass erase hay symbol của `App_BBE`/`App_A53`. Sau khi ghi, đọc lại và so với bảng; khác thì dừng, không flash. Trước khi ghi gì, kiểm tra: có ít nhất một dòng tick, file của dòng tick có tồn tại, `.bin` có offset, không part nào đang tải, chờ pipeline hay lỗi (ô File vàng hoặc đỏ).
4. **Không có rollback.** Lỗi hoặc Cancel sau khi đã ghi thì winIDEA giữ danh sách WFlash đã ghi; thông báo nói rõ và nêu cách khôi phục: sửa nguyên nhân rồi Flash lại, Debug → Download bấm tay, hoặc **Tools → Restore winIDEA files…**. Trước lần ghi đầu tiên của mỗi lần Load/Flash, nếu danh sách trong winIDEA khác lần ghi trước của WFlash, app lưu bản sao (JSON) vào `<thư mục tải>\winidea_backups` (giữ 20 bản mới nhất); Restore chọn một bản và ghi lại, không nạp gì. Restore từ chối bản không có workspace và cảnh báo khi lỗi giữa chừng (danh sách winIDEA có thể lẫn cũ và mới).
5. Đóng cửa sổ khi đang flash: tool hỏi xác nhận, hủy flash rồi mới đóng; winIDEA giữ danh sách đã ghi.
6. Mỗi lần flash ghi một dòng vào `%LOCALAPPDATA%\WFlash\flash_history.csv` (thời gian, profile, firmware từng phần, số lần reset/thử, thời gian lập trình, kết quả; giữ 5000 dòng). Mở bằng File → Open flash history; file cũng nằm trong debug bundle.

## Log và gửi lỗi

- Tab **Information** ở dưới cửa sổ: hiện INFO, WARNING, ERROR (màu theo level và theo theme), không có bộ lọc level; DEBUG chỉ ghi vào log file và debug bundle. Copy chép đúng các dòng đang hiện, Clear xóa khung. Mọi lời gọi winIDEA luôn được ghi vào log file (không còn tùy chọn Verbose).
- Log file: `%LOCALAPPDATA%\WFlash\logs\` (Windows), `~/Library/Logs/WFlash/` (macOS), giữ 20 file gần nhất.
- **File → Export debug bundle** (Ctrl+E): tạo `wflash_debug_<thời gian>.zip` gồm log, môi trường, profile, các dòng của bảng, nguồn firmware (`source.json`), danh sách file của winIDEA trước/sau khi ghi, flash history và traceback. Token đã được che (`***`). Không xuất được trong lúc đang flash.

## Phát triển

- Layout GUI nằm trong các file Qt Designer `wflash/gui/main_window.ui`, `wflash/gui/source_dialog.ui`. Sau khi sửa `.ui`:

      ~/.venvs/wflash/bin/pyside6-uic wflash/gui/main_window.ui -o wflash/gui/ui_main_window.py
      ~/.venvs/wflash/bin/pyside6-uic wflash/gui/source_dialog.ui -o wflash/gui/ui_source_dialog.py

  Không sửa tay `ui_*.py`.
- Theme: `wflash/resources/style.qss` (sáng) và `style_dark.qss` (tối) dùng đúng các màu trong `wflash/gui/theme.py` (`THEMES`); sửa màu thì sửa cả ba.
- Test:

      ~/.venvs/wflash/bin/pytest -q
      ~/.venvs/wflash/bin/pytest -k thread -v        # vòng đời worker — không bao giờ bỏ qua
      ~/.venvs/wflash/bin/pytest -k "not gui" -q     # chỉ core
      ~/.venvs/wflash/bin/python tools/stress_test.py   # stress test headless, in STRESS_RESULT=PASS/FAIL
      ~/.venvs/wflash/bin/python tools/stress_test.py --section fuzz --seed 7   # chạy lại một chuỗi thao tác ngẫu nhiên

## Build .exe (Windows)

    scripts\build_windows.bat

Script chạy toàn bộ test, `-k thread`, stress test rồi PyInstaller. Kết quả: `dist\WFlash\WFlash.exe` (copy cả thư mục `dist\WFlash`; thư mục `wflash\resources` chứa theme và icon đã được gói kèm). `WFlash.exe` mang icon `wflash\resources\icons\wflash_chip_teal.ico`; khi chạy, mọi cửa sổ dùng icon đó (bản `.svg` cho kích thước lớn).
