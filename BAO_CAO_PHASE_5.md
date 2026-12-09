# Báo cáo Phase 5 - Lịch đăng cả ngày, chống trùng, báo cáo, đèn sức khỏe, sao lưu mất điện

Ngày: 07/12/2026 · Phiên bản: 0.5.0-phase5 · Chế độ: DRY_RUN, **chưa đăng Reel thật nào**.

## Tóm tắt

- Lịch đăng tự động cả ngày, đèn sức khỏe, báo cáo ngày, lịch sử có lọc, màn nhật ký, sao lưu và khôi phục sau mất điện đã xong.
- Kết quả test:
  - `test_phase5` đạt **19/19 PASS**.
  - Toàn bộ test đạt **81/81 PASS**: 4 + 10 + 19 + 14 + 15 + 19.
- Trên dữ liệu thật, lịch đăng vẫn **KHÓA**, đúng như thiết kế. Lý do: chưa Hoàn tất đánh dấu lần đầu, và 14/14 Page chưa có page_id + token. Đèn sức khỏe đang vàng vì chính 2 lý do đó.
- Soak test và thử lỗi được chạy bằng **đồng hồ giả lập + Meta/rclone giả**, chưa phải 3 ngày chạy thật (xem mục "Còn lại").

## Đã làm

| Thành phần | File | Nội dung |
|---|---|---|
| Lịch ngày | `app/scheduler.py` | Lập kế hoạch cố định mỗi ngày: mỗi Page 2 bài, sáng (.1) 07:30-10:00 và tối (.2) 19:00-21:30 (sửa được ở Cài đặt). Thứ tự Page xáo ngẫu nhiên. Các Page cách nhau 10-25 phút, không trùng phút |
| Tạo bài tự động | `app/scheduler.py` | Ghép clip và tạo bài trước giờ đăng 90 phút. Bài bị giữ (thiếu txt...) được ghép lại mỗi 30 phút. Qua khung giờ thì ghi **Lỡ khung giờ**, không dồn đăng bù |
| Chống trùng | `app/db.py`, `app/publisher.py` | Đổi trạng thái bài và ghi nhật ký nằm trong 1 giao dịch. Ghi Lịch sử và bước HISTORY_SAVED cũng nằm chung 1 giao dịch. Kiểm tra theo ID file Drive 2 lần |
| Đèn sức khỏe | `app/health.py` | Kiểm tra 5 mục mỗi 5 phút: Drive/rclone, token, ổ đĩa, SQLite, sao lưu. Đèn xanh/vàng/đỏ ở thanh trên, bấm vào thì mở chi tiết kèm cách xử lý. Đĩa đầy hoặc DB lỗi thì **ngừng đăng thật**, bài giữ nguyên trong hàng chờ |
| TokenGuard | `app/health.py` | Kiểm tra token mỗi ngày và ngay khi dán token. Page có token hỏng thì bỏ qua riêng Page đó, ghi rõ trong kế hoạch |
| Sao lưu | `app/backup.py` | 1 bản mỗi ngày (giữ 7 bản). Thêm snapshot trước/sau mỗi bài đăng thật và mỗi 15 phút khi có bài đang chờ (giữ 10 bản). Bản sao lưu được ghi ra file `.part`, kiểm tra toàn vẹn, rồi mới đổi tên. Nút **Sao lưu ngay** và **Khôi phục**: phải gõ `KHOI PHUC`, và app sao lưu bản hiện tại trước khi ghi đè |
| Khôi phục mất điện | `app/recovery.py` | Khi mở app mà lần trước không tắt sạch, app: kiểm tra toàn vẹn DB (hỏng thì lùi về snapshot tốt gần nhất), xóa file tạm, phân loại từng bài. Bài **trước** finish thì làm tiếp. Bài **sau** finish thì đối chiếu Meta, không đăng lại. Không chắc chắn thì **Cần kiểm tra tay**. Banner báo 3 số: giữ nguyên / làm tiếp / cần kiểm tra tay. Log ghi `POWER_LOSS_RECOVERED` |
| Báo cáo + giao diện | `app/report.py`, `index.html` | Hàng chờ có thêm bảng **Lịch đăng hôm nay** và nút Chạy lịch ngay. Lịch sử có **Báo cáo ngày**, lọc theo ngày/Page/trạng thái, ô Đã đăng/Chưa đăng, 50 dòng/trang. **Nhật ký** lọc theo mức lỗi/Page và có ô tìm, mỗi mã lỗi kèm 1 câu hướng dẫn. Bảng **Tài nguyên máy** ghi RAM/CPU/file tạm theo ngày. Cài đặt có thêm thẻ Sức khỏe, Sao lưu và Khung giờ |
| Màn hình hẹp | `index.html` | Menu trái chuyển thành thanh tab ngang, thay vì bị ẩn |

