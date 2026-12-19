# Bàn giao cho người phát triển tiếp - Reels Auto Poster v1.0.5

Ngày bàn giao: 19/12/2026. Bản mới nhất: **v1.0.5** (tag `v1.0.5`, commit `a52cbdb`).
Repo gốc: https://github.com/nct311/reel-auto-post (public, nhánh `main`).

Đọc theo thứ tự: file này → [README.md](README.md) (chạy, build, phát hành, Botcake) → [HUONG_DAN_CAI_DAT.md](HUONG_DAN_CAI_DAT.md) (góc nhìn người dùng) → `BAO_CAO_PHASE_*.md` (lịch sử từng giai đoạn).

## 1. Tool làm gì

App chạy trên máy Windows của chủ shop. Mỗi ngày tool tự đăng Facebook Reels lên nhiều Page. Clip lấy từ Google Drive. Link Shopee affiliate do chủ shop dán trong tool.

Luồng chính:
1. **Quét Drive** (`scanner.py`, `rclone_client.py`). Mỗi thư mục trên Drive là 1 Page. Tên clip theo mã ngày/buổi `D.M.S` (`codes.py`), ví dụ `16.12.1`. Đọc Drive chỉ bằng `rclone lsjson` / `copy`.
2. **Nhập link** (`links.py`, `linkdoc.py`). Chủ shop dán đoạn "Set 1 / Set 2 / Set 3" cho từng Page + mã ngày. Tool lấy tên sản phẩm (`shopee.py`) và đổi link rút gọn sang link dài để lưu (`caption_url`).
3. **Ghép clip + link** (`matcher.py`, `match_service.py`) chỉ bằng mã D.M.S + Page.
4. **Sinh nội dung** (`content.py`, `caption.py`): caption dưới 150 ký tự + hashtag, comment Set link, gói Botcake.
5. **Lên lịch** (`scheduler.py`): buổi sáng/tối theo `slots` của Page.
6. **Đăng** (`publisher.py`) theo **chế độ đăng của Page** (mục 2). Trước khi đăng, tool kiểm tra file video (`video_check.py`).
7. **Sau khi có post_id** (`publisher._after_finish`), tool làm lần lượt:
   - ghi lịch sử chống trùng;
   - kiểm tra Reel công khai;
   - đăng comment Set link (`cart_comment.py`);
   - đẩy Botcake (`botcake_push.py`, `botcake_api.py`);
   - nếu Page bật, theo dõi và trả lời bình luận 7 ngày (`comment_reply.py`).
8. **An toàn**: khôi phục sau mất điện (`recovery.py`), theo dõi sức khỏe/token (`health.py`), sao lưu SQLite (`backup.py`), log tự che bí mật (`logs.py`).

## 2. Hai chế độ đăng (chốt ngày 16/12/2026)

Chọn theo từng Page ở Cài đặt Page › **Chế độ đăng**. Lưu trong `pages.yaml` bằng cờ `browser_cart` (`false` = chế độ 1, mặc định; `true` = chế độ 2). Đổi chế độ chỉ đổi cờ này.

| | Chế độ 1 - API (mặc định) | Chế độ 2 - Trình duyệt |
|---|---|---|
| Code | `publisher.py` (đoạn `reels_start` / `reels_upload` / `reels_finish`) | `publisher._browser_try` → `browser_post.post_reel` |
| Caption | **Không có link Shopee**: `caption.api_caption()` chỉ bỏ dòng "Link mua giảm 20%: ..." | Đúng 1 link: dòng 2 = `Link mua giảm 20%: <link s.shopee.vn>` (`caption.post_caption`) |
| Link chính | - | `publisher._main_link()`: link đầu tiên của Set 1 đúng như đã dán (s.shopee.vn). Tool **không** tự tạo được link rút gọn |
| Biểu ngữ sản phẩm | Không có | Tùy chỉnh → nhập link → chờ tích xanh → tên "Link giảm 20%" → Lưu |
| Nhãn AI | Tham số `is_ai_generated` qua API | Bật công tắc "Thêm nhãn AI" ở màn hình Chia sẻ |
| Comment đầu + Botcake | Có | Có |

