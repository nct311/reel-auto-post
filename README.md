# Reels Auto Poster

Tool chạy trên máy Windows: tự đăng Facebook Reels lên nhiều Page từ clip trong Google Drive, kèm caption, comment link Shopee và gói Botcake.

- Backend: Python 3.11, FastAPI, SQLite. Giao diện là 1 trang web (`app/static/index.html`) chạy tại `http://127.0.0.1:8765`.
- Bản desktop: Electron + bộ cài NSIS (`Setup ReelsAutoPoster.exe`).
- Đọc Drive bằng rclone (chỉ `lsjson` / `copy`, không ghi hay xóa gì trên Drive).
- Đăng bằng Meta Graph API (Reels Publishing API). Mặc định **DRY_RUN** (chỉ mô phỏng, không đăng thật).

Hướng dẫn chi tiết cho người dùng: [HUONG_DAN_CAI_DAT.md](HUONG_DAN_CAI_DAT.md).

## 1. Cần có

- Windows 10/11
- Python 3.11+ (tick "Add Python to PATH" khi cài)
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
| `config/meta_app_secret.txt` | App Secret của Meta App | **Bí mật.** Mở bằng Notepad, dán 1 dòng. Không dán vào trình duyệt |
| `config/botcake_tokens.json` | Key Botcake Public API theo từng Page | **Bí mật.** Nhập trong Quản lý Page > Cài đặt Page |
| `config/categories.yaml`, `config/faq.yaml` | Hashtag theo danh mục, câu trả lời FAQ | Có trong repo |

Tất cả file bí mật, database (`data/`), log (`logs/`), file tạm, video và bản build đều nằm trong `.gitignore`.

## 4. Build bộ cài Windows

```powershell
cd desktop
npm install
npm run dist
```

Kết quả: `desktop/dist/Setup ReelsAutoPoster.exe`. Hoặc chạy `tools\build_exe.bat`. Bản cài đặt đặt chương trình ở `%LOCALAPPDATA%\Programs\reels-auto-poster`, dữ liệu ở `%LOCALAPPDATA%\ReelsAutoPoster`.

## 5. Phát hành bản cập nhật

```powershell
.venv\Scripts\python.exe tools\phat_hanh_ban_moi.py --notes "Mô tả thay đổi"
```

Lệnh này tạo `manifest.json` + gói `.zip` trong `support_server/releases/`. App tự phục vụ thư mục này, nên nút **Cập nhật** thấy bản mới ngay. Nhớ tăng `VERSION` trong `app/version.py` trước.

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
