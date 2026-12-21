# WFlash — Mỗi part một dòng, chọn nguồn từng part, WFlash quản lý danh sách file của winIDEA — Design Spec

- Ngày: 2026-12-21
- Trạng thái: đã cài đặt và kiểm tra trên macOS với fake adapter (walkthrough Phase 5.0, nhánh `feat/part-rows`); chưa chạy trên phần cứng, chờ Vòng 24 (`docs/windows_test_guide.md`)
- Mockup: https://claude.ai/artifact/QEPKXTap9Ar3hosime1XjW, artboard 19 (tab Flash) và 20 (popup Choose…). Artboard 17–18 là bản trước, đã bị thay.
- Bằng chứng API: `docs/winidea_api_notes.md` Round 22 (spike 20: thêm/xoá dòng) và Round 23 (spike 21: mọi trường của một dòng)
- Spec trước: `2026-11-09-wflash-gitlab-tab-design.md` (tab GitLab, sẽ bị bỏ), `2026-11-07-wflash-developer-debug-design.md`

## 1. Mục tiêu

1. Bảng **Program Files** trên tab Flash là danh sách cố định theo part: **FFI, CAL, BM, FBL, HPS**, rồi tới các file local người dùng thêm.
2. Mỗi part tự chọn nguồn: **From checked-out commit**, **Manual** (chọn job trên GitLab theo branch/tag hoặc theo commit hash) hoặc **Local** (file trên máy). CAL: **Next to workspace** hoặc **Local**.
3. Dấu tick quyết định file nào được flash. **Bỏ Advanced Debug** và **bỏ tab GitLab**.
4. Nút **Load to winIDEA**: ghi bảng vào winIDEA mà không flash.
5. WFlash **ghi đè cả danh sách Download Files của Winbond** cho khớp với bảng: thêm, xoá, sắp xếp dòng.
6. Thêm part **HPS** (project GitLab riêng).

### Thay đổi so với spec gốc và CLAUDE.md (quyết định của user, 2026-12-21)

| Quy tắc cũ | Mới |
|---|---|
| Approach A: chỉ đổi path, không bao giờ tạo hay xoá entry | WFlash tạo, xoá và sắp xếp dòng Download Files của Winbond, và Symbol Files của App_M7 |
| Rollback path khi flash lỗi | **Không rollback.** winIDEA giữ các file đã chọn trong WFlash |
| Không chọn file local (non-goal §1) | Chọn được file local cho từng part và thêm file local tuỳ ý |
| Tab GitLab, Advanced Debug | Bỏ; nguồn chọn trong popup của từng dòng, tick thay Advanced Debug |

Phần lập trình **không đổi**: `RealWinIDEAAdapter.download` (kiểm tra core, power cycle, thử lại, `begin_program`, đọc lại sau khi nạp) giữ nguyên như đã đạt ở Vòng 17–19.

### Ngoài phạm vi

- Đổi device, mass erase, verify hay bất kỳ option nào của flash device ngoài danh sách file.
- Symbol Files của App_BBE và App_A53: không đụng tới.
- Tự bấm Flash, tự chạy job trên GitLab, tự stash/reset repo (như trước).

## 2. Quyết định của user

| Chủ đề | Quyết định |
|---|---|
| Thứ tự Program Files | FFI, CAL, BM, FBL, HPS, rồi file local |
| Đổi thứ tự | Không có (user, 2026-12-21): thứ tự các part cố định, dòng local theo thứ tự được thêm |
| Nút trên mỗi dòng | **Choose…** (mở popup nguồn) |
| Nguồn | From checked-out commit / Manual / Local; CAL: Next to workspace / Local |
| Dòng winIDEA không có trong bảng | **Xoá** khi Load hoặc Flash (ghi đè cả list) |
| Flash lỗi | Không rollback |
| Symbol Files | Tự theo dòng program của part (cùng commit hoặc job); thêm được file local |
| Hiển thị file | Chỉ tên file; đường dẫn đầy đủ khi rê chuột |
| Cột Build | Commit ngắn + ✓ / ⏳ / ⬇ / ✗; branch, job, trạng thái khi rê chuột |
| HPS | Project `SUZ05_HPS_Production_Security-Impl` (cùng group GitLab), job `build_release` dùng chung cho mọi build variant, file `out/bin/Radar_Platform_Gen7_Hps_SUZ05.cara` offset mặc định `0x682000`, ELF `out/bin/Radar_Platform_Gen7_Hps.elf` |
| CAL | Mặc định file `.sre` cạnh workspace; đổi được sang Local |

