# Báo cáo Phase 1 - Quét Drive, quản lý Page, Đã/Chưa đăng

Ngày: 05/12/2026 · Phiên bản: 0.2.0 (Phase 1 + 2) · Chế độ: DRY_RUN, chưa đăng bài nào.
Phase 0 vẫn chờ chủ shop điền: page_id, token, Meta App ID, duyệt faq/categories.

## Đã làm

| Yêu cầu | Cách làm |
|---|---|
| FR-02 / FR-03 quét Drive | Chạy nền khi mở app và **mỗi 3 phút sau khi quét xong lần trước** (đổi được 2–5 phút). Nút **Quét Drive** / **Quét lại toàn bộ**. Chỉ dùng `rclone lsjson`: 1 lệnh cho FreeTraffic + 1 lệnh `.done` mỗi Page. Mỗi lúc chỉ 1 lượt quét |
| FR-04 đồng bộ Page | Folder mới → thêm dòng "Chưa có ID". Folder đã có → giữ nguyên cấu hình. Folder biến mất khỏi Drive → giữ trong bảng kèm cảnh báo, không tự xóa |
| FR-05 Xóa Page | Nút Xóa từng dòng + Xóa các Page đã chọn, đều có hộp xác nhận. Không đụng Drive, không xóa lịch sử. Mục **Đã xóa** có nút Khôi phục, giữ lại page_id cũ. Quét thường không thêm lại; **Quét lại toàn bộ** hiện lại kèm cấu hình cũ |
| Cài đặt từng Page | Bật đăng, Buổi Sáng/Tối, Botcake ngay trên bảng. Nút Tick tất cả / Chỉ Sáng / Chỉ Tối / Mặc định gốc, rồi **Lưu cấu hình ngày**. Popup **Cài đặt** để dán page_id + token |
| Tổng kết đầu trang | 3 thẻ: số Page chọn đăng (có ID / chưa ID), Reel kế hoạch hôm nay, số clip Chưa đăng / Đã đăng |
| FR-21 Đã / Chưa đăng | Trạng thái lấy từ **PostHistory** (SQLite) theo ID file Drive, không theo tên file. Lọc 2 ô tích + Tất cả + số đếm, mặc định chỉ Chưa đăng. Lọc thêm theo Page / ngày / buổi / tìm tên (chờ 300 ms sau khi gõ). Clip Đã đăng bị khóa chọn và hiện post_id hoặc "Đã đăng tay". Nút **Đánh dấu đã đăng** có xác nhận + log |
| FR-22 lần chạy đầu | DB trống + chưa Hoàn tất → banner vàng, **lịch đăng bị khóa**. Tick theo folder Page / folder ngày-buổi / từng clip. Hộp xác nhận ghi số Page, số folder, số clip. Ghi `MANUAL_FIRST_RUN`, post_id trống, log `FIRST_RUN_MARKED`. **Bỏ đánh dấu** chỉ áp dụng cho bản ghi thủ công (log `UNMARK_POSTED`). **Hoàn tất** lưu vào SQLite → banner tắt, lịch mở khóa, khởi động lại không hiện lại |
| Chống trùng ở Phase 2 | Bước ghép clip - txt bỏ qua clip Đã đăng (`ALREADY_POSTED`, log `SKIP_ALREADY_POSTED`) |
| SQLite | `data/app.db`: WAL + synchronous=FULL; các bảng PostHistory, cache clip, kết quả quét từng Page, trạng thái app |

## Nghiệm thu

| Tiêu chí Phase 1 | Kết quả |
|---|---|
| Quét thấy đủ folder Page | **Đạt**: 14/14 Page, 1.094 clip, mất ~4 phút (bị chậm do client_id dùng chung, xem dưới) |
| Không tải clip nào về máy | **Đạt**: thư mục `tmp/` rỗng, `data/` chỉ 296 KB |
| DB trống → banner lần đầu hiện, lịch khóa tới khi Hoàn tất | **Đạt** (giao diện + test) |
| Tick 1 folder ngày/buổi → mọi clip trong đó Đã đăng + khóa, quét lại không vào hàng chờ | **Đạt** (test 5, 6, 9). Trên giao diện thật đã thử tick + hộp xác nhận nhưng **bấm Hủy**, không ghi gì vào dữ liệu thật |
| Quét 2 lần không tạo dòng trùng, không mất page_id | **Đạt** (test 1) |
| Xóa Page, quét thường 3 lần không hiện lại; Quét lại toàn bộ thì hiện lại | **Đạt** (test 2) |
| Hoàn tất → khởi động lại không hiện wizard | **Đạt** (test 8) |
| Test tự động | `test_phase1` 10/10 · `test_phase2` 19/19 · `test_phase0` 4/4 = **33/33 PASS** |

## Chưa làm / để phase sau

- Chuột phải đổi buổi hàng loạt, kéo chọn nhiều dòng: thay bằng ô tick + nút Chỉ Sáng / Chỉ Tối / Mặc định gốc.
- Quét Drive hiện thay toàn bộ danh sách clip mỗi lần, chưa quét chỉ phần thay đổi. Checkpoint quét dở khi mất điện thuộc mục 16 / Phase 5.

## Cần chủ shop làm

1. **Đánh dấu lần đầu:**
   - Vào **Quản lý & Chọn Page** → phần **Clip trên Drive**.
   - Tick các Page / folder ngày-buổi đã đăng tay → **Đánh dấu đã đăng** → **Hoàn tất đánh dấu lần đầu**.
   - Hiện cả 1.094 clip đều là Chưa đăng. Tên có "( đăng )" **không** được tự tính là đã đăng.
2. **Tạo client_id rclone riêng.** Mỗi lượt quét đang mất ~4 phút vì Google giới hạn client_id dùng chung.
3. Phase 0: dán page_id + token (nút **Cài đặt** trên từng dòng), nhập Meta App ID, duyệt faq/categories.
