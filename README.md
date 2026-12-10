# Reels Auto Poster

Tool chạy trên máy Windows: tự đăng Facebook Reels lên nhiều Page từ clip trong Google Drive, kèm caption, comment link Shopee và gói Botcake.

- Backend: Python 3.11, FastAPI, SQLite. Giao diện là 1 trang web (`app/static/index.html`) chạy tại `http://127.0.0.1:8765`.
- Bản desktop: Electron + bộ cài NSIS (`Setup ReelsAutoPoster.exe`).
- Đọc Drive bằng rclone (chỉ `lsjson` / `copy`, không ghi hay xóa gì trên Drive).
- Đăng bằng Meta Graph API (Reels Publishing API). Mặc định **DRY_RUN** (chỉ mô phỏng, không đăng thật).

Hướng dẫn chi tiết cho người dùng: [HUONG_DAN_CAI_DAT.md](HUONG_DAN_CAI_DAT.md).

**Chỉ muốn dùng app:** tải `Setup ReelsAutoPoster.exe` (cài đặt) hoặc `ReelsAutoPoster.exe` (chạy thẳng, không cài) ở trang [Releases](https://github.com/nct311/reel-auto-post/releases/latest). Hai file đã đóng kèm Python 3.11, thư viện và rclone, không cần cài thêm. Vẫn phải tự cấu hình remote Drive cho rclone (mục 2-4 trong `HUONG_DAN_CAI_DAT.md`) và nhập token Page trong app.

## 1. Cần có

- Windows 10/11
- Python 3.11+ (tick "Add Python to PATH" khi cài). Chỉ cần khi chạy từ mã nguồn / build; bản tải ở Releases có sẵn Python.
- [rclone](https://rclone.org/downloads/), có remote Google Drive (mặc định tên `muse-drive`). Cách tạo xem mục 2-4 trong `HUONG_DAN_CAI_DAT.md`.
- Node.js 20+ (chỉ cần khi build bản desktop / bộ cài)

## 2. Chạy từ mã nguồn

```powershell
git clone https://github.com/nct311/reel-auto-post.git
cd reel-auto-post
.\start_app.bat
```

Lần đầu, `start_app.bat` tự tạo `.venv` và cài thư viện trong `requirements.txt`, rồi mở app ở `http://127.0.0.1:8765`.

Muốn chạy tay:

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe boot.py
```

## 3. Cấu hình (không có trong repo, tự tạo trên máy)

| File | Nội dung | Ghi chú |
|---|---|---|
| `config/settings.yaml` | Cài đặt chung | App tự tạo khi lưu Cài đặt; giá trị mặc định nằm trong `app/config.py` |
| `config/pages.yaml` | Danh sách Page | App tự tạo khi quét thư mục Drive |
| `config/page_tokens.json` | Token Page của Meta | **Bí mật.** Lấy qua Cài đặt > Token theo via. Mẫu: `config/page_tokens.example.json` |
| `config/via_apps.json` | Meta App ID + App Secret **riêng của từng via** (nhập ở Cài đặt › Token theo via, nút Lưu app) | **Bí mật.** Không hiện lại trên màn hình, không ghi log |
| `config/botcake_tokens.json` | Key Botcake Public API theo từng Page | **Bí mật.** Nhập trong Quản lý Page > Cài đặt Page |
| `config/categories.yaml`, `config/faq.yaml` | Hashtag theo danh mục, câu trả lời FAQ | Có trong repo |

Tất cả file bí mật, database (`data/`), log (`logs/`), file tạm, video và bản build đều nằm trong `.gitignore`.

## 4. Build bộ cài Windows

```powershell
cd desktop
npm install
npm run dist
```

Kết quả: `desktop/dist/Setup ReelsAutoPoster.exe` (bộ cài) và `desktop/dist/ReelsAutoPoster.exe` (chạy thẳng). `npm run dist` chạy `stage_runtime.js`: chép Python 3.11 gốc của `.venv` (không lấy site-packages của máy build), cài thư viện bằng `pip --target`, chép `rclone.exe` từ PATH, nên máy build cần có rclone. Hoặc chạy `tools\build_exe.bat`. Bản cài đặt đặt chương trình ở `%LOCALAPPDATA%\Programs\reels-auto-poster`, dữ liệu ở `%LOCALAPPDATA%\ReelsAutoPoster`.

## 5. Phát hành bản cập nhật

```powershell
.venv\Scripts\python.exe tools\phat_hanh_ban_moi.py --notes "Mô tả thay đổi"
```

Lệnh này tạo `manifest.json` + gói `.zip` trong `support_server/releases/`. Nhớ tăng `VERSION` trong `app/version.py` trước.

**Server cập nhật / nhận log nằm ngay trong app**, host là chính máy đang chạy (`http://127.0.0.1:<port>/support/...`), dữ liệu ở thư mục `support_server/`. Mỗi lần mở app, tool kiểm chứng rồi mới điền 2 URL vào config nội bộ (không hiện trong Cài đặt):
- `UPDATE_MANIFEST_URL` chỉ được điền khi GET trả 200 + `manifest.json` hợp lệ (version, url, sha256).
- `LOG_UPLOAD_URL` chỉ được điền khi POST kiểm tra trả 200 + mã biên nhận.

Kiểm chứng không đạt thì 2 URL để trống, nút **Cập nhật** / **Gửi Log** báo "chưa có server", log không gửi đi đâu.

Bản cập nhật được kiểm SHA256 trước khi cài, sao lưu bản cũ + SQLite, giữ nguyên `config/`, `data/`, token. Lỗi thì tự rollback.

## 6. Kiểm thử

```powershell
$env:PYTHONIOENCODING = "utf-8"
.venv\Scripts\python.exe -m tests.test_links
```

Mỗi file trong `tests/` chạy độc lập (`python -m tests.<tên>`). Test dùng HTTP giả lập, không gọi Meta / Drive / Botcake thật. `tests.test_phase5` mất khoảng 10 phút.

## 7. Cấu trúc

```
app/            mã nguồn FastAPI + giao diện (app/static/index.html)
boot.py         chạy app, tự khởi động lại sau cập nhật, quay lui nếu bản mới lỗi
desktop/        Electron + cấu hình bộ cài NSIS
config/         cấu hình mẫu (categories, faq, page_tokens.example.json)
tools/          build bộ cài, phát hành bản cập nhật, server log mẫu
tests/          kiểm thử
launcher/       icon
BAO_CAO_PHASE_*.md   báo cáo từng giai đoạn
```

## Botcake tự động (v0.8.3)

Theo tài liệu OpenAPI công khai https://developers.botcake.io/botcake.yaml. Sau khi Reel đăng thật có post_id, với Page bật **Tự đẩy lên Botcake sau khi đăng** (Cài đặt Page), tool gọi bằng header `access-token` = key Botcake của đúng Page:

1. `POST /pages/{page_id}/flows`: tạo flow 1 thẻ text (câu trả lời + link Set, mỗi link 1 dòng, tối đa 640 ký tự) và nút "Mua ngay" trỏ link chính; không gửi `send_method`; chỉ 201 là thành công.
2. `POST /pages/{page_id}/keywords`: tạo keyword `contains`, cụm từ = tên sản phẩm + tên link đầu tiên của Set, trỏ flow vừa tạo; chỉ 201 là thành công.
3. `POST /pages/{page_id}/keywords/{keyword_id}/status` `{"active": true}`: bật keyword.

Lỗi bước nào: log `BOTCAKE_PUSH_FAIL` ghi Page, bước, `error_code`; bài giữ "Chờ điền Botcake". Chạy lại (nút **Đẩy Botcake** trong Lịch sử) bỏ qua bước đã xong, không tạo trùng flow. Không dùng `/keywords/create`, `/keywords/update` (deprecated).