## Nghiệm thu (theo brief)

| Tiêu chí | Kết quả |
|---|---|
| DRY_RUN 1 ngày đủ, không lỗi nghiêm trọng | **PASS** (giả lập): 15 Page → 30 bài mô phỏng, đúng buổi, không trùng phút, các Page cách nhau 10-25 phút |
| Soak 3 ngày × 30 bài: 0 trùng, 0 file tạm sót, RAM ngày 3 ≤ ngày 1 + 20% | **PASS** (giả lập, 1 ngày khởi động + 3 ngày đo): 120 bài, 0 trùng, 0 file tạm. RAM cuối ngày 1/2/3 = 25.3 / 25.3 / 25.3 MB, tức tăng 0%. Python cấp thêm 17 / 26 / 34 KB |
| 4 lỗi cố ý: mất mạng, token hết hạn, Meta 429, rclone treo | **PASS**: đăng được 28/30 bài thật (giả lập). Page có token hỏng bị bỏ qua 2 bài, ghi rõ lý do. Không có bài trùng |
| 5 tình huống mất điện | **PASS** cả 5: (1) đang tải clip; (2) đang upload, đã có video_id; (3) đã finish nhưng chưa có post_id; (4) đang chờ comment; (5) đang quét Drive, hàng chờ còn bài. Đủ bài, không đăng trùng, log đúng 3 số |
| DB hỏng khi mở app | **PASS**: tự lùi về snapshot tốt, Lịch sử (khóa chống trùng) còn nguyên |
| Làm hỏng lần lượt 5 mục sức khỏe | **PASS**: mỗi lần đèn đổi đúng màu. Đĩa đầy thì ngừng đăng thật và giữ bài |
| Toàn bộ test | **81/81 PASS** |

## Lỗi giao diện đã sửa trong lúc làm

- Sau khi thêm giao diện Phase 5, **mọi tab đều không bấm được**. Nguyên nhân: có một biến JavaScript bị khai báo 2 lần, nên toàn bộ script không chạy. Đã sửa.
- Trình duyệt có thể đang giữ bản giao diện cũ (hỏng) trong bộ nhớ đệm. Trang chính giờ gửi kèm `Cache-Control: no-store`, nên sau mỗi lần cập nhật trình duyệt luôn tải bản mới. **Nếu vẫn thấy lỗi, nhấn Ctrl+F5 một lần.**
- Banner "đã khôi phục sau mất điện" giờ chỉ hiện khi có bài để báo, không hiện khi cả 3 số đều bằng 0.

## Còn lại / giới hạn

- **Soak thật 3 ngày chưa chạy.** Brief yêu cầu mở app 3 ngày liền và đo bằng Task Manager. App đã tự đo RAM/CPU mỗi 5 phút, xem ở **Nhật ký → Tài nguyên máy**. Việc này chỉ làm được khi đã có token và đã Hoàn tất đánh dấu lần đầu.
- **Phase 4 vẫn chờ:** đăng 1 Reel test thật, cần page_id + token của ít nhất 1 Page.
- Khi khôi phục sau mất điện, nếu đang quét Drive dở thì app quét lại từ đầu, không quét tiếp chỗ dở.
- Kiểm tra clip tải về đúng hay không dựa vào bước kiểm MD5 có sẵn của `rclone copy`.
- Lỡ khung giờ thì **không đăng bù**. Muốn đăng thì bấm Tạo bài tay ở Hàng chờ.
- Lịch chỉ chạy khi app mở và máy bật.

## 3 điểm chưa kiểm chứng (nhắc lại)

1. **Nhãn AI** (`is_ai_generated`): chưa xác nhận trên Reel thật. App ghi `NEEDS_MANUAL_AI_LABEL` cho tới khi chủ shop bấm Xác nhận.
2. **Ghim comment:** Graph API không hỗ trợ. Chủ shop ghim tay; báo cáo ngày liệt kê các bài chờ ghim.
3. **Botcake:** chỉ xuất gói, chưa kiểm chứng kết nối thật.

## Cần chủ shop

- Dán page_id + token cho các Page (hoặc ít nhất 1 Page) để làm test Reel thật của Phase 4.
- Hoàn tất đánh dấu lần đầu để mở khóa lịch đăng.
- Duyệt Phase 5 để chuyển sang Phase 6.