## 3. Giao diện

### 3.1 Tab Flash (artboard 19)

- Thanh tab: **Flash | Setting**.
- Đầu trang: **Flash**, **Load to winIDEA**, thanh tiến trình, dòng Step. Dòng Step ghi thêm "not loaded into winIDEA yet" khi bảng khác những gì WFlash ghi lần cuối.
- **Program Files**: cột tick · Part · Source · File · Build · Offset · Choose…. Nút **+ Add local file…**, **Remove** (chỉ dòng local). Không có nút đổi thứ tự.
  - Part chưa có nguồn: "Not set", tick tắt và khoá.
  - Offset sửa được trên mọi dòng, mặc định lấy từ profile. Ô offset **màu cam** khi khác mặc định của profile (`.s3`/`.sre`/`.elf` đã mang địa chỉ, winIDEA cộng offset vào); nhấp đúp hoặc chuột phải → *Reset to default* đưa về mặc định (user, 2026-12-21). Dòng `.bin` đang tick mà offset trống thì chặn Load/Flash.
  - File local không còn (bị xoá hoặc di chuyển) hiện **✗ not found** ở cột Build, kiểm tra lúc mở app, khi quay lại cửa sổ và trước Load/Flash; dòng đang tick như vậy chặn Load/Flash (user, 2026-12-21).
- **Symbol Files (App_M7)**: cột tick · Part · Follows · File · Build. App, BM, FBL, HPS theo dòng program của part; part dùng Local thì symbol của nó là "—" (người dùng thêm ELF local nếu cần). Nút **+ Add local file…**, **Remove**.
- Bảng nạp sẵn: các part theo nguồn đã lưu. Ở lần mở đầu tiên với một workspace, tick lấy theo winIDEA (dòng nào khớp tên file của part đang tick thì tick).

### 3.2 Popup Choose… (artboard 20)

Nút gạt 3 lựa chọn rộng bằng nhau, chữ trên một dòng (popup rộng ra nếu cần), nội dung đổi theo lựa chọn. Popup không có dòng ghi chú giải thích (user, 2026-12-21); cách hoạt động nằm trong user guide.

- **From checked-out commit**: Repository (Browse…), Branch (Checkout…), Commit, Pipeline (trạng thái; WFlash tự chờ, như `POLL_S` = 30 s, tối đa 60 phút), Job. Với **FFI**, có thêm ô **Build variant** (stingray_3p5mb_no_HTSM…), chuyển từ tab GitLab sang; App ELF theo variant này. BM dùng một job `build` cho mọi variant; variant strx đã bỏ (user, 2026-12-21).
- **Manual**: Project, **Find by: Branch / tag | Commit**, bảng job thành công (Job · Commit · Finished). Job chọn được giữ qua các lần mở app.
  - *Branch / tag*: chọn ref, bảng liệt kê job của các pipeline trên ref đó (như Choose Job hiện nay).
  - *Commit* (user, 2026-12-21): gõ hash ngắn hoặc đầy đủ, bấm **Find**. WFlash đổi hash ngắn ra hash đầy đủ (`GET /projects/:id/repository/commits/:sha`), hiện commit (tiêu đề, branch), rồi liệt kê job thành công của pipeline của **đúng commit đó** (`firmware_fetch.find_build_jobs`, như From checked-out commit). Pipeline còn chạy thì chờ như From checked-out commit (⏳, `POLL_S`, tối đa 60 phút). Hash không có, không đủ để xác định một commit, hoặc commit không có pipeline: báo lỗi có hint, không đổi nguồn đang có.
  - Với FFI, job lấy theo build variant như From checked-out commit; App ELF cùng commit.
