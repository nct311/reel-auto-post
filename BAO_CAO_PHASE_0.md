# Báo cáo Phase 0 - Reels Auto Poster

Ngày: 05/12/2026 · Trạng thái: **CHƯA ĐỦ Phase 0, đang chờ chủ shop bổ sung dữ liệu**. Chưa đăng bài nào, app chạy DRY_RUN.

## Đã làm

- Khung app localhost: Python + FastAPI + SQLite (SQLite dùng từ Phase 1). Mở bằng `start_app.bat` tại `http://127.0.0.1:8765`. Lần đầu chạy, app tự tạo môi trường `.venv`.
- Giao diện theo hệ Meta ở mục 10: logo vô cực + Play, thanh trên có DRY_RUN và 3 nút (để mờ, sẽ bật ở Phase 5-6), 5 mục điều hướng.
- Màn **Quản lý & Chọn Page**: nút *Nhập Page từ Drive*, dán `page_id` + token cho từng Page, nút *Test token*.
- Màn **Cài đặt Hệ thống**: bảng kiểm tra Phase 0 theo 4 nhóm, nút *Test kết nối Drive* / *Test token*, form cài đặt (App ID, remote, chu kỳ quét, trạng thái kiểm chứng Botcake, 2 URL server Antigravity).
- File cấu hình trong `config/`:
  - `settings.yaml`: chứa các ngưỡng mặc định của mục 14.10.
  - `pages.yaml`: app tự sinh từ Drive.
  - `faq.yaml`
  - `categories.yaml`
  - `page_tokens.json`: ghi khi dán token trong app.
- An toàn:
  - Lớp rclone chỉ cho chạy `lsjson` / `copy` / `version` và chặn mọi lệnh khác ngay trong code.
  - Log xoay vòng 10 MB/file và tự che token.
  - File cấu hình được ghi kiểu nguyên tử.
  - Mỗi lúc chỉ chạy 1 bản app.

## Đã kiểm tra

| Kiểm tra | Kết quả |
|---|---|
| `tests/test_phase0.py`: phân loại 14 Page, che token, chặn lệnh rclone cấm, code không có sync/mount | 4/4 PASS |
| Test kết nối Drive trong app | Xanh: 20 folder, 14 folder Page |
| Nhập Page từ Drive | 14 Page vào bảng, `page_id` trống |
| Lưu token giả → Test token (gọi Meta thật) | Đúng `TOKEN_INVALID_190`; token không xuất hiện trong log / API / file trạng thái |
| page_id không phải số | Bị từ chối, báo tiếng Việt |

## Kết quả 4 nhóm Phase 0

| Nhóm | Trạng thái | Còn thiếu |
|---|---|---|
| 1. Page | Thiếu | 0/14 Page có `page_id`. Dán trong màn Quản lý. |
| 2. Meta App + token | Thiếu | Chưa có Meta App ID; 0/14 token. |
| 3. Drive (rclone) | **Đạt** | Chỉ còn cảnh báo, không chặn (xem dưới). |
| 4. Botcake + danh mục | Thiếu | Chủ shop chưa duyệt `faq.yaml` và `categories.yaml` (đổi `approved_by_owner: true` sau khi đọc). Chưa kiểm chứng kênh điền Botcake. |

## Cần chủ shop quyết định / xác nhận

1. **Drive có 14 Page, brief ghi 15.**
   - Có 2 folder cùng số 16: `16. Her Daily look` và `16. Mặc Gì Đây`. App chỉ cảnh báo, không chặn.
   - Folder `1.Ảnh Mẫu` được đưa vào danh sách bỏ qua.
   - Xác nhận 14 là đúng, hoặc cho biết Page thứ 15.
2. **Chặn lớn cho Phase 2: trên Drive hiện KHÔNG có file `.txt` link nào trong các folder Page.**
   - Đã quét toàn bộ FreeTraffic: chỉ có txt trong `.log-tool` và `.raw`.
   - Folder ngày (ví dụ `8.Chị Em Phối Đồ/2.12.1/`) chỉ có ảnh `.png/.jpg`.
   - Theo brief, không có txt thì mọi bài bị giữ (`HELD_NO_LINK_TXT`), không đăng được.
   - **Chủ shop đã trả lời (05/12/2026):** sẽ tự tạo txt trên Drive. Định dạng mẫu và vị trí đặt file nằm trong `mau_txt/HUONG_DAN_TXT.md` + `mau_txt/2.12.1.txt`. Cần có txt thật trước khi nghiệm thu Phase 2.
3. **Tên thật trên Drive lệch quy ước D.M.S của brief.** Parser ở Phase 2 cần biết xử lý thế nào:
   - Folder có hậu tố: `01.11.1cepđ`, `26.10.2CEPĐ`, `new cepd`.
   - Mã sai: `24..11.2cepđ`, `8.11.cepđ`, `5.10.4cepđ` (buổi .4).
   - Clip có tiền tố/hậu tố: `( đăng )27.10.1.mp4`, `1.12.1_hook.mp4`, `10.11.2cepđ_hook.mp4`.
   - Clip trùng mã: `5.12.1_hook.mp4` và `5.12.1_hook 2.mp4`; `14.10.1.mp4` và `14.10.1new.mp4`.
   - Clip thiếu buổi: `25.10.mp4`, `15.11.mp4`.

   Đề xuất cho Phase 2:
   - Bỏ phần chữ sau mã và tiền tố `( đăng )`, chấp nhận số 0 đầu (`01`).
   - Mã không phải `.1/.2`, hoặc 1 mã có nhiều clip: giữ bài và báo, không tự chọn.
   - Tiền tố `( đăng )` **không** được coi là đã đăng. Việc đánh dấu đã đăng vẫn theo FR-22.
4. **Botcake:** shop có kênh nhập file hoặc API chính thức không? Nếu không, app giữ chế độ EXPORT_ONLY.
5. **rclone** đang dùng client_id dùng chung, sẽ ngừng hoạt động trong 2026. Nên tạo client_id riêng sớm.

## Chưa kiểm chứng (ghi theo yêu cầu brief)

- Nhãn AI qua `is_ai_generated` (Graph API v27.0): xác nhận trên 1 Reel test ở Phase 4.
- Ghim comment: chưa có endpoint, gần như chắc phải ghim tay.
- Tự điền Botcake: chưa kiểm chứng kênh điền.
- Quyền `pages_manage_posts` / `pages_read_engagement`: kiểm chứng khi đăng Reel test.

## Việc chủ shop làm tiếp

1. Mở `start_app.bat`, vào *Quản lý & Chọn Page*, dán `page_id` + token cho 14 Page, bấm **Lưu** từng dòng.
2. Vào *Cài đặt Hệ thống*, nhập Meta App ID, bấm **Test token** và **Test kết nối Drive**.
3. Đọc `config/faq.yaml` và `config/categories.yaml`, sửa nếu cần, rồi đổi `approved_by_owner: true`.
4. Trả lời 5 mục ở phần "Cần chủ shop quyết định". Khi bảng Phase 0 báo xanh, app sẵn sàng sang Phase 1.