Chế độ 2 bị lỗi trước khi bấm Đăng: tùy cài đặt Page (`browser_banner_fail`), tool đăng thay qua API (caption không link) hoặc dừng hẳn bài đó. **Ngoại lệ**: không thấy công tắc nhãn AI (`AI_LABEL_SWITCH_NOT_FOUND`) thì luôn dừng, không đăng qua API.

## 3. Đăng qua trình duyệt - phần phức tạp nhất

Gồm `app/browser_post.py` (thao tác Playwright) và `app/browser_tpl.py` (ghi/phát lại mẫu thao tác).

- Mỗi via (tài khoản FB quản trị Page) có 1 hồ sơ Chromium riêng. Đăng nhập 1 lần bằng cửa sổ thật hoặc dán cookie. Tool **không** nhập mật khẩu, không vượt checkpoint/CAPTCHA, không giấu dấu hiệu tự động hóa.
- Đường vào mặc định: facebook.com → chuyển sang tư cách Page → `https://www.facebook.com/reels/create/` (setting `browser_entry`).
- Tool tìm nút theo **chữ hiển thị / nhãn / vai trò**, không theo tọa độ. Trước mỗi bước tool chờ trạng thái thật trên trang, không chờ mù. Video phải tải lên 100% (`PROGRESS_RE`) mới bấm bước tiếp.
- **Mẫu chung** (`browser_tpl:_shared` trong bảng `app_state`):
  - Lần chạy đầu khi chưa có mẫu: tool dừng ở bước caption. Chủ shop tự Tùy chỉnh / nhập link / đổi tên / Lưu rồi bấm Tiếp trong tool. Tool ghi lại thao tác (`RECORDER_JS` + `expose_binding`), tự bấm Tiếp, bật nhãn AI và bấm Đăng.
  - Mẫu chỉ được lưu **sau khi có post_id**. Nếu không lưu, Lịch sử ghi rõ lý do.
  - Mẫu chuẩn 9 bước: Thêm video → caption → Tùy chỉnh → URL `{main_link}` → Tên `{link_name}` → Lưu → Tiếp → Bật nhãn AI → Đăng.
  - Mẫu không lưu caption hay link. Chỗ trống được điền dữ liệu của từng bài.
  - Mẫu cũ thiếu bước nhãn AI tự được nâng cấp khi đọc (`with_ai_step`).
  - Mẫu hỏng (Facebook đổi giao diện) được đánh dấu `broken`. Lần chạy sau lại là lần đầu.
  - Page có mẫu riêng (`browser_mode: template`) thì dùng mẫu đó trước mẫu chung.
- Chống đăng trùng: tool ghi mốc "đã bấm Đăng" **trước** khi bấm. Sau khi bấm Đăng thì không bao giờ tự đăng lại qua API. Không thấy Reel mới thì đưa bài vào "cần kiểm tra".
- Ảnh chụp từng bước: `logs/browser_shots/<job_id>/`. Xem ảnh này đầu tiên khi có lỗi thật.

## 4. Dữ liệu và bí mật

| Ở đâu | Nội dung |
|---|---|
| `config/settings.yaml` | Cài đặt chung. Giá trị mặc định trong `app/config.py` (`DEFAULTS`) |
| `config/pages.yaml` | Danh sách Page + cài đặt từng Page |
| `config/page_tokens.json`, `via_apps.json`, `botcake_tokens.json`, `meta_app_secret.txt` | **Bí mật** - không có trong gói này |
| `data/app.db` | SQLite (WAL): `post_jobs`, `job_events` (Lịch sử), `post_links`, `app_state`... |
| `logs/` | Log xoay vòng + ảnh chụp trình duyệt |