- **Local**: File (Browse…). Popup không có offset: offset chỉ sửa trên dòng ở tab Flash (user, 2026-12-21) và giữ nguyên khi đổi nguồn.
- CAL chỉ có **Next to workspace** và **Local**.

Mọi hành vi của "From checked-out commit" hiện nay giữ nguyên (tự nạp sau Checkout, Reload, quay lại cửa sổ; không bao giờ trong lúc flash; lỗi không tự thử lại cho tới khi commit, kết nối hoặc Reload đổi).

### 3.3 Setting

Giữ nguyên: General, GitLab connection, winIDEA, Bench power and JTAG. Đường dẫn repo của từng part chuyển vào popup Choose….

### 3.4 Tools

Thêm **Tools → Restore winIDEA files…**: chọn một bản sao lưu (mục 4.3) và ghi lại danh sách đó vào winIDEA, không flash.

## 4. Ghi vào winIDEA

### 4.1 Bảng đích

Từ bảng của WFlash, lập danh sách đích (không cần winIDEA):

- **Winbond**: mỗi dòng program có file, theo thứ tự trên bảng → `(Path, Enabled, Offset)`; `OffsetSub = '0x0'`, `Partition = '0'`, `Type = 'Auto'` như mọi dòng đã thấy. Dòng không có file thì không ghi.
- **App_M7 Symbol Files**: mỗi dòng symbol có file → `(Path, Load)`.

Kiểm tra trước khi ghi gì: có ít nhất một dòng program được tick; mọi dòng đang tick có file tồn tại; mọi `.bin` đang tick có offset; part đang tick không ở trạng thái ⏳/⬇/✗. Sai thì báo lỗi, không ghi gì.

### 4.2 Cách ghi (Load to winIDEA, và bước đầu của Flash)

Ghi theo vị trí, không đổi chỗ từng cặp:

1. Đọc danh sách hiện tại (6 trường mỗi dòng Winbond, 69 trường mỗi file App_M7) và **lưu bản sao** (4.3).
2. Winbond: dòng `i < min(n, m)` được ghi đè 6 trường; nếu cần thêm dòng thì `addDynamicOption(url)` ở cuối, **đặt `Enabled` trước rồi mới `Path`**; nếu thừa dòng thì `removeDynamicOption(url, i)` **từ index cao xuống thấp**. Không bao giờ truyền index âm (`-1` xoá cả list).
3. App_M7 Symbol Files: như trên với `Path` và `Load`. Dòng thêm mới chép 67 trường còn lại (tuỳ chọn ELF, `LoadCodeFrom`…) từ **file đầu tiên của App_M7 trong bản sao**, vì mặc định của winIDEA có thể khác (Round 23: App_M7 dùng `Program Headers - Virtual`). App_M7 chưa có file nào thì dùng mặc định và ghi cảnh báo vào log.
4. Đọc lại toàn bộ và so với bảng đích. Khác thì báo lỗi và **không flash**.

Không gọi `commitOptions`, `getOptionJSON`, `umi.write/erase/flush`.

### 4.3 Bản sao lưu

Trước lần ghi đầu tiên của mỗi lần Load/Flash, nếu danh sách winIDEA khác lần ghi trước của WFlash: lưu JSON (workspace, thời điểm, mọi trường của mọi dòng Winbond và App_M7) vào `<thư mục tải>/winidea_backups/`, giữ 20 bản mới nhất. Debug bundle vẫn chụp danh sách trước và sau như hiện nay.

### 4.4 Flash

Flash = 4.1 + 4.2, rồi `download()` như hiện nay. Lỗi ở bất kỳ bước nào: **không trả lại** danh sách cũ. Thông báo lỗi ghi rõ winIDEA đang giữ các file mới, và cách khôi phục: sửa nguyên nhân rồi Flash lại, hoặc Debug → Download, hoặc Tools → Restore winIDEA files….

## 5. Profile

`profiles/suz05.yaml` đổi sang danh sách part có thứ tự:

