# Báo cáo Phase 2 - Parser txt + ghép clip

Ngày: 05/12/2026 · Phiên bản: 0.2.0-phase2 · Chế độ: DRY_RUN, chưa đăng bài nào.

Thứ tự làm khác brief:
- Theo yêu cầu của chủ shop, Phase 2 được làm khi **Phase 0 chưa đủ dữ liệu** (page_id, token, App ID, duyệt faq/categories) và **Phase 1 chưa làm**.
- Phần quét `.done` và folder ngày mà Phase 2 cần đã được làm kèm trong phase này.
- Các tính năng còn lại của Phase 1 vẫn **chưa có**: đánh dấu đã đăng lần đầu (FR-22), lọc Đã/Chưa đăng (FR-21), Xóa Page, quét tự động mỗi 3 phút.

## Đã làm

| Thành phần | File | Nội dung |
|---|---|---|
| Đọc mã D.M.S | `app/codes.py` | `.1` = sáng, `.2` = tối. Chịu được tên thật: số 0 đầu, chữ sau mã (`_hook`, `cepđ`), tiền tố `( đăng )` |
| Parser txt | `app/txt_parser.py` | CAPTION dòng đầu, `Set N` (có emoji/ghi chú), `Tên: link` / `Tên \| link`, link giữ nguyên văn, đúng thứ tự |
| Tìm txt + ghép | `app/matcher.py` | 3 vị trí theo thứ tự ưu tiên, ghi `TXT_SHADOWED` cho bản bị che, giữ bài khi thiếu/lỗi |
| Đọc Drive | `app/match_service.py` | `lsjson` gốc Page + `.done` + folder ngày của ngày chạy. Txt chỉ tải khi chưa có cache, file tạm xóa ngay |
| SQLite | `app/db.py` | WAL + synchronous=FULL; cache txt theo ID Drive + giờ sửa + dung lượng |
| Giao diện | màn **Hàng chờ Đăng Reels** | Chọn ngày → Ghép clip - txt; bảng trạng thái từng Page/buổi; nút Xem Set/link; bảng cảnh báo dữ liệu; ô **Thử bộ đọc txt** |

### Trạng thái bài

| Mã | Ý nghĩa |
|---|---|
| `READY` | Đã ghép clip với txt hợp lệ |
| `HELD_NO_LINK_TXT` | Clip không có txt ở cả 3 vị trí |
| `TXT_PARSE_ERROR` | Txt không có link hợp lệ, có dòng lỗi, hoặc không phải UTF-8 |
| `HELD_DUPLICATE_CLIP` | Nhiều clip cùng mã (vd `5.12.1_hook.mp4` + `5.12.1_hook 2.mp4`). App không tự chọn |
| `TXT_AMBIGUOUS` | 2 txt ngang hàng cho cùng mã (vd folder `2.12.1` và `2.12.1cepđ` đều có txt). App không tự chọn |
| `HELD_BAD_CODE` / `HELD_BAD_SESSION` | Tên clip sai mã (`25.10.mp4`, `24..11.2`) / buổi khác 1, 2 (`5.10.4`) |
| `TXT_ORPHAN` | Có txt nhưng không có clip cùng mã |
| `NO_CLIP` | Buổi đó không có clip |

## Nghiệm thu

| Tiêu chí Phase 2 | Kết quả |
|---|---|
| Ca test chuẩn 3 Set / 8 link đúng 100% (tên, link, thứ tự, trùng tên "Set áo choàng" ở Set 1 và 3) | **Đạt.** Cũng đạt khi file có BOM / xuống dòng Windows |
| Bài thiếu txt bị giữ đúng mã lỗi | **Đạt** (test + chạy thật trên Drive) |
| `tests/test_phase2.py` (19 test) + `tests/test_phase0.py` (4 test) | **23/23 PASS** |
| Chạy thật 14 Page, ngày 05/12/2026 | 7 Page `HELD_NO_LINK_TXT` · Chị Em Phối Đồ sáng `HELD_DUPLICATE_CLIP` · 6 Page `NO_CLIP` · 0 READY (Drive chưa có txt) |
| Tải 1 file txt bằng `rclone copy` rồi xóa | Đạt (thử trên 1 txt có sẵn ở `.raw`), thư mục `tmp/` rỗng sau khi chạy |

**Chưa kiểm chứng được:** ghép với txt thật trên Drive, vì hiện chưa có file txt link nào. Khi chủ shop đưa txt lên, bấm Ghép lại để xác nhận.

## Cần chủ shop duyệt

1. **Cách đọc tên lệch quy ước** (app đang làm như sau):
   - Bỏ chữ sau mã và tiền tố `( đăng )`, chấp nhận số 0 đầu.
   - Tiền tố `( đăng )` **không** được coi là đã đăng.
   - Mã thiếu buổi, thừa dấu chấm, buổi khác 1/2, hoặc 1 mã có nhiều clip: giữ bài, không đoán.
2. **Số Set khác 3:** hiện chỉ cảnh báo, bài vẫn sẵn sàng nếu link hợp lệ. Nếu muốn chặt hơn (khác 3 Set là giữ bài), cần chủ shop xác nhận.
3. **Tốc độ quét: nên tạo client_id rclone riêng ngay.**
   - Ghép 14 Page mất ~8 phút, vì Google trả lỗi `RATE_LIMIT_EXCEEDED` cho client_id dùng chung của rclone. Mỗi lệnh liệt kê bị chờ ngẫu nhiên 2–36 giây.
   - App chỉ gọi 2–3 lệnh/Page, không gọi thừa.
   - Với client_id riêng, dự kiến còn dưới 1 phút. Brief cũng yêu cầu việc này trước khi client_id dùng chung ngừng hoạt động.
4. Phase 0 vẫn chờ: page_id + token 14 Page, Meta App ID, duyệt `faq.yaml` / `categories.yaml`.

## Việc tiếp theo (chờ duyệt)

- **Phase 1** (còn thiếu): SQLite PostHistory, lọc Đã/Chưa đăng, đánh dấu lần đầu theo folder, Xóa / Khôi phục Page, quét tự động.
- **Phase 3:** caption + comment link + gói Botcake, dùng kết quả parser của phase này.
