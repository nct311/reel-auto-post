# Báo cáo Phase 3 - Caption, comment link, gói Botcake

Ngày: 05/12/2026 · Phiên bản: 0.3.0-phase3 · Chế độ: DRY_RUN, chưa đăng bài nào, chưa ghi gì lên Drive hay Botcake.

## Đã làm

| Thành phần | File | Nội dung |
|---|---|---|
| Caption | `app/caption.py` | Dưới 150 ký tự, đúng 6 hashtag (3 cố định + 3 theo danh mục). Link chính = sản phẩm đầu tiên của Set 1 |
| Comment link | `app/caption.py` | Đủ các Set và link theo đúng thứ tự trong txt |
| Gói Botcake | `app/botcake.py` | Từ khóa → link cho từng sản phẩm, từng Set, câu hỏi link chung, 6 nhóm FAQ, danh sách chuyển người thật. Tự kiểm tra gói với txt trước khi cho xuất |
| Xuất file | `app/botcake.py` | `exports/botcake/botcake_pack_<Page>_<mã>.xlsx`, 4 sheet: `Tu_khoa_link`, `FAQ`, `Chuyen_nguoi_that`, `Thong_tin` |
| Gắn vào hàng chờ | `app/content.py` | Mỗi bài READY có caption + comment + gói Botcake. Lưu trong SQLite (bảng `captions`, `botcake_packs`) |
| Giao diện | màn **Hàng chờ Đăng Reels** | Cột Botcake; bấm **Xem** để thấy caption (số ký tự), comment, bảng gói; nút **Tạo gói Botcake**, **Tải file .xlsx**, **Đánh dấu đã điền Botcake** |

### Caption

```
<câu mở đầu>
<link chính>
👇 Đủ link ở bình luận
#ShopeeVN #ShopeeFinds #ShopeeHaul #ThoiTrangNu #PhoiDo #OOTD
```

- Txt có dòng `CAPTION:` → câu mở đầu là **nguyên văn** dòng đó, app không sửa chữ nào.
- Không có → app tự viết từ tên sản phẩm đầu Set 1, theo 36 mẫu câu **không có giá, khuyến mãi, quà tặng, thông số**.
  - Câu mở đầu không trùng giữa các bài trong cùng ngày (kể cả khác Page).
  - Bấm Ghép lại thì caption giữ nguyên, không đổi câu.
  - Tên sản phẩm quá dài thì rút gọn trong caption, link giữ nguyên.
- Cả caption từ 150 ký tự trở lên → giữ bài với mã `HELD_CAPTION_TOO_LONG`, báo cần rút dòng CAPTION còn bao nhiêu ký tự.

### Gói Botcake

- **Chưa kiểm chứng:** chưa xác nhận Botcake có nhận file nhập hay API điền hàng loạt. File .xlsx là gói để chủ shop **dán tay** vào Botcake.
- Chế độ hiện tại: **chỉ xuất gói**. Nút "đẩy lên Botcake" bị khóa ở cả giao diện và API.
- Trạng thái gói:

| Trạng thái | Ý nghĩa |
|---|---|
| Chưa tạo gói | Gói đã dựng sẵn, chưa xuất file |
| Đã xuất gói - chờ điền tay | Đã có file .xlsx |
| Đã điền tay | Chủ shop xác nhận đã dán vào Botcake (chỉ bấm được sau khi đã xuất) |
| Gói cũ - txt đã đổi | Txt đổi sau khi xuất/điền → phải tạo lại gói. Không xác nhận được gói cũ |
| Bỏ qua | Page đang tắt Botcake |

- Tên sản phẩm trùng ở nhiều Set (vd "Set áo choàng" ở Set 1 và Set 3): từ khóa có kèm số Set, còn từ khóa trần thì Botcake **hỏi lại** khách muốn Set nào, không gửi link.
- Câu trả lời theo Set chỉ chứa link của đúng Set đó.
- Gói có link không nằm trong txt → báo lỗi, không cho xuất.

## Nghiệm thu

| Tiêu chí | Kết quả |
|---|---|
| 30 caption tự viết: dưới 150 ký tự, đúng 6 hashtag, không giá/khuyến mãi, không trùng câu mở đầu | **Đạt** |
| Comment đủ link đúng thứ tự | **Đạt** |
| Ca 1: gói chuẩn khớp txt 8/8 link | **Đạt** |
| Ca 2: tên trùng giữa các Set → từ khóa kèm Set + câu hỏi lại | **Đạt** |
| Ca 3: sửa txt sau khi tạo gói → báo gói cũ, không điền link cũ | **Đạt** |
| Ca 4: kênh chưa kiểm chứng → chỉ xuất gói, không tự điền | **Đạt** |
| Test tự động | `test_phase0` 4 + `test_phase1` 10 + `test_phase2` 19 + `test_phase3` 14 = **47/47 PASS** |
| Giao diện | Đã xem trên app với 1 bài mẫu: caption 135 ký tự, comment, bảng gói, nút xuất hiện đúng. API đẩy Botcake trả "chưa kiểm chứng" |

**Chưa chạy được trên dữ liệu thật:** Drive vẫn chưa có file txt nào, nên mọi bài thật đang là `HELD_NO_LINK_TXT` và chưa có gói Botcake thật. Khi có txt, bấm Ghép lại ở màn Hàng chờ là caption và gói tự sinh.

## Cần chủ shop duyệt

1. **Đã rút ngắn để caption vừa dưới 150 ký tự** (phần cố định gồm link + dòng chỉ xuống + 6 hashtag đã chiếm ~110 ký tự):
   - Dòng chỉ xuống: `👇 Đủ link ở bình luận`.
   - Hashtag danh mục thời trang nữ: `#ThoiTrangNu #PhoiDo #OOTD` (đổi `#OutfitHangNgay` → `#OOTD`). File `config/categories.yaml` vẫn chờ duyệt.
   - Với link `s.shopee.vn` ngắn, dòng CAPTION nên **dưới khoảng 38 ký tự**. Link dài (vd `shopee.vn/product/...`) thì còn ít chỗ hơn - app sẽ báo cụ thể.
2. **Dòng CAPTION dùng nguyên văn làm câu mở đầu**, app tự thêm link + dòng chỉ xuống + hashtag phía sau. Nếu chủ shop muốn dòng CAPTION là toàn bộ caption (tự gõ hashtag), cần báo lại.
3. **Câu trả lời FAQ** trong gói dùng sản phẩm đầu Set 1 làm mặc định. Nội dung lấy từ `config/faq.yaml` - vẫn chờ duyệt.
4. Phase 0 vẫn chờ: page_id + token 14 Page, Meta App ID. Nên tạo client_id rclone riêng (quét đang chậm).

## Việc tiếp theo (chờ duyệt)

- **Phase 4:** lịch đăng (Scheduler) + đăng Reel và comment link qua Graph API v27.0 (Publisher), chạy DRY_RUN trước. Đăng thật cần page_id + token.
- Kênh điền Botcake: chủ shop kiểm chứng xem Botcake nhận file nhập hay không, rồi bật trong Cài đặt.