```yaml
parts:
  - {role: ffi, project: SUZ05_APP_Application_Software-Impl, job_from: build.ffi_job, program: "**/RAD_SUZ05_FFI.s3", offset: 0x0,
     symbol: {job_from: build.elf_job, pattern: "**/Radar_SUZ05_Gen7.elf"}}
  - {role: cal, program: "*_CAL_T008_*.sre", offset: 0x0}
  - {role: bm,  project: <như hiện nay>, job_from: build.bm_job, program: "out/bin/FBL_M7_LIP_RfeClock_Image.bin", offset: 0x0,
     symbol: {pattern: "out/bin/Radar_SUZ05_Gen7_BM.elf"}}
  - {role: fbl, project: <như hiện nay>, job: <như hiện nay>, program: "out/bin/Radar_SUZ05_Gen7_FBL.bin", offset: 0xF1000,
     symbol: {pattern: "out/bin/Radar_SUZ05_Gen7_FBL.elf"}}
  - {role: hps, project: SUZ05_HPS_Production_Security-Impl, job: build_release,
     program: "out/bin/Radar_Platform_Gen7_Hps_SUZ05.cara", offset: 0x682000,
     symbol: {pattern: "out/bin/Radar_Platform_Gen7_Hps.elf"}}
builds: <variant → ffi_job, elf_job; 3 variant stingray, bm_job = build>
```

Tên khoá cụ thể chốt trong plan. `winidea_entry` / `winidea_app` không còn cần: WFlash không tìm dòng theo tên nữa.

Setting lưu theo `"<profile>#<part>"` như hiện nay: nguồn, repo, job Manual, file Local, offset, tick; thêm danh sách file local (program và symbol) theo profile.

## 6. Lỗi và an toàn

- Lỗi khi ghi (setOption, add, remove) là `WinIDEAError` có hint; phần đã ghi giữ nguyên (không rollback), bản sao lưu cho phép khôi phục.
- Đọc lại sau khi ghi là bắt buộc: không có nó, một dòng ghi sai sẽ được flash.
- Root của device (`/iOPEN/UMIConfig…` hoặc `/iOPEN/Data.UMI…`) dò như hiện nay.
- Mọi lời gọi mới chưa thấy trên phần cứng mang `# UNVERIFIED:` cho tới vòng test tương ứng.

## 7. Kiểm thử

- `tests/fake_isystem.py`: `addDynamicOption(url, index=-1)`, `removeDynamicOption(url, index)` (raise với index âm, đúng lỗi "Not a container" với url có `[i]`), đủ 6 / 69 trường, dòng mới tick sẵn.
- Core: lập bảng đích; ghi theo vị trí với n < m, n = m, n > m; xoá từ cao xuống thấp; chép tuỳ chọn symbol; đọc lại phát hiện sai; bản sao lưu và Restore; không rollback khi `download` lỗi.
- GUI: bảng part, popup ba lựa chọn, tick khoá khi chưa có nguồn, offset màu cam và reset, file local không còn hiện ✗, Load to winIDEA, Flash bị chặn khi kiểm tra 4.1 sai.
- Bộ test đầy đủ, `-k thread`, stress test (thay các bước tab GitLab bằng popup).
- Windows (vòng mới):
  1. Trên **bản copy workspace**: Load to winIDEA, rồi xem *Hardware → Winbond* và Symbol Files; mở lại workspace sau khi lưu xem dòng còn không; Restore.
  2. Flash với một dòng thêm mới và một dòng đổi thứ tự. **Ghi flash**: bằng chứng là `begin_program` nạp mọi dòng đang tick (Round 12–13); rủi ro là dòng mới không được nạp hoặc nạp sai offset; khôi phục bằng Debug → Download hoặc Restore rồi Flash.
  3. Bench 1 (root `Data.UMI`).

## 8. Câu hỏi mở (chốt khi review spec)

1. ~~ELF của HPS thuộc application nào~~ **App_M7** (user, 2026-12-21).
2. ~~Luồng profile không có `builds`~~ **Bỏ** (user, 2026-12-21): thẻ Load from GitLab, `sources` và các bảng mapping cũ không còn; chỉ còn luồng part.
3. ~~Tools → Restore winIDEA files…~~ **Giữ trong lần này** (user, 2026-12-21). Chỉ khôi phục danh sách file trong winIDEA, không khôi phục nội dung flash.