Bản cài đặt để chương trình ở `%LOCALAPPDATA%\Programs\reels-auto-poster`, dữ liệu ở `%LOCALAPPDATA%\ReelsAutoPoster`.

**Gói bàn giao này không chứa** token, App Secret, key Botcake, cookie, database, log, video hay file build. Người nhận tự nhập token/key của mình trong app.

## 5. Chạy, test, build

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe -m playwright install chromium   # chỉ cần cho chế độ 2
.venv\Scripts\python.exe boot.py                            # http://127.0.0.1:8765
```

- **DRY_RUN mặc định bật**: chỉ mô phỏng, không đăng thật. Tắt trong Cài đặt khi đã sẵn sàng đăng thật.
- Test (36 file, mỗi file chạy độc lập, dùng HTTP giả, không gọi Meta/Drive/Botcake thật):
  ```powershell
  $env:PYTHONIOENCODING = "utf-8"; $env:RAP_NO_BROWSER = "1"
  .venv\Scripts\python.exe -m tests.test_browser_shared
  ```
  `tests.test_phase5` có bài đăng giả lập 3 ngày chạy 5-8 phút. Máy chậm có thể vượt giới hạn 5 phút trong file đó.
- Build bộ cài: `cd desktop; npm install; npm run dist`. Ra `desktop/dist/Setup ReelsAutoPoster.exe` + `ReelsAutoPoster.exe`. Máy build cần rclone trong PATH.
- Phát hành cập nhật:
  1. Tăng `app/version.py` và dòng `version` trong `desktop/package.json`.
  2. Chạy `tools/phat_hanh_ban_moi.py --out <thư mục releases> --notes "..."`.
  3. Nếu cần bản cài mới thì build bộ cài và tạo GitHub Release (tải lên `Setup.ReelsAutoPoster.exe`, `ReelsAutoPoster.exe`).

## 6. Quy tắc đang áp dụng (chủ shop đã chốt)

- Không đưa lên git: token, App Secret, key Botcake, cookie, `settings.yaml` / `pages.yaml`, SQLite, log, `.env`, video, file tạm. Repo đang **public**: test phải dùng ID affiliate giả.
- Log không bao giờ ghi token / cookie / key (`logs.py` tự che).
- Drive chỉ đọc (rclone `lsjson` / `copy`), không ghi hay xóa.
- Chỉ dùng endpoint có trong tài liệu chính thức (Meta Graph API, Botcake OpenAPI). Không đoán endpoint, không bịa field.
- Không bao giờ báo thành công giả (giỏ hàng, biểu ngữ, nhãn AI, mẫu đã lưu, đăng nhập).
- Không tự giải hay vượt xác minh của Facebook.
- Đăng bài công khai thật / tắt DRY_RUN là quyết định của chủ shop.

## 7. Việc còn mở / cần biết

- **Chưa kiểm chứng trên Facebook thật với v1.0.5:**
  - chế độ 1 (caption không link);
  - chế độ 2 với link s.shopee.vn (Facebook có hiện dòng Tùy chỉnh và biểu ngữ "Link giảm 20%" cho khách xem không);
  - nhãn "Nội dung AI".
  Các lần chạy trình duyệt mới chỉ được thử trên trang Facebook dựng lại ở máy.
- Giao diện Facebook hay đổi. Khi đó mẫu chung hỏng và lần sau tool dừng ở caption để ghi lại. Các regex nút nằm đầu `browser_post.py` (`NEXT_RE`, `POST_RE`, `CUSTOM_RE`, `SAVE_RE`, `AI_RE`, `AFFIL_RE`, `PRODUCT_ADDED_RE`...).
- Tool không tạo được link rút gọn s.shopee.vn. Shopee Affiliate chưa có API chính thức nào được dùng.
- Ngày 16/12/2026, bài 16.12.1 của HER DAILY LOOK có thể bị đăng 2 lần (chủ shop tự đăng trên Facebook, rồi tool đăng qua API ở bản cũ). Bản 1.0.3 trở đi đã chặn trường hợp này.
