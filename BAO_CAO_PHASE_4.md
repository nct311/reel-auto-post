# Báo cáo Phase 4 - Đăng Reel qua Graph API

Ngày: 07/12/2026 · Phiên bản: 0.4.0-phase4 · Chế độ: DRY_RUN, **chưa đăng Reel thật nào**.

## Tóm tắt

- Code đăng Reel đã xong và qua 15 test với Meta giả lập.
- **Tiêu chí qua Phase 4 chưa đạt:** brief yêu cầu đăng thành công 1 Reel test lên 1 Page thật. Việc này cần page_id + token mà Phase 0 còn thiếu, nên chưa làm được. Cách làm ở mục "Đăng Reel test".

## Đã làm

| Thành phần | File | Nội dung |
|---|---|---|
| Gọi Meta | `app/meta_client.py` | `POST /{page-id}/video_reels` 3 bước start - upload - finish, đọc lại video, đăng comment. Phân loại lỗi: tạm thời / token 190 / giới hạn tốc độ / lỗi dữ liệu |
| Publisher | `app/publisher.py` | 1 luồng đăng duy nhất (1 Reel tại 1 thời điểm). Kiểm tra trước đăng, DRY_RUN, tải tạm đúng 1 clip, đăng, comment link, ghi Lịch sử, xóa file tạm |
| Lưu trạng thái | `app/db.py` | Bảng `post_jobs` (bài + checkpoint từng bước, video_id, post_id) và `job_events` (mốc thời gian mọi lần đổi trạng thái) |
| Giao diện | Hàng chờ, Lịch sử, Cài đặt, thanh trên | Nút **Tạo bài**; bảng **Bài đăng** kèm nút xử lý và mốc thời gian; màn **Lịch sử**; nút **Dừng khẩn cấp**; công tắc DRY_RUN |

### Quy trình đăng 1 Reel

1. **Kiểm tra trước đăng:**
   - Page bật, có page_id + token.
   - Đã Hoàn tất đánh dấu lần đầu.
   - Clip chưa đăng: kiểm tra lần 2 theo ID file Drive, lần 1 là lúc tạo bài.
   - Ghép lại Page trên Drive để chắc clip còn và txt còn hợp lệ. Txt đổi thì cập nhật caption/comment theo txt mới.
2. **DRY_RUN bật:** dừng ở đây, ghi "Đã mô phỏng". Không tải clip, không gọi Meta.
3. **Kiểm tra token:** đọc thử thông tin Page (TokenGuard).
4. **Tải tạm clip rồi đăng:** tải đúng 1 clip bằng `rclone copy`, sau đó start → upload → finish (kèm caption và `is_ai_generated=true`).
5. **Ghi Lịch sử ngay khi Meta nhận Reel:** đây là khóa chống trùng, ghi trước bước comment.
6. **Đăng comment link** đủ các Set, rồi xóa file tạm. Bài chuyển sang **Đã đăng - chờ ghim tay**.

### Chống đăng trùng và xử lý lỗi

| Tình huống | App làm |
|---|---|
| Mất mạng / timeout / Meta lỗi 5xx / rclone lỗi | Thử lại tối đa 3 lần, chờ 1 → 5 → 15 phút + 0-60 giây. Hết lượt thì **Lỗi** kèm hướng dẫn. Không thử lần thứ 4 |
| Token hết hạn (mã 190) | Không thử lại. Dừng riêng Page đó, báo "Page X cần lấy token mới". Page khác vẫn đăng |
| Meta giới hạn tốc độ (429) | Tạm dừng riêng Page đó 60 phút, ghi giờ xét lại. Không gọi Meta trong lúc dừng |
| Mất mạng **ngay sau** bước finish | Không đăng lại. Lần sau hỏi Meta về video đó: đã lên thì ghi Lịch sử và đăng comment. Không chắc thì **Cần kiểm tra tay** |
| Tắt app / mất điện giữa lúc đăng | Mở lại: bài trước bước finish đăng lại từ đầu (an toàn). Bài sau bước finish thì đối chiếu Meta trước, không đăng lại |
| Bài kẹt "Đang đăng" quá 15 phút | Đưa về xử lý lại theo đúng quy tắc trên |
| Meta từ chối bước finish (lỗi rõ ràng) | Chắc chắn chưa lên Page → **Lỗi**, bấm Thử lại được |
| Cùng 1 video (trùng tên + dung lượng) cho 2 Page cùng ngày | Không cho tạo bài thứ 2 |
| 2 Reel thật liên tiếp | Cách nhau ngẫu nhiên 10-25 phút |

**Nút cho chủ shop** trên bảng Bài đăng:
- Hủy, Thử lại, Đăng lại comment.
- Đã ghim, Xác nhận nhãn AI.
- Với bài **Cần kiểm tra tay**: "Đã có trên Page" hoặc "Chưa có - đăng lại", sau khi mở Page xem.

**Tắt DRY_RUN:** ở Cài đặt, phải gõ đúng `DANG THAT`. Lúc bấm Tạo bài ở chế độ đăng thật, app hỏi lại 1 lần nữa.

## Nghiệm thu

| Tiêu chí | Kết quả |
|---|---|
| Đăng thành công 1 Reel test lên 1 Page thật, có post_id trong Lịch sử | **Chưa làm** - thiếu page_id + token, chưa Hoàn tất đánh dấu lần đầu |
| Nhãn AI xác nhận bằng mắt, hoặc báo `NEEDS_MANUAL_AI_LABEL` | App luôn ghi `NEEDS_MANUAL_AI_LABEL` cho tới khi chủ shop bấm Xác nhận - **chưa kiểm chứng trên Reel thật** |
| Test tự động (Meta + rclone giả lập) | `test_phase4` **15/15 PASS**, gồm: DRY_RUN không gọi Meta; luồng đủ 7 bước; thử lại đúng 3 lần đúng khoảng chờ; 190 chỉ dừng 1 Page; 429 im lặng 60 phút; mất mạng sau finish ra đúng 1 Reel; tắt app giữa chừng; Dừng khẩn cấp; khóa lần đầu |
| Toàn bộ test | 4 + 10 + 19 + 14 + 15 = **62/62 PASS** |
| Giao diện | Đã bấm thử trên 1 bản app tạm (DB tạm + Meta giả, không đụng dữ liệu thật): Tạo bài ở DRY_RUN → Đã mô phỏng; tắt DRY_RUN (gõ sai bị chặn) → Tạo bài → đủ 7 bước → Đã đăng - chờ ghim tay; Lịch sử; Dừng khẩn cấp |
| Bí mật trong log | 0 token trong `logs/app.log` |

## Ba điểm chưa kiểm chứng (theo brief)

1. **Nhãn AI:** app gửi `is_ai_generated=true` ở bước finish. Chưa thấy trên Reel thật. Nếu Meta báo không nhận tham số này, bài báo lỗi kèm hướng dẫn tắt "Gửi nhãn AI" trong Cài đặt rồi Thử lại.
2. **Ghim comment:** Meta không có API ghim. App chỉ đăng comment và liệt kê bài cần ghim tay.
3. **Botcake:** vẫn chỉ xuất gói để dán tay (như Phase 3).

Thêm 1 điểm kỹ thuật cần xem trên Reel test: địa chỉ upload `rupload.facebook.com` và cách lấy `post_id` (đọc lại video sau finish) theo tài liệu Meta mà tôi biết. Nếu Meta chưa trả `post_id`, app lưu theo `video_id` và ghi rõ trong Lịch sử.

## Đăng Reel test (chủ shop làm)

1. Chọn **1 Page test**. Mở Cài đặt Page, dán **page_id** và **token** (quyền `pages_manage_posts`, `pages_read_engagement`). Bấm Test token phải xanh.
2. Ở màn Quản lý: tick các folder đã đăng rồi, bấm **Hoàn tất đánh dấu lần đầu**. Chưa xong bước này thì app không cho đăng thật, để tránh đăng lại bài cũ.
3. Có txt cho clip test trên Drive. Ở màn Hàng chờ bấm **Ghép clip - txt**, dòng đó phải **Sẵn sàng**.
4. Thử ở DRY_RUN trước: bấm **Tạo bài**, bài phải ra "Đã mô phỏng".
5. Vào Cài đặt, gõ `DANG THAT`, bấm **Tắt DRY_RUN**. Quay lại Hàng chờ, bấm **Tạo bài** cho đúng 1 clip test.
6. Mở Reel trên Page:
   - Ghim comment link rồi bấm **Đã ghim**.
   - Nếu thấy nhãn AI thì bấm **Xác nhận nhãn AI**.
7. Bật lại DRY_RUN nếu chưa muốn đăng tiếp.

## Chưa làm (Phase 5)

- Lịch đăng tự động cả ngày cho 15 Page (khung giờ sáng/tối, jitter giữa các Page).
- Báo cáo ngày, bộ lọc Lịch sử.
- Đèn sức khỏe, sao lưu SQLite, snapshot luồng khi mất điện.
- Soak test 3 ngày.

Hiện tại bài chỉ được tạo khi bấm **Tạo bài** và được đăng ngay.
