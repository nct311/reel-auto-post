# Báo cáo Phase 6 - Đóng gói, Gửi Log, Cập nhật 1 chạm

Ngày: 07/12/2026 · Phiên bản: **0.6.0** · Chế độ: DRY_RUN, **chưa đăng Reel thật nào**.

## Tóm tắt

- Đã có đủ thành phần Phase 6:
  - `ReelsAutoPoster.exe` có icon.
  - `start_app.bat` mới.
  - Hướng dẫn cài rclone và tạo client_id riêng.
  - Nút **Gửi Log** và **Cập nhật** ở 3 chỗ: thanh trên, màn Nhật ký, màn Cài đặt.
- `test_phase6` đạt **13/13 PASS**. Trong đó có 1 test chạy thật: app bản cũ bấm Cập nhật, tự đóng và mở lại ở bản mới; sau đó phát hành 1 bản lỗi, app tự quay lui.
- **Tiêu chí qua Phase 6 chưa thể chốt trên server thật.** Brief yêu cầu "gửi log test nhận được mã tiếp nhận" từ **server Antigravity**, nhưng hiện chưa có địa chỉ `LOG_UPLOAD_URL` và `UPDATE_MANIFEST_URL`. Tôi đã kiểm bằng server mẫu chạy trên máy này. Khi Antigravity có server https, chỉ cần dán 2 địa chỉ vào Cài đặt là chạy.

## Đã làm

| Thành phần | File | Nội dung |
|---|---|---|
| Bản .exe | `ReelsAutoPoster.exe`, `launcher/` | Bấm đúp là chạy, giống `start_app.bat`. Biên dịch bằng trình biên dịch C# có sẵn trong Windows, không cài thêm gì. Đóng gói lại bằng `tools\build_exe.bat` |
| Icon | `launcher/app.ico` | Vẽ từ logo app (vòng vô cực xanh Meta + nút play), đủ cỡ 16-256 px |
| Bộ khởi động | `boot.py` | Chạy app. Sau Cập nhật thì tự mở lại; bản mới không khởi động được thì tự quay lui. Mất điện giữa lúc cài thì lần mở sau về trọn vẹn bản cũ. **Nút Cập nhật không bao giờ thay file này** |
| start_app.bat | `start_app.bat` | Lần đầu tự tạo môi trường Python. Không có mạng vẫn mở được app. Chạy qua `boot.py` |
| Gửi Log | `app/logsend.py` | Xem mục "Gửi Log" bên dưới |
| Cập nhật | `app/updater.py` | Xem mục "Cập nhật" bên dưới |
| Công cụ cho Antigravity | `tools/phat_hanh_ban_moi.py` | Tạo gói bản mới + `manifest.json` có mã SHA256 |
| Công cụ cho Antigravity | `tools/log_server_mau.py` | Server mẫu nhận log và phát bản cập nhật, để thử |
| Hướng dẫn cài đặt | `HUONG_DAN_CAI_DAT.md` | Cài Python, rclone, **tạo client_id Google riêng** (từng bước), cấu hình remote `muse-drive` (scope chỉ đọc), mở app, Gửi Log / Cập nhật, dữ liệu nằm ở đâu. Mở được ngay trong app từ thẻ Hỗ trợ |
| Phiên bản | `app/version.py` | Trước đây số phiên bản nằm trong `config/settings.yaml`, nên cập nhật xong vẫn hiện số cũ. Nay số phiên bản nằm trong code |

### Gửi Log (FR-18)

1. Bấm nút, app tự đóng gói các thứ sau thành 1 file `.zip`:
   - Log 7 ngày.
   - Lịch sử đăng, bài đăng 7 ngày, lỗi gần nhất.
   - Phiên bản app, hệ điều hành, phiên bản rclone.
   - Tên remote, cấu hình đã che, mã máy ẩn danh.
2. Che bí mật:
   - Che theo mẫu: `access_token=`, `EAA...`, `password`, `cookie`.
   - Che **theo đúng giá trị từng token đang có**.
   - Quét lại cả gói; còn sót bí mật thì **hủy gói, không gửi**.
   - File `page_tokens.json` không bao giờ nằm trong gói.
3. Gửi qua HTTPS. Thành công thì hiện **mã tiếp nhận**, kèm nút Chép mã.
4. Thất bại thì giữ nguyên gói, hiện **Thử lại** (gửi đúng gói cũ) và **Tải file log**.
5. Ô "Tự động gửi log khi có lỗi nghiêm trọng" **mặc định TẮT**. Khi bật, app gửi tối đa 1 lần/giờ.

### Cập nhật (FR-19)

1. App tự hỏi server khi khởi động và khi bấm nút. Nó chỉ hỏi, **không tự cài ngầm**.
2. Có bản mới thì nút hiện **chấm đỏ + số phiên bản**. Bấm vào để xem ghi chú thay đổi, rồi bấm **Cập nhật ngay**.
3. Các bước cài:
   - Tải gói, so **SHA256**; sai thì hủy, không cài.
   - Kiểm tra gói chỉ chứa phần chương trình.
   - Sao lưu SQLite và sao lưu chương trình hiện tại.
   - Chép bản mới, rồi app tự đóng và mở lại. Màn hình hiện "Đã cập nhật lên vX.Y.Z".
4. `config/` (Page, token, Page đã xóa), `data/` (SQLite, lịch sử), `logs/`, `backup/` **không bao giờ bị đụng**.
5. Đang có bài **Đang đăng** thì nút bị khóa. Trong lúc cài, app không bắt đầu bài mới; cài xong thì trả lại trạng thái cũ.

## Nghiệm thu mục 13

| Tiêu chí | Kết quả |
|---|---|
| (1) Gửi Log: server nhận gói đọc được, app hiện mã tiếp nhận, gói không có token/mật khẩu | **PASS với server mẫu**: nhận mã `LOG-...-001`; mở gói trên server, không thấy token (cả dạng EAA... lẫn dạng thường), mật khẩu, cookie. Gói tạo từ dữ liệu thật trên máy này cũng sạch (hiện chưa có token nào). **Chưa thử với server Antigravity thật** |
| (2) Ngắt mạng bấm gửi: báo thất bại, có Thử lại + Tải file log | **PASS**: gói được giữ; Thử lại gửi đúng gói cũ khi có mạng lại; Tải file log trả đúng file. Đã kiểm trên app thật: chưa có URL thì hiện đúng hộp thoại này |
| (3) Bản cũ bấm Cập nhật tự lên bản mới, đủ Page/cấu hình/lịch sử | **PASS** (chạy thật trên bản sao app): 0.6.0 → 9.9.0, app tự mở lại, banner đúng, `config/` giống từng byte, dữ liệu cũ còn nguyên |
| (4) Gói sai SHA256: app từ chối cài | **PASS**: không file nào bị đổi, không đặt trạng thái cài |
| FR-19: tự quay lui khi bản mới lỗi | **PASS** (chạy thật): bản 9.9.1 không khởi động được → tự về 9.9.0, báo "Cập nhật lên v9.9.1 lỗi ... Đã tự quay lui" |
| FR-19: khóa khi đang POSTING | **PASS** |
| Mục 16 ca 6: mất điện giữa lúc cài | **PASS**: mở lại thì về trọn vẹn bản cũ, kể cả file đang chép dở; không nửa mới nửa cũ |
| Toàn bộ test | **94/94 PASS**: Phase 0-6 = 4 + 10 + 19 + 14 + 15 + 19 + 13 |

## Cần Antigravity / chủ shop

1. **Server Antigravity** (https):
   - 1 địa chỉ nhận log, trả JSON `{"receipt": "LOG-..."}`.
   - 1 nơi đặt `manifest.json` + gói `.zip`, tạo bằng `tools/phat_hanh_ban_moi.py`.
   - `tools/log_server_mau.py` là mẫu đúng giao thức.
   - Dán 2 địa chỉ vào Cài đặt, rồi bấm Gửi Log 1 lần để lấy mã tiếp nhận thật.
2. **Tạo client_id Google riêng cho rclone sớm** (hướng dẫn mục 3). client_id dùng chung của rclone sẽ ngừng trong 2026, và hiện quét 14 Page mất khoảng 8 phút vì bị giới hạn tốc độ.
3. Vẫn còn từ trước:
   - page_id + token cho các Page.
   - Đăng 1 Reel test thật (Phase 4).
   - Hoàn tất đánh dấu lần đầu.
   - Soak 3 ngày thật (Phase 5).

## Giới hạn

- Bản `.exe` là bộ khởi chạy: vẫn cần Python 3.11 trên máy (lần đầu tự tạo `.venv`). Làm vậy để nút Cập nhật thay được code. Nếu đóng gói Python vào trong `.exe` thì mỗi lần cập nhật phải thay cả file lớn.
- Khi bản mới thêm thư viện, app tự chạy `pip install` lúc mở lại, nên lần đó cần mạng.
- Cập nhật chỉ thêm/thay file, không xóa file cũ mà bản mới bỏ đi. Các file đó không ảnh hưởng gì.
- Kiểm tra trên giao diện thật mới làm với các trường hợp "chưa có địa chỉ server". Hộp thoại "Có bản mới" và chấm đỏ được kiểm qua API trong test chạy thật, chưa xem bằng mắt.

## 3 điểm chưa kiểm chứng (nhắc lại)

1. **Nhãn AI** (`is_ai_generated`): chưa xác nhận trên Reel thật. App ghi `NEEDS_MANUAL_AI_LABEL` cho tới khi chủ shop bấm Xác nhận.
2. **Ghim comment:** Graph API không có lệnh ghim. Từ 08/12/2026 app không còn bước ghim tay; `PIN_AUTO_DONE` nghĩa là comment link là comment đầu tiên của Reel (đã kiểm qua API), không phải ghim thật.
3. **Botcake:** chỉ xuất gói, chưa kiểm chứng kênh điền thật.

## Thay đổi sau Phase 6 (08/12/2026, theo yêu cầu chủ shop)

**Cách thay thế việc gắn giỏ hàng:** Meta Graph API không có lệnh gắn giỏ hàng / liên kết sản phẩm cho Reels của Facebook Page; chỉ Instagram Shop có. Vì vậy app làm như sau:

1. **1 link chính duy nhất cho mỗi Reel:** link đầu tiên của Set 1 trong txt. Nếu Set 1 không có link thì lấy link đầu tiên của file.
2. **Caption:** dòng cuối riêng là `Link mua giảm 20%: <link chính>`. Caption chính (câu mở đầu + "👇 Đủ link ở bình luận" + 6 hashtag) vẫn dưới 150 ký tự; dòng link tính riêng. Ví dụ:
   ```
   Set đồ đi chơi cuối tuần xinh hết nấc, link ở comment nha
   👇 Đủ link ở bình luận
   #ShopeeVN #ShopeeFinds #ShopeeHaul #ThoiTrangNu #PhoiDo #OOTD
   Link mua giảm 20%: https://s.shopee.vn/...
   ```
3. **Comment ghim:** dòng đầu là đúng link chính đó với cùng tên `Link mua giảm 20%`, sau đó đủ các Set / link như cũ. (Từ 08/12 không còn ghim tay, xem phần dưới.)
4. App **không bịa link giỏ hàng** và **không gọi endpoint gắn sản phẩm** nào. Bước "Chờ gắn giỏ tay" thử ngày 08/12 đã bỏ: (bước "Đã ghim" cũng đã bỏ, xem phần dưới).
5. DB cũ tự được thêm cột `cart_status`; cột này không còn dùng cho bài mới.
6. Test: Phase 3 có 15 test, kiểm dòng link, giới hạn 150 ký tự tính riêng, dòng đầu comment trùng link caption, và trường hợp Set 1 không có link. Phase 4 kiểm không có lệnh gắn sản phẩm. Toàn bộ Phase 0-6 PASS.

Lưu ý: chữ "giảm 20%" do chủ shop chọn, app dán y nguyên cho mọi Reel. Chủ shop cần chắc mọi link chính đều thật sự có ưu đãi 20%. Nếu ưu đãi đổi, sửa `LINK_LABEL` trong `app/caption.py`, hoặc báo Antigravity để đưa thành ô trong Cài đặt.

## Bỏ hoàn toàn bước ghim tay (08/12/2026, theo yêu cầu chủ shop)

Tool tự làm hết, không còn bước nào cần chủ shop bấm sau khi Reel lên:

1. Reel có `post_id` → tool chờ ngẫu nhiên **5-10 giây** rồi tự đăng comment bằng token của chính Page đó. Dòng đầu comment là `Link mua giảm 20%: <link chính>` giống caption, bên dưới đủ các Set / link.
2. Đăng xong, tool đọc lại qua Graph API: `GET /{post_id}/comments?filter=toplevel&order=chronological&limit=1` (chỉ đọc).
   - Comment link là comment cấp 1 đầu tiên → trạng thái **`PIN_AUTO_DONE`** ("Đã đăng - comment link đứng đầu (đã kiểm)").
   - Đã có comment khác trước → **Đã đăng**, ghi chú "không đứng đầu". Không đăng lại, không chờ ai.
   - Meta chưa trả kết quả (thử 3 lần, mỗi lần cách 3 giây) → **Đã đăng**, ghi chú "chưa kiểm được vị trí". Không chờ ai.
3. Đã bỏ: nút "Đã ghim", cảnh báo và danh sách "Cần ghim comment tay" (tab Hàng chờ và báo cáo), dòng "Chờ ghim tay". Lịch đăng không bao giờ dừng vì chuyện ghim.
4. Không dùng giả lập trình duyệt, không gọi lệnh ghim nào (test Phase 4 quét mã để chắc điều này).

**Nói rõ:** Graph API không có lệnh ghim comment (`is_pinned` chỉ đọc). Vì vậy `PIN_AUTO_DONE` **không** có nghĩa comment đã được ghim trên Facebook. Nó chỉ có nghĩa comment link đang là comment đầu tiên, nên sẽ nằm trên cùng khi người xem xếp theo thứ tự cũ nhất. Facebook mặc định xếp "Phù hợp nhất", nên comment của người khác vẫn có thể hiện lên trước. Người xem vẫn có link ngay trong caption (dòng `Link mua giảm 20%`).

Nút **Xác nhận nhãn AI** vẫn còn (điểm 1 chưa kiểm chứng), nhưng không chặn lịch đăng.

Test: Phase 4 có 17 test, thêm các trường hợp: chờ 5-10 giây, comment đứng đầu → `PIN_AUTO_DONE`, không đứng đầu hoặc chưa kiểm được → Đã đăng mà không có bước tay, và bài sau vẫn đăng bình thường.

## Tự đánh dấu Đã đăng theo ngày cắt 7/12 ở lần chạy đầu (08/12/2026, theo yêu cầu chủ shop)

1. Khi chưa bấm **Hoàn tất đánh dấu lần đầu**, mỗi lần mở app và sau mỗi Page quét xong, tool đọc mã ngày D.M.S của từng clip. Clip có ngày **từ 7/12 trở về trước** tự ghi PostHistory nguồn **`AUTO_CUTOFF_7_12`** (không có post_id). Clip từ 8/12 trở đi giữ **Chưa đăng**.
   - Mã không có năm: tool lấy năm của ngày cắt (2026). Ngày không có thật (vd 31.11) hoặc tên không có mã thì không đoán, giữ Chưa đăng.
   - Mã thiếu buổi nhưng đọc được ngày (vd `25.10`) vẫn được đánh dấu nếu ngày <= 7/12.
2. Màn đánh dấu lần đầu có khung **"Tự đánh dấu theo ngày cắt 7/12"**: tổng số clip / folder, danh sách theo Page → folder ngày/buổi, mỗi folder có nút **Bỏ đánh dấu**. Trong cây clip, clip loại này ghi "Tự đánh dấu theo ngày cắt 7/12" và cũng có nút Bỏ đánh dấu.
3. Clip đã bỏ đánh dấu được ghi nhớ, lần quét sau **không tự tick lại**. Muốn đánh dấu lại thì tick tay như cũ (nguồn `MANUAL_FIRST_RUN`). Bài app đã đăng thật (`POSTED`) không bỏ được.
4. Sau khi bấm **Hoàn tất đánh dấu lần đầu**, tool không tự đánh dấu nữa; folder mới chờ đăng theo lịch.
5. DB cũ được tự nâng cấp bảng PostHistory để nhận nguồn mới, giữ nguyên dữ liệu (có test).
6. Ngày cắt nằm trong `settings.yaml` → `first_run_cutoff: 2026-12-07`.

**Đã chạy trên dữ liệu thật (08/12/2026):** 1093 clip / 972 folder của 14 Page được tự đánh dấu. Còn Chưa đăng: 14 clip ngày 8/12, 7 clip ngày 9/12 và 4 clip không có mã. Không clip nào sau 7/12 bị đánh dấu. Bản DB trước khi chạy đã sao lưu. Lịch đăng **vẫn khóa** cho tới khi chủ shop kiểm danh sách và bấm Hoàn tất.

Test: `tests/test_cutoff.py` 8 test (nâng cấp DB cũ, đúng ngày cắt, danh sách folder, bỏ đánh dấu không bị tick lại, không bỏ được bài đăng thật, dừng sau Hoàn tất, suy năm).

## Token Page dài hạn (08/12/2026, ghi đè cách lấy token trong brief)

Brief chỉ nói lấy token Page qua `/me/accounts`. Nếu gọi bằng token Graph API Explorer (ngắn hạn), token Page cũng chết sau 1-2 giờ. Nay app làm như sau, chạy phía máy này:

1. **Không nhận token dán tay nữa.** Ô "Token Page" trong popup Cài đặt Page đã bỏ; API cũng từ chối nếu có ai gửi token kiểu cũ.
2. **App Secret** chỉ đọc từ file `config/meta_app_secret.txt` (hoặc biến môi trường `META_APP_SECRET`). Giao diện không có ô nhập App Secret, chỉ hiện "đã có / chưa có". Gói Gửi Log che giá trị này.
3. Màn **Cài đặt > Token Page dài hạn**: dán User token ngắn hạn, bấm **Đổi token & lấy token Page**:
   - Bước 1: `GET /oauth/access_token?grant_type=fb_exchange_token` → User token dài hạn (~60 ngày). Token này **không được lưu**.
   - Bước 2: `GET /me/accounts?fields=id,name,access_token,tasks` (đi hết các trang kết quả) → token từng Page.
   - Page có `tasks` thiếu `CREATE_CONTENT` → báo "Page X thiếu quyền CREATE_CONTENT", không lưu.
   - Kiểm chứng từng token bằng `GET /debug_token` (access_token = `APP_ID|APP_SECRET`): phải hợp lệ, đúng App, đúng Page và `expires_at = 0`. Nếu `expires_at` khác 0 thì báo "Token ngắn hạn, làm lại bước đổi token", không lưu.
   - Chỉ token đạt hết mới ghi vào `config/page_tokens.json` (PAGE_TOKENS_JSON).
   - Khớp Page theo `page_id`. Page trong app chưa có `page_id` mà tên trùng đúng 1 Page Facebook thì app tự điền `page_id` (bảng kết quả ghi "tự điền theo tên"). Page Facebook không khớp được liệt kê kèm ID để chủ shop dán.
4. **Báo lý do token chết rõ ràng** (Cài đặt từng Page, bảng Page, đèn sức khỏe, lỗi bài đăng), không chỉ ghi chung "token hết hạn":
   - Đổi mật khẩu (mã phụ 460), gỡ app hoặc thu hồi quyền (458), mất vai trò trên Page (Meta báo role/admin), hết quyền đọc dữ liệu.
   - Quyền đọc dữ liệu (`data_access_expires_at`, khoảng 90 ngày không tương tác với app): app lưu ngày hết hạn lúc đổi token. Còn ≤ 14 ngày thì báo vàng, quá ngày thì báo đỏ "đăng nhập lại để cấp quyền".
   - Token dán tay kiểu cũ (chưa kiểm chứng dài hạn) báo vàng, kèm nhắc làm bước đổi token.

**Chưa kiểm chứng với Meta thật:** chưa có App ID, App Secret và token thật. Các mã lỗi 460/458 lấy theo tài liệu Meta. Trường hợp "mất vai trò" và "hết quyền đọc dữ liệu" được nhận ra theo nội dung lỗi Meta trả về, nên cần xem lại khi gặp lỗi thật.

Test: `tests/test_auth.py` 8 test (cần App Secret, đổi 2 bước dùng đúng token dài hạn, từ chối token ngắn hạn, thiếu CREATE_CONTENT, sai App, không lưu/không trả token, mức cảnh báo quyền đọc dữ liệu, phân loại lỗi 190, che bí mật trong log). Phase 4 cập nhật: lỗi 190 ghi đúng lý do.

## Nhiều via + giao diện gọn (08/12/2026)

### Nhiều via
- **Cài đặt > Token theo via** (thẻ đầu tiên của màn Cài đặt). Mỗi via 1 dòng: tên via, số Page đã lấy (kèm tên), ngày hết hạn token, trạng thái, các nút **Thêm token via này** / Đổi tên / Xóa. Thêm via mới bằng ô tên + nút **Thêm via**.
- **Hết hạn token** ghi 3 mốc: token Page (không hết hạn), quyền đọc dữ liệu tới ngày nào (còn bao nhiêu ngày), User token dài hạn tới ngày nào.
- **Thêm token via này**: đăng nhập Graph API Explorer bằng via đó, tạo User token đủ 4 quyền (`pages_show_list, pages_manage_posts, pages_read_engagement, pages_manage_engagement`), dán vào, bấm **Đổi token**.
  - Tool đổi sang token dài hạn rồi kiểm đủ 4 quyền. Thiếu quyền nào thì báo "Via X thiếu quyền: ..." và không lưu gì.
  - Gọi `/me/accounts`, kiểm chứng từng Page token như trước.
  - Chỉ thêm Page của via đó vào `page_tokens.json` theo page_id, **không xóa Page của via khác**.
- **Page do 2 via cùng quản lý:**
  - Via đang chạy tốt thì giữ Page đó ("giữ nguyên, không ghi đè").
  - Via cũ đã lỗi hoặc mất token thì Page chuyển sang via mới.
- **Báo lỗi có tên via:**
  - Thiếu `CREATE_CONTENT` → báo "Via X thiếu quyền CREATE_CONTENT trên Page Y", không lưu.
  - Page via từng giữ mà nay không còn trong `/me/accounts` → báo via không còn quản lý Page đó.
- **Via lỗi chỉ dừng Page của via đó:**
  - Token chết vì lý do của cả via (đổi mật khẩu, gỡ app, hết quyền đọc dữ liệu) → dừng **mọi Page của via đó**. Các via khác vẫn đăng.
  - Đổi token lại cho via đó là hết lỗi.
- **Quản lý Page** có cột **Via** cho từng Page.
- **Danh sách via** (không chứa token) lưu trong SQLite. Bản cũ có sẵn token được tự gom vào "Via 1" để đổi tên.

### Giao diện gọn
- **Menu còn 4 mục:** Quản lý Page, Hàng chờ Đăng, Lịch sử, Cài đặt. Nhật ký và tài nguyên máy nằm cuối màn Lịch sử.
- **Bảng Page:** mỗi Page 1 dòng gồm tên Page (kèm folder, buổi), Via, Token, nút **Cài đặt**, nút **Bật/Tắt đăng** (lưu ngay).
  - Buổi Sáng/Tối, Botcake, page_id, Xóa Page chuyển vào popup Cài đặt.
  - Đã bỏ: thanh tick hàng loạt, Chỉ Sáng / Chỉ Tối / Mặc định gốc, Lưu cấu hình ngày, cột Clip.
- **Báo cáo ngày** còn 3 số: **Đã đăng, Đang chờ, Lỗi**.
  - Số Lỗi bằng đúng số dòng của danh sách **Bài bị giữ / lỗi**.
  - Mỗi dòng có nút **Thử lại**, trừ bài đã quá khung giờ, vì không đăng bù.
  - Đã bỏ số DRY_RUN, Bị giữ, Lỡ khung giờ, Kế hoạch.
- **Hàng chờ Đăng:**
  - Thẻ đầu tiên là **Đăng ngay**: chọn clip sẵn sàng rồi bấm. Mở màn là tự ghép clip - txt.
  - Đã bỏ nút Tạo bài từng dòng, Chạy lịch ngay, các ô số trùng.
  - Thử lại chỉ còn ở Lịch sử.
- **Nút không còn trùng:** Gửi Log / Cập nhật chỉ còn trên thanh đầu trang. Kiểm tra dữ liệu ban đầu (Phase 0) thu gọn ở cuối Cài đặt.

Test: `tests/test_vias.py` 7 test.
- 2 via × 2 Page: mỗi via chỉ lấy Page của mình, Page chung giữ cho via đang chạy, thiếu quyền / thiếu CREATE_CONTENT báo tên via + tên Page.
- Đăng thử 1 bài mỗi via: Reel và comment lên đúng Page bằng đúng token của via đó.
- Via A đổi mật khẩu: cả 2 Page via A dừng, via B vẫn đăng; đổi token lại thì chạy lại.
- Báo cáo 3 số và Thử lại; xóa via chỉ xóa token của via đó; kiểm tra giao diện.

**Chưa thử với Meta thật:** việc đăng thử mỗi via chạy với Meta giả lập. Cần chủ shop đổi token bằng 2 via thật và đăng 1 Reel mỗi via.

## Sửa lỗi comment (#12) singular statuses API is deprecated (08/12/2026)

- **Nguyên nhân thật:** tool đã gọi đúng `POST /v27.0/{id}/comments`, nhưng `id` sai.
  - `GET /{video_id}?fields=post_id` trả post_id **trần**, ví dụ `122128550799487480`, không có tiền tố Page.
  - Meta hiểu ID trần đó là "status" kiểu cũ nên báo mã 12.
  - Bài lỗi thật: Tủ Đồ Nàng Thơ 8.12.2.
- **Đã sửa:**
  - Comment luôn đăng lên ID đầy đủ: `POST https://graph.facebook.com/v27.0/{page_id}_{post_id}/comments`, body `message=<comment>` + token Page. Không gọi `/statuses`, không `POST /{id}`.
  - post_id lưu vào Lịch sử cũng là ID đầy đủ. Meta chưa trả post_id thì dùng `{page_id}_{video_id}`.
  - Tool không bao giờ gửi comment lên ID trần, video_id riêng lẻ hay uploadSessionId (báo `COMMENT_BAD_TARGET`).
  - Comment và kiểm comment đứng đầu không dùng Graph API cũ hơn v27.0.
  - Lỗi mã 12 (nếu còn) báo rõ là `META_DEPRECATED_ENDPOINT`.
  - Bài cũ đã lưu post_id trần được ghép lại ID đầy đủ khi bấm **Thử lại**.
- **Test:** `tests/test_comment_endpoint.py` 6 test, chặn ở tầng mạng để xem đúng URL / body gửi đi.
  - Dùng lại đúng dữ liệu bài lỗi thật: comment đăng sau 5-10 giây, không còn mã 12, trạng thái `PIN_AUTO_DONE`.
  - Các test Phase 4/5 và test nhiều via đổi sang post_id trần dạng số như Meta thật.

**Chưa thử với Meta thật:** cần đăng 1 Reel thật để xác nhận.

## Màn Lịch sử: Bài đăng thành công + Nhật ký thu gọn (08/12/2026)

- **Khối "Bài đăng thành công"** nằm ngay dưới 3 số Đã đăng / Đang chờ / Lỗi, mặc định mở, có nút Thu gọn / Mở rộng.
  - Mỗi dòng gồm: giờ đăng, Page, mã bài, post_id đầy đủ, comment (`PIN_AUTO_DONE` / `COMMENT_POSTED` / `COMMENT_FAILED`), nhãn AI (đã xác nhận hay chưa), nút **Mở Reel** (mở tab mới) và **Sao chép link**.
  - Lọc theo Page và theo ngày.
  - Chỉ hiện bài đăng thật có post_id thật. Không hiện bài DRY_RUN, đang đăng, lỗi, hay chưa có post_id.
  - Link Reel có dạng `https://www.facebook.com/reel/{video_id}`.
  - Khối tự thêm dòng khi có bài đăng xong (làm mới theo dấu thay đổi, tối đa 5 giây/lần).
- **Nhật ký:**
  - Mặc định thu gọn còn 5 dòng mới nhất. **Mở rộng** để xem tối đa 300 dòng, **Thu gọn** là ẩn lại ngay.
  - Bấm 1 dòng để xem đầy đủ Nội dung + Cách xử lý, bấm lại để thu gọn. Bảng chính chỉ hiện 1 dòng mỗi log.
  - Có ô tick ẩn/hiện cột Mức, Mã, Cách xử lý. Ô tìm kiếm lọc theo mã lỗi, nội dung, tên Page.
  - Vùng Nhật ký cao cố định 380px, cuộn riêng bên trong, tiêu đề cột đứng yên khi cuộn.
- **Kiểm tra trên bản sao dữ liệu thật** (DRY_RUN, không token):
  - Thu gọn / mở rộng / bấm dòng / ẩn cột / tìm kiếm chạy đúng.
  - Khối Bài đăng thành công hiện đúng Reel thật duy nhất (Her Daily look 8.12.2).
  - Thêm 1 bài đăng xong vào bản sao → khối tăng lên 2 dòng sau ≤ 5 giây.
  - Không có lỗi console.

Test: `tests/test_history_ui.py` thêm 2 test (lọc đúng bài, ID đầy đủ cho post_id trần, bộ lọc Page / ngày, giao diện thu gọn).

## Lỗi comment #12 vẫn còn sau khi sửa (08/12 16:23) - nguyên nhân: app chạy bản code cũ

- App mở lúc 15:52, bản sửa comment lưu lúc 16:07. Python không tự nạp lại code, nên lần bấm Thử lại lúc 16:23 vẫn gửi ID trần → Meta trả lại mã 12.
- Đã kiểm với Meta thật (GET, chỉ đọc, không đăng gì), bài 8.12.2 của Her Daily look:
  - `GET /v27.0/122128550799487480` → lỗi (#12) singular statuses.
  - `GET /v27.0/1261999110338418_122128550799487480` → OK, `permalink_url = facebook.com/reel/1512681150788201`. Link "Mở Reel" đúng dạng.
- Trong code không còn gọi `/statuses` và không POST thẳng `/{post_id}`. Comment chỉ đi qua `POST /v27.0/{page_id}_{post_id}/comments` với `message`. `graph_version` trong Cài đặt là v27.0; nếu đặt thấp hơn thì tool vẫn tự ép lên v27.0.
- Thêm cảnh báo "App đang chạy bản code cũ" kèm nút **Khởi động lại app** (`/api/restart`, mở lại qua boot.py). Không cho mở lại khi đang có bài đăng dở. Test: test_comment_endpoint test 7.
- Bản đang chạy hiện tại chưa có cảnh báo này, nên lần này phải tắt app rồi mở lại bằng tay một lần.

## Tên hiển thị link chính "Link mua giảm 20%" (08/12)

- Đã tìm trong tài liệu Graph API: cả lệnh đăng Reel (`video_reels` finish: `description`, `video_state`…) lẫn lệnh comment (`message`, `attachment_*`) đều **không có trường đặt tên cho link**. Thẻ xem trước link ("@cherryorder [CÓ SẴN] Áo Len Lông Thỏ…") do Facebook tự lấy từ trang Shopee; đã đọc từ Meta thật ở comment bài 8.12.2. Tool không gọi tham số nào không có trong tài liệu.
- Cách thay thế đã làm:
  - **Dòng đầu tiên của caption** là `Link mua giảm 20%: <link chính>`. Trước đây dòng này nằm cuối caption. Dòng link vẫn tính ngoài 150 ký tự của caption chính.
  - **Dòng đầu tiên của comment** là đúng dòng đó, như trước.
  - Link chính là link đầu tiên của Set 1 trong txt.
  - Bài đã ghép trước đó: lúc đăng, tool tạo lại caption theo mẫu mới. Ngoài ra `link_first()` chuyển dòng "Link mua giảm 20%" lên đầu cho cả caption và comment.
  - Log mỗi lần đăng có dòng `LINK_LABEL … chỉ là dòng chữ; thẻ xem trước link do Facebook lấy từ Shopee, tool KHÔNG đổi tên thẻ đó`. Log không ghi là đã đổi được tên xem trước.
- Test: Phase 3 có 16 test (thêm test link_first), Phase 4 có 18 test (thêm test caption gửi Meta và comment có dòng link đầu tiên, log không nhận đã đổi tên).
- Chưa kiểm: chưa đăng Reel thật theo mẫu mới. Thẻ xem trước dưới comment vẫn sẽ mang tên sản phẩm Shopee. Việc này nằm ngoài khả năng của API.

## Lịch sử: Xóa dòng / Đăng lại / Xóa tất cả (08/12)

- **Xóa** (mọi dòng, trừ bài Sẵn sàng / Đang đăng / Chờ thử lại):
  - Hộp xác nhận "Xóa dòng log này? Chỉ xóa hiển thị trong app, không xóa Reel đã đăng trên Facebook".
  - Bấm Đồng ý thì xóa dòng trong `post_jobs` và `job_events`, dòng biến mất ngay, 3 số Báo cáo ngày tính lại.
  - Không gọi Meta. Bảng chống trùng `post_history` được **giữ nguyên**: xóa log của bài đã đăng không làm clip đó bị đăng lại.
- **Xóa tất cả**: xác nhận 1 lần, xóa mọi dòng đang khớp bộ lọc, bỏ qua bài Đang chờ / Đang đăng và báo số dòng được giữ lại. Các dòng "Lỡ khung giờ" trong danh sách Lỗi là kế hoạch ngày, không phải dòng Lịch sử, nên không bị xóa.
- **Đăng lại** (chỉ hiện ở Đã hủy, Lỗi, Đã đăng - comment lỗi):
  - Đã hủy / Lỗi: đọc lại đúng mã đó trên Drive (chỉ lsjson), yêu cầu cùng clip, rồi tạo **bài mới** đi qua luồng đăng thường. Dòng cũ giữ nguyên, dòng mới có post_id mới.
  - Đăng lại bị từ chối khi clip đã đăng thành công, khi clip trên Drive đã đổi, hoặc khi bài lỗi sau lúc đã gửi lệnh đăng (Reel có thể đã lên).
  - Đã đăng - comment lỗi: Reel đã có trên Page nên **chỉ đăng lại comment**. Đăng lại cả Reel sẽ thành bài trùng.
- Test: `tests/test_history_actions.py` có 7 test, tất cả qua.
- Đã kiểm trên bản sao dữ liệu thật (DRY_RUN, không có token, đã xóa sau khi kiểm):
  - Xóa 1 dòng thì dòng biến mất ngay.
  - Xóa tất cả thì số "Đã đăng" về 0.
  - Đăng lại dòng Đã hủy 8.12.2 của Tủ Đồ Nàng Thơ bị từ chối đúng, vì clip đó đã đăng.
- Chưa kiểm: Đăng lại một bài Lỗi thật trên Facebook.

## Giao diện gọn (08/12)

- **Hàng tổng quan** ở đầu cả 4 màn:
  - Gồm "Hôm nay" và 3 số **Đã đăng / Đang chờ / Lỗi**. Chọn được ngày khác.
  - Bên dưới là **Cần xử lý**, chỉ hiện khi có lỗi thật. Mỗi bài 1 dòng ngắn có nút Thử lại; bấm dòng mở chi tiết (nội dung lỗi, cách xử lý, mã).
  - Tự cập nhật trong tối đa 5 giây, ở mọi màn.
  - Cảnh báo Dừng khẩn cấp, token lỗi và Meta giới hạn tốc độ chỉ hiện ở đây, và chỉ khi có.
- **"Lỡ khung giờ" không còn tính là Lỗi**: buổi lỡ vì app tắt không đăng bù được nên không có việc gì để xử lý. Vẫn xem được ở Hàng chờ › Lịch đăng hôm nay.
- **Bỏ**:
  - 2 ô số ở Quản lý Page;
  - các đoạn giải thích dài;
  - cột Comment / Nhãn AI và cột "Lỗi + cách xử lý" ở bảng Lịch sử;
  - nút "Mốc thời gian" (bấm dòng để xem);
  - gợi ý "Thử lại ở Lịch sử";
  - 2 dòng cố định ở cột trái.
- **Gộp**:
  - Cảnh báo dữ liệu Drive vào Lịch sử.
  - Thử bộ đọc txt và Tài nguyên máy vào Cài đặt.
  - Hàng chờ chỉ còn bảng "Bài hôm nay"; toàn bộ lịch sử xem ở màn Lịch sử.
- **Mọi khối đều Thu gọn / Mở rộng**, có tổ chức như sau:
  - Mặc định thu gọn; tiêu đề khối có số đếm, nên khi thu gọn vẫn biết bên trong có gì.
  - App nhớ khối nào đang mở trên máy này.
  - Bảng dài có chiều cao cố định (380–420px), cuộn bên trong, dòng tiêu đề bảng luôn hiện.
- **Mỗi dòng bảng** chỉ còn: giờ, Page, mã, trạng thái, post_id, nút. Lỗi hiện 1 dòng rút gọn màu đỏ, bấm dòng mới mở chi tiết.
- **Nhật ký**:
  - Mặc định chỉ hiện Cảnh báo + lỗi, bỏ INFO.
  - Dòng trùng liên tiếp được gộp, hiện kèm "×n".
- **Màu và nút**:
  - Nền #F0F2F5, thẻ trắng, nút chính #0866FF, lỗi đỏ, thành công xanh lá; bỏ màu vàng ở nhãn và chữ.
  - Chỉ 3 kiểu nút: chính, phụ, nguy hiểm.
- **Sửa thêm**: các test trước đây ghi log giả ("Page 10", "Page 14"…) vào `logs/app.log` thật. Nay test ghi vào thư mục tạm (`RAP_LOG_DIR`). Những dòng giả đã ghi trước đó vẫn còn trong file log cũ.
- Test: test_history_ui có 6 test (thêm test giao diện gọn), test_vias sửa lại phần Lỡ khung giờ. Toàn bộ test qua.
- Đã xem trên bản sao dữ liệu thật (DRY_RUN, không có token, đã xóa sau khi kiểm), khổ 1366×800:
  - Mở app thấy ngay 3 số. Cả 4 màn vừa 1 màn hình khi các khối thu gọn.
  - Thêm 1 bài lỗi thì trong 5 giây số Lỗi lên 1 và hiện 1 dòng Cần xử lý.
  - Bấm dòng ở bảng thì mở chi tiết.

## App desktop (ReelsAutoPoster.exe - Electron)

**Đã làm**
- `ReelsAutoPoster.exe` là 1 file portable (Electron 45), mã nguồn ở `desktop/` (`main.js`, `splash.html`), đóng gói bằng `tools\build_exe.bat`.
  - Bấm đúp là mở cửa sổ app riêng: icon vô cực xanh ở thanh tác vụ, đủ nút thu nhỏ / phóng to / đóng, không có thanh menu.
  - Trong lúc server lên, cửa sổ hiện màn chờ.
- Server chạy ẩn bên trong:
  - Exe tự chạy `.venv\Scripts\python.exe boot.py`, không hiện cửa sổ đen, với `RAP_NO_BROWSER=1` nên không bao giờ mở tab trình duyệt.
  - Lần đầu chưa có `.venv`: exe tự tạo môi trường và cài thư viện.
  - Log của vỏ desktop ghi ở `logs/desktop.log` và `logs/desktop_server.log`.
- Đóng cửa sổ = tắt server:
  - Exe gọi `POST /api/app/quit` (mới); server ghi `APP_QUIT`, đánh dấu tắt sạch rồi thoát.
  - Đang có bài POSTING thì exe hỏi "Ở lại / Vẫn thoát".
  - Sau 8 giây server chưa tắt thì exe dừng cả cây tiến trình (taskkill /T).
  - Mở lại: server đọc SQLite và chạy tiếp lịch, có khôi phục bài dở như cũ.
- Khay hệ thống: bấm trái = Mở app. Bấm phải = Mở app / Dừng lịch (đổi thành "Chạy lại lịch") / Thoát.
  - "Dừng lịch" dùng đúng cơ chế Dừng khẩn cấp có sẵn (`/api/publisher/stop`). Cơ chế này lưu trong SQLite nên vẫn giữ sau khi mở lại app, giống nút trên giao diện.
- Link ra ngoài (Mở Reel, Facebook, Shopee) mở bằng trình duyệt mặc định; link nội bộ mở trong cửa sổ app.
- App chỉ chạy 1 bản: mở exe lần 2 thì chỉ đưa cửa sổ đang có lên trước.
- Nút Khởi động lại / Cập nhật trong app vẫn chạy qua `boot.py`: server tắt rồi lên lại, cửa sổ giữ nguyên.
- Cập nhật KHÔNG thay `ReelsAutoPoster.exe` và `desktop/` (đưa vào PROTECTED của `boot.py`). Lý do: exe nặng ~375 MB và đang là chương trình chạy `boot.py`.
- Đã xóa bản cũ: exe C# 16 KB (chạy `start_app.bat` trong cửa sổ đen) và `launcher/ReelsAutoPoster.cs`.
  - `start_app.bat` vẫn giữ để dự phòng.

**Vì sao exe 375 MB:** đóng gói không nén. Bản nén chỉ 110 MB nhưng mỗi lần mở phải giải nén, nên 24 giây mới hiện cửa sổ; bản không nén hiện cửa sổ sau 4,7 giây.

**Đã kiểm**
- `tests/test_desktop.py` (4 test):
  - quit tắt sạch và hỏi lại khi đang đăng;
  - Cập nhật không thay exe;
  - vỏ desktop có đủ menu khay, không mở trình duyệt, cú pháp JS hợp lệ;
  - bản thứ 2 không mở trình duyệt.
- Chạy lại Phase 6, comment_endpoint, history_ui, history_actions: tất cả PASS.
- Exe thật trên bản sao dữ liệu (DRY_RUN, cổng 8799, không token):
  - cửa sổ mở đúng, không có tab trình duyệt;
  - tự kiểm khay: Dừng lịch → log `EMERGENCY_STOP ON`, menu đổi "Chạy lại lịch", bấm lại → `OFF`; Mở app hiện lại cửa sổ đang thu nhỏ;
  - Thoát và nút X → `APP_QUIT`, `APP_STOP clean_shutdown=true`, không còn tiến trình python nào, cổng được nhả.
- Exe thật trong thư mục thật (09:12 ngày 09/12):
  - server lên sau ~24 giây, lần này gồm cả khôi phục vì lần trước app tắt bằng cửa sổ đen (`unclean=True`);
  - DRY_RUN tắt, lịch chạy;
  - bấm Khởi động lại: server tắt rồi lên lại sau vài giây, cửa sổ giữ nguyên.

**Chưa kiểm**
- Chưa đăng Reel thật qua exe mới. Hôm nay buổi sáng Her Daily look báo NO_CLIP; buổi tối đã xếp 19:03. Bài đó (hoặc chủ shop bấm Đăng ngay) là lần thử thật.
- Menu khay đã kiểm bằng cách gọi đúng các hàm của menu, chưa bấm chuột thật vào icon khay.
- Exe chưa ký số, nên lần đầu Windows SmartScreen có thể hỏi; chọn "More info → Run anyway".

## Bỏ file txt trên Drive - Nhập link trực tiếp trong tool (09/12/2026)

**Đã làm**
- Đã xóa bộ đọc txt và toàn bộ bước ghép clip với txt:
  - xóa `app/txt_parser.py`, 3 vị trí tìm txt, tải txt bằng rclone copy, cache txt (bảng `txt_cache` bị DROP);
  - xóa endpoint `/api/parse-txt`, khung "Thử bộ đọc txt", thư mục `mau_txt/`.
- Clip vẫn quét trong `.done` theo mã ngày/buổi như cũ. Mỗi Page tốn 2 lệnh `lsjson` chỉ đọc, không tải file nào. File txt còn sót trên Drive bị bỏ qua.
- Khung **Nhập link** ở đầu màn Hàng chờ (mặc định mở):
  - chọn Page + ngày + buổi, dán 1 link Shopee, bấm Lưu link (hoặc Enter);
  - bảng bên dưới liệt kê mọi Page × buổi của ngày đó: Chờ link / Sẵn sàng đăng, hoặc trạng thái bài nếu đã tạo bài.
- Khi lưu (`app/links.py`):
  1. Chỉ nhận link Shopee (shopee.vn, s.shopee.vn, shope.ee). Mã phải dạng D.M.1 hoặc D.M.2.
  2. Tự lấy tên sản phẩm (`app/shopee.py`):
     - đi theo chuyển hướng của link rút gọn tới đường dẫn `shopee.vn/<Tên-sản-phẩm>-i.<shop>.<item>` và đọc tên ngay ở đó, không tải trang sản phẩm;
     - rút gọn tên ~28 ký tự cho caption (bỏ [CÓ SẴN]…).
     - Không lấy được tên (mất mạng / link không có tên) thì báo rõ và caption dùng tên chung, không bịa tên.
  3. Lưu SQLite, bảng `post_links`.
  4. Tự sinh caption theo đúng mẫu cũ:
     - dòng đầu "Link mua giảm 20%: <link>";
     - caption chính dưới 150 ký tự + 6 hashtag (3 cố định + 3 theo danh mục Page);
     - câu mở đầu không trùng trong ngày.
     - Comment: dòng đầu cùng link, sau đó tên sản phẩm + link.
  5. Báo lịch kiểm tra lại buổi đó ngay, không chờ 30 phút.
- Trạng thái:
  - có clip, chưa link → **Chờ link** (lịch ngày ghi WAIT_LINK; "Cần xử lý" hiện nút **Dán link** dẫn thẳng tới khung nhập);
  - có link → **Sẵn sàng đăng** → tới giờ tự tạo bài và tự đăng như cũ.
  - Đổi link trước giờ đăng thì caption/comment/gói Botcake được làm lại theo link mới.
- Gói Botcake dựng từ đúng link đó (1 sản phẩm).

**Đã kiểm**
- `tests/test_links.py` (5 test):
  - lấy tên từ link (chỉ đi theo chuyển hướng); không có mạng thì không bịa tên;
  - từ chối link không phải Shopee và mã sai;
  - caption < 150 ký tự + 6 hashtag, lưu SQLite;
  - Chờ link ↔ Sẵn sàng đăng;
  - trọn chuỗi lịch: có clip chưa link → WAIT_LINK + nút Dán link → dán link → tự tạo bài → tự đăng (DRY_RUN) với đúng caption, không lệnh nào đọc txt;
  - không còn bộ đọc txt.
- Viết lại Phase 1/2/3 theo luồng link; sửa Phase 5, vias, history_ui. Tất cả bộ test PASS.
- Trên bản sao dữ liệu thật (DRY_RUN, không token), dán `https://s.shopee.vn/8AY8dXcCzL` cho Her Daily look 9.12.2:
  - tên lấy được "Chân Váy Nữ Dáng Ngắn Xếp Ly";
  - caption 125 ký tự, 6 hashtag;
  - dòng 9.12.1 (đã đăng sáng nay) hiện đúng "Đã đăng - comment lỗi" chứ không phải "Chờ link".

**Chưa kiểm**
- Chưa đăng Reel thật bằng link dán trong tool: app thật đang tắt (chủ shop đóng lúc 09:26). Mở lại app, dán link cho bài kế tiếp; bài tự đăng đúng giờ (vd Her Daily look 9.12.2 lúc 19:03).
- Chưa xóa txt trên Drive: tool không ghi/xóa Drive (chỉ lsjson/copy). Tool đã bỏ qua txt nên xóa hay để đều được; nếu muốn xóa thì chủ shop xóa tay.
- Thấy thêm: bài thật 9.12.1 Her Daily look đăng lúc 09:22 nhưng comment lỗi (400, mã 100/33 "Object … does not exist"), chỉ 8 giây sau khi Reel lên - nhiều khả năng Reel chưa xử lý xong. Bấm "Đăng lại comment" để thử lại. Chưa sửa.

## Comment tự thử lại khi Reel chưa sẵn sàng (09/12/2026)
- Lỗi thật 9.12.1 Her Daily look:
  - Meta trả 400 mã 100/33 "Object … does not exist" cho comment gửi 8 giây sau khi Reel lên.
  - Nghĩa là Reel chưa xử lý xong, không phải lỗi quyền.
- Đã sửa:
  - Gặp đúng lỗi này thì bài chuyển "Chờ thử lại" (COMMENT_NOT_READY).
  - Tool tự gửi lại comment sau 30 giây, 1, 2, 5, rồi 10 phút. Chỉ gửi lại comment, không đăng lại Reel.
  - Hết 5 lượt mới báo "Đã đăng - comment lỗi".
  - Bấm "Đăng lại comment" thì đếm lại từ đầu.
  - Lượt chờ: `comment_not_ready_delays_sec` (cột mới `comment_wait_tries`, tự thêm vào DB cũ).
- Đã kiểm: `test_comment_waits_when_reel_not_ready_100_33` (Phase 4, 19 test PASS).
- Chưa kiểm trên Meta thật. Bài 9.12.1 cũ vẫn ở trạng thái comment lỗi: bấm "Thử lại" ở "Cần xử lý" để gửi lại comment.

## Lược bỏ 6 phần giao diện (09/12/2026)
- Đã xóa hẳn code, không chỉ ẩn:
  - Cảnh báo dữ liệu Drive: khung trong giao diện và phần tạo cảnh báo ở matcher/match_service. Clip đặt tên sai mã vẫn bị bỏ qua, không đăng.
  - Clip - txt theo ngày: khung ghép. Ô chọn bài của "Đăng ngay" vẫn giữ.
  - Nhật ký: khung và `/api/logs`. Hàm đọc log vẫn giữ vì gói "Gửi Log" cần.
  - Thử bộ đọc txt: đã xóa trước đó.
  - Tài nguyên máy: khung và `/api/resources`. Việc đo RAM nền vẫn giữ cho Sức khỏe hệ thống.
  - Kiểm tra dữ liệu ban đầu: khung, `app/phase0.py`, `/api/phase0`, `/api/test/drive`, `/api/test/tokens`, `/api/pages/import-drive`.
- Còn lại:
  - menu: Quản lý Page / Hàng chờ Đăng / Lịch sử / Cài đặt;
  - Lịch sử: Bài đăng thành công, Tất cả bài;
  - Cài đặt: Token theo via, Sức khỏe hệ thống, Cài đặt chung, Sao lưu & khôi phục.
- Mất theo: gói Botcake chỉ xem/tải được trong khung "Clip - link theo ngày" nên không còn nút trên giao diện. Code xuất gói vẫn còn.
- Đã kiểm:
  - `tests/test_ui_trim.py`: menu và khối đúng danh sách, không còn chữ/ID/API của 6 phần;
  - toàn bộ bộ test PASS;
  - mở bản sao (DRY_RUN, không token): 4 màn không còn 6 phần, Nhập link / Đăng ngay / Token theo via hiện bình thường, không lỗi console.

## Bản cài đặt Setup ReelsAutoPoster.exe (09/12/2026, v0.7.0)
- `Setup ReelsAutoPoster.exe` (~116 MB) ở thư mục gốc. Đóng gói lại bằng `tools\build_exe.bat`.
- Cài cho người dùng hiện tại, không cần Admin:
  - chương trình ở `%LOCALAPPDATA%\Programs\reels-auto-poster`;
  - icon Desktop + Start Menu;
  - mục gỡ trong Settings › Apps.
- Dữ liệu ở `%LOCALAPPDATA%\ReelsAutoPoster`, tách khỏi chương trình.
  - Lần mở đầu app hỏi chuyển dữ liệu từ thư mục cũ (`Downloads\reel-auto-post`): config, data, backup, exports. Thư mục cũ giữ nguyên.
- Cập nhật:
  - chạy Setup mới đè lên: chỉ thay code; cấu hình đã lưu không bị ghi đè;
  - nếu nút Cập nhật trong app đã cài bản mới hơn thì giữ bản đó.
  - Gỡ cài đặt thật (không phải cập nhật) mới xóa dữ liệu.
- Chạy cùng Windows: tick ở menu khay, lần đầu bật sẵn. Khởi động máy thì app chạy ẩn ở khay (`--hidden`) và chạy lịch.
- Bộ cài không chứa token, App Secret, pages.yaml, settings.yaml, SQLite (`stage_program.js` chặn khi build).
- Bản portable `ReelsAutoPoster.exe` cũ đã xóa.
- Đã kiểm (`tests/test_installer.py` 4 test + chạy thật trên máy):
  1. Setup /S: có icon Desktop/Start Menu trỏ đúng exe, có mục gỡ v0.7.0.
  2. Mở exe đã cài trên dữ liệu thử (bản sao DRY_RUN, không token, cổng 8799):
     - chuyển dữ liệu → tạo Python → cửa sổ app hiện đủ 14 Page / lịch sử;
     - ghi khóa Run `--hidden`;
     - đóng cửa sổ tắt sạch server (APP_STOP clean_shutdown=true).
  3. Cài đè (cập nhật): file trong thư mục dữ liệu còn nguyên.
  4. Gỡ: xóa thư mục cài đặt, thư mục dữ liệu, cache Electron, icon Desktop/Start Menu, khóa Run, mục gỡ.
  5. Cài lại bản cuối cho chủ shop, chưa mở.
- Chưa kiểm:
  - mở bằng icon trên dữ liệu thật (sẽ hỏi chuyển dữ liệu và chạy lịch đăng thật);
  - tự chạy sau khi khởi động lại máy thật;
  - máy chưa có Python 3.11 (Setup không kèm Python; cần cài Python + rclone như hướng dẫn).

## Nhập link dạng Set 1/2/3 (09/12/2026, v0.7.1)

**Đã làm**
- Form Nhập link: ô dán 1 link được thay bằng 1 ô lớn để dán nguyên đoạn:
  ```
  Set 1:
  Áo mẫu trái: https://s.shopee.vn/...
  Áo mẫu phải: https://s.shopee.vn/...
  Set 2:
  Áo chấm bi: https://s.shopee.vn/...
  ```
- `linkdoc.parse_block` tách đoạn dán:
  - tách theo dòng "Set N" (nhận Set/set, có hoặc không dấu `:`);
  - mỗi dòng sản phẩm: tên là phần trước dấu `:`, link Shopee là phần sau; bỏ gạch đầu dòng `-` / `1.` và dấu `.` thừa cuối link;
  - giữ đúng thứ tự Set đã dán;
  - link dán khi chưa có dòng Set nào được tính vào Set 1.
- Báo lỗi và **không lưu** khi:
  - link không phải Shopee;
  - 1 dòng có 2 link;
  - Set bị lặp, hoặc Set không có link;
  - thiếu Set 1;
  - quá 10 Set / 30 link.
- Chỉ cảnh báo (vẫn lưu) khi dòng không có link, hoặc thiếu tên.
- Lưu SQLite: cột mới `post_links.sets_json`, tự thêm vào DB cũ. Bản ghi cũ 1 link vẫn đọc được như Set 1.
- Link chính = link đầu tiên của Set 1.
  - Dòng đầu caption và dòng đầu comment: `Link mua giảm 20%: <link chính>`.
  - Tên trong caption lấy từ chính link Shopee đó; không lấy được thì dùng tên đã dán.
- Comment tự sinh:
  - dòng link chính;
  - sau đó Set 1, Set 2, Set 3… đúng thứ tự đã dán, mỗi Set đủ "Tên: link".
  - Gói Botcake cũng dùng đủ các Set.
- Bảng Nhập link:
  - cột "Set / link" ghi rõ số Set, số link và tên sản phẩm chính;
  - bấm dòng để xem bảng từng Set (đánh dấu link chính), caption và comment;
  - "Đổi link" điền lại nguyên đoạn đã lưu vào ô để sửa.

**Đã kiểm**
- `tests/test_links.py` thêm 2 test (tổng 7):
  - test 6: dán đoạn Set 1/2/3 → tách đúng tên + link từng Set; mở lại từ SQLite vẫn đúng; đoạn sửa dựng lại được; lịch đăng dùng đúng comment đủ Set.
  - test 7: đăng thật với Meta giả lập → comment gửi lên Meta (`{page_id}_{post_id}/comments`) đúng nguyên văn: dòng link chính, rồi Set 1, Set 2, Set 3 đủ tên + link; caption dòng đầu là link chính.
- Mọi bộ test khác PASS.
- Trên bản sao dữ liệu (DRY_RUN, không token), dán đoạn mẫu 3 Set / 4 link cho Her Daily look 9.12.2:
  - lưu → bảng tách đúng 3 Set;
  - tên chính "Chân Váy Nữ Dáng Ngắn Xếp Ly" (lấy từ link);
  - caption 125 ký tự + 6 hashtag;
  - comment đủ 3 Set;
  - mở lại: đọc đúng từ SQLite, "Đổi link" điền lại đúng đoạn.
- Sửa lỗi hiển thị "undefined Set" ở dòng đã đăng không có link.
- Cập nhật thật trên máy: app đã cài 0.7.0 (đang chạy) → cài đè `Setup ReelsAutoPoster.exe` 0.7.1:
  - dữ liệu trong `%LOCALAPPDATA%\ReelsAutoPoster` giữ nguyên;
  - log: `SYNC_PROGRAM v0.7.0 -> v0.7.1`;
  - app mở lại chạy v0.7.1.

**Chưa kiểm / lưu ý**
- Chưa đăng Reel thật với comment nhiều Set. Hôm nay 9.12.2 chưa có clip trên Drive, và app đã cài đang chạy DRY_RUN với dữ liệu mới, chưa có token.
- Graph API không có lệnh ghim comment. Tool đăng comment 5-10 giây sau Reel rồi đọc lại để kiểm comment link đứng đầu (PIN_AUTO_DONE = "đứng đầu, đã kiểm qua API", không phải ghim thật). Muốn ghim thật thì vẫn ghim tay trên Facebook.

## Botcake Public API - bước 1: key theo từng Page (09/12/2026, v0.7.2)

**Đã làm**
- `app/botcake_api.py` chỉ gọi đúng 3 endpoint chủ shop đưa:
  - `GET …/pages/{page_id}/keywords`
  - `POST …/keywords/create`
  - `POST …/keywords/update` (body `{"keyword_id", "update"}`)
- Header `access-token` dùng key của đúng Page đó. Test khóa: code không có đường dẫn nào khác.
- Key Botcake lưu **theo từng Page** (theo page_id):
  - nằm ở `config/botcake_tokens.json`, cạnh `page_tokens.json` của Meta;
  - không trả về giao diện, không ghi log (log che `access-token`);
  - bộ cài Setup chặn không đóng gói file này.
- Quản lý Page › Cài đặt Page có ô "Key Botcake (Public API) của Page này", cùng các nút Lưu & kiểm tra / Kiểm tra lại key / Xóa key.
  - Kiểm key bằng `GET keywords`: chỉ khi trả 200 + `success: true` mới lưu và báo "Key đúng Page". Key sai thì không lưu.
  - Lỗi ghi log `BOTCAKE_KEY_FAIL page_id=… code=…`.
- `tests/test_botcake_api.py` (4 test, HTTP giả lập):
  - đúng URL, đúng header;
  - key sai / 200 không có success thì không lưu;
  - key tách theo Page; key không lộ ra giao diện hay log;
  - chỉ có 3 endpoint.

**Chưa làm - đang chặn**
1. Tài liệu Botcake API (docs.botcake.io) hiện bắt đăng nhập GitBook, không đọc được.
   - Kết quả tìm kiếm chỉ cho thấy: ví dụ phản hồi của `keywords/create` có `flow_id: null`, và `keywords/update` gán `flow_id`.
   - Không thấy endpoint nào **tạo flow** hay ghi nội dung câu trả lời.
   - Chưa thể tự tạo flow chứa link của từng bài nếu không đoán endpoint. Phải thử `keywords/create` với key thật để xem keyword có tự mang câu trả lời được không.
2. Chưa có key Botcake của Her Daily Look.
   - Bản cài đặt đang dùng dữ liệu mới: Her Daily Look chưa có page_id, chưa có token Meta.
3. Chưa nối tự điền sau khi đăng; trạng thái Chờ điền / Đã điền Botcake chưa đổi. Nút xuất file .xlsx vẫn còn trong code như cũ.

## LOG_UPLOAD_URL / UPDATE_MANIFEST_URL tự điền, server trong app (09/12/2026, v0.7.3)

- Bỏ hẳn 2 ô LOG_UPLOAD_URL / UPDATE_MANIFEST_URL khỏi màn Cài đặt. API `/api/settings` không đọc/ghi được 2 khóa này; chúng chỉ nằm trong `config/settings.yaml`.
- Chủ shop yêu cầu Claude "làm server luôn": app kiêm luôn server hỗ trợ (`app/support_server.py`), chỉ nhận kết nối từ chính máy này:
  - `POST /support/logs`: nhận gói log khi bấm Gửi Log, lưu ở `support_server/logs/LOG-<ngày>-<số>.zip`, trả mã tiếp nhận.
  - `GET /support/releases/<file>`: phát `manifest.json` + gói `.zip` cho nút Cập nhật. Chưa có manifest = đang là bản mới nhất.
- Khi khởi động, app tự điền 2 URL nếu đang trống: `http://127.0.0.1:<port>/support/logs` và `…/support/releases/manifest.json`. URL đã có sẵn thì giữ nguyên.
- Phát hành bản mới: `tools/phat_hanh_ban_moi.py` mặc định ghi thẳng vào `support_server/releases/`, nên nút Cập nhật thấy ngay. Thư mục `support_server` được bảo vệ khi cập nhật.
- Kiểm tra (bản sao thử, dry_run):
  - config trống thì tự điền đúng 2 URL; giao diện không còn chữ LOG_UPLOAD_URL / UPDATE_MANIFEST_URL;
  - gửi URL lạ qua API cũng không đổi được;
  - Gửi Log 2 lần nhận mã LOG-2026-1209-001 / 002, file .zip đã lưu;
  - Cập nhật khi chưa phát hành báo "đang là bản mới nhất"; sau khi phát hành thử 0.7.3 thì báo `has_update: true`, gói tải về khớp sha256.
- Test: `tests/test_support_server.py` 4 test mới; phase6 13, ui_trim 4, installer 4, desktop 4, botcake_api 4 đều PASS.
- **Giới hạn**: log nằm trên chính máy này, không gửi ra ngoài internet. Muốn người khác ở xa nhận log thì cần một server HTTPS thật (đổi 2 dòng trong settings.yaml).

## Bỏ Botcake khỏi Cài đặt chung (09/12/2026, v0.7.4)
- Đã xóa hẳn 3 mục khỏi giao diện và JS: Kênh điền Botcake đã kiểm chứng, Ghi chú kiểm chứng Botcake, tick "Botcake đã kiểm chứng kênh điền chính thức". API `/api/settings` cũng không nhận 3 khóa này nữa.
- Botcake chỉ còn nhập key Public API theo từng Page, trong Quản lý Page › Cài đặt Page.
- Kiểm tra (bản sao thử): trong Cài đặt chung không còn chữ "botcake"; các mục còn lại lưu và đọc lại đúng. Test `test_ui_trim` có thêm 1 test (5 PASS); history_ui, phase3, installer PASS.
- App đang mở (0.7.3) nên chưa cài đè. Bản 0.7.4 đã phát hành vào server trong app; nút Cập nhật đã báo có bản 0.7.4. File Setup ở thư mục gốc cũng đã là 0.7.4.

## App Secret không nhận (09/12/2026, v0.7.5)
- Nguyên nhân: chủ shop dán App Secret vào `Downloads\reel-auto-post\config\meta_app_secret.txt` (bản cũ). Bản cài đặt lại đọc ở `%LOCALAPPDATA%\ReelsAutoPoster\config\meta_app_secret.txt`, nơi chưa có file này.
- Đã chép file sang đúng chỗ, không in nội dung. App đang chạy báo `app_secret_set: true`.
- Từ 0.7.5, lời nhắc trong app hiện **đường dẫn đầy đủ** của file. Phát hành qua server trong app; Setup cũng là 0.7.5. Test auth 8 / vias 7 PASS.

## Sửa caption bằng tay trong form Nhập link (09/12/2026, v0.7.6)
- Test phase5 19, phase2 9, phase3 13, phase4 19, history_ui 6, ui_trim 5, history_actions 7, cutoff 8, links 8 đều PASS.
- Dán link xong, sau khoảng 0,7 giây tool gọi `POST /api/links/draft` (chưa lưu gì) và hiện caption tự sinh vào ô **Caption** để sửa. Caption tự sinh vẫn như cũ: dưới 150 ký tự, 6 hashtag.
- Bộ đếm "x/150 ký tự - còn y". Quá 150 thì số đếm và viền ô chuyển đỏ, không cho Lưu; server cũng chặn (`check_manual`).
- Ký tự đếm theo code point, giống bên server. Dòng "Link mua giảm 20%: <link chính>" không tính vào 150 và tool luôn tự thêm lên đầu.
- Bấm **Lưu link**:
  - Caption đã sửa được lưu vào `post_links.manual_caption` (cột mới, có migration).
  - Lúc ghép / đăng, `content.enrich_rows` dùng đúng caption đó (`caption.manual_caption`), không sinh lại đè lên.
  - Caption không sửa (trùng y bản tự sinh) thì không coi là sửa tay; tool tự sinh như cũ.
- Mở lại (Đổi link): ô caption hiện lại caption đã sửa. Nút "Dùng lại caption tự sinh" để quay về bản tự sinh. Phần xem trước có nhãn "sửa tay".
- Kiểm tra:
  - `tests/test_links.py` test 8: draft không lưu; gửi đúng caption tự sinh thì không thành sửa tay; 151 ký tự bị chặn, 150 được; caption sửa tay lưu đúng, mở lại đúng, ghép lại không bị đè.
  - Đăng thật với Meta giả lập: caption gửi lên = `Link mua giảm 20%: <link>` + đúng y caption đã sửa.
  - Giao diện trên bản sao (dry_run): dán link hiện caption tự sinh 121/150; thêm chữ thì báo đỏ "163/150 - vượt 13" và chặn Lưu; sửa thành caption riêng thì lưu xong mở lại đúng.
- **Chưa kiểm**: đăng 1 Reel thật lên Facebook với caption sửa tay (cần bạn đồng ý đăng công khai).

## Hẹn giờ riêng từng bài + Đăng ngay + khối "Đã lưu" thu gọn (09/12/2026, v0.7.7)

**Hẹn giờ riêng (Hàng chờ Đăng › Nhập link, bảng các bài)**
- Mỗi bài chưa đăng có ô chọn ngày + giờ (mặc định là giờ tool tự xếp trong khung sáng/tối của Cài đặt chung) và nút **Lưu giờ**.
- Giờ riêng lưu ở bảng mới `slot_times` (ngày, Page, buổi). `scheduler.set_time` cập nhật ngay:
  - bài đã tạo (Sẵn sàng / Chờ thử lại): dời đúng `run_at` của bài đó;
  - bài chưa tạo: đổi `day_plan.planned_at`; ngày chưa lập lịch thì `compute_plan` áp giờ riêng khi lập;
  - dời sang ngày khác: chỉ được khi bài đã đủ clip + link + caption (tạo bài ngay với giờ mới).
- Không đổi giờ bài khác. Giờ đã qua thì từ chối. Bài đang / đã đăng không đổi được.
- Giờ riêng ngoài khung sáng/tối không bị coi là "Lỡ khung giờ". Bù quá giờ (`reschedule_overdue_jobs`) tính khung tới ít nhất giờ hẹn + 30 phút.

**Đăng ngay** (nút ở từng dòng bài, và trong khối "Đã lưu")
- `scheduler.post_now` đăng ngay, không chờ giờ hẹn:
  - chỉ khi bài đủ clip + link + caption;
  - bài đã tạo sẵn thì đưa `run_at` về bây giờ, không tạo bài mới;
  - bấm nhiều lần vẫn là 1 bài. Đã đăng / đã mô phỏng thì từ chối.
- Lịch của ngày đó gặp bài đã có (kể cả khi Đăng ngay trước lúc lập lịch) thì gắn vào bài đó, không tạo bài thứ 2.
- Trạng thái trong bảng: "Đang đăng" khi bài đã tới giờ, "Đã hẹn HH:MM" khi chưa, rồi "Đã đăng" / "Đã mô phỏng". Bảng tự làm mới mỗi 8 giây trong ~3 phút sau khi bấm.

**Khối "Đã lưu" sau khi bấm Lưu link**
- Mặc định thu gọn, chỉ 1 dòng "Đã lưu 9.12.2 - Her Daily look: 2 Set, 2 link" kèm nút **Đăng ngay** ngay dưới.
- Nút Mở rộng / Thu gọn hiện / ẩn bảng Set, Caption, Comment link.

**Kiểm tra**
- `tests/test_schedule_time.py` (7 test):
  - đổi giờ 1 bài thì bài khác giữ giờ;
  - đăng đúng giờ mới (14:00, ngoài khung sáng), không đăng giờ cũ, không bị Lỡ khung;
  - giờ riêng cho ngày mai được áp khi lập lịch;
  - Đăng ngay chỉ tạo 1 bài, không trùng với lịch, không đăng lại;
  - dời / Đăng ngay bài đã tạo;
  - Đăng ngay trước khi có lịch ngày đó;
  - kiểm tra giao diện.
- Toàn bộ bộ test cũ PASS.
- Giao diện trên bản sao (DRY_RUN, clip thật 9.12.2 của Her Daily Look trên Drive, chỉ đọc):
  - khối Đã lưu mặc định 1 dòng, Mở rộng / Thu gọn đúng;
  - đổi giờ 9.12.2 từ 19:03 sang 20:40 thì 9.12.1 vẫn 07:34;
  - bấm Đăng ngay thì bài mô phỏng xong trong vài giây, dòng chuyển "Đã mô phỏng (DRY_RUN)", hết nút Đăng ngay / ô giờ.
- **Chưa kiểm**: đăng thật lên Facebook (cần chủ shop đồng ý + tắt DRY_RUN).

## Dòng "Link mua giảm 20%" xuống CUỐI caption (09/12/2026, v0.7.7)
- Phase 5: 19 PASS sau cả 2 thay đổi (hẹn giờ + thứ tự caption).
- Caption mới theo thứ tự: câu mở đầu → "👇 Đủ link ở bình luận" → hashtag → **"Link mua giảm 20%: <link chính>"** ở dòng cuối (`caption._with_link`). Áp dụng cho cả caption tự sinh lẫn caption sửa tay.
- Dòng link vẫn tính ngoài giới hạn 150 ký tự.
- Comment ghim không đổi: dòng đầu vẫn là "Link mua giảm 20%: <link chính>".
- Bài đã tạo trước đó (dòng link ở đầu): lúc đăng, `publisher` dùng `caption.link_last` để chuyển dòng link xuống cuối trước khi gửi Meta. Bài chưa tới giờ cũng được ghép lại theo mẫu mới.
- Giao diện: ghi chú và dòng nhắc dưới ô Caption đổi thành "Dòng cuối tool tự thêm (sau hashtag)".
- Test cập nhật:
  - phase3: dòng cuối là link, ngay trước là hashtag; comment dòng đầu là link;
  - phase4: bài cũ link ở đầu thì caption gửi Meta có link ở cuối, comment link ở đầu;
  - links: lưu link thì caption kết thúc bằng dòng link; caption sửa tay cũng vậy; đăng giả lập gửi đúng thứ tự.
- Toàn bộ test PASS. **Chưa kiểm**: đăng Reel thật lên Facebook.

## Bảng Set dưới mỗi bài mặc định thu gọn (09/12/2026, v0.7.8)
- Danh sách bài ở Hàng chờ Đăng › Nhập link: mỗi bài chỉ còn 1 dòng tóm tắt (giờ, Page, mã, trạng thái, "x Set · y link · tên sản phẩm chính").
- Bảng Set / Tên sản phẩm / Link Shopee + Caption + Comment chỉ mở khi bấm vào dòng bài hoặc nút **Xem chi tiết**; bấm lại (nút đổi thành **Thu gọn**) thì đóng.
- Trước đây tool tự mở bảng của bài vừa Lưu link. Đã bỏ việc tự mở này.
- Lịch sử vốn không hiện bảng Set; đã kiểm lại trên bản sao dữ liệu thật (DRY_RUN): mỗi bài 1 dòng.
- Test `test_schedule_time` test 8 + ui_trim / history_ui / links PASS.

## Giao diện co giãn (responsive) (09/12/2026, v0.7.9)
- Khối chính co theo cửa sổ (bỏ max-width 1200px, menu trái rộng `clamp(200px,18vw,250px)`, lề/chữ dùng `clamp`), không còn tràn/cuộn ngang toàn trang.
- ≤ 860px: menu trái thu thành cột icon (📄 ⏱ 📜 ⚙, rê chuột hiện tên), ẩn tên app và chữ "Sức khỏe"; thanh trên tự xuống dòng, nội dung bám theo chiều cao thanh trên.
- ≤ 1100px / ≤ 900px: ẩn cột phụ (post_id, Comment · AI, Buổi, Hết hạn token, Via, Set / link). Xem đủ thông tin qua "Xem chi tiết" hoặc bấm vào dòng.
- ≤ 640px: mỗi dòng bảng thành 1 khối tự xuống dòng; ô nhập link, caption, nút Lưu link, Đăng ngay, Lưu giờ chiếm cả dòng.
- Bảng Nhập link: ô giờ + Lưu giờ và nhóm nút tự xuống dòng; cột Set / link cắt "…" theo bề rộng.
- Kiểm trên bản sao dữ liệu thật (DRY_RUN) ở 1440, 1280, 1024, 820, 600, 400, 360px: cả 4 màn (mở hết các khối), trang không tràn ngang, không nút/ô nào bị đẩy ra ngoài khung.
- **Chưa kiểm**: kéo cửa sổ app Electron thật (chỉ kiểm bằng giả lập kích thước trong trình duyệt nội bộ).

## Meta App ID + App Secret riêng cho từng via (09/12/2026, v0.8.0)
- Bỏ ô **Meta App ID** ở Cài đặt chung (không còn trong `EDITABLE_SETTINGS`).
- Mỗi dòng via ở Cài đặt › Token theo via có: ô Meta App ID, ô App Secret (password, không hiện lại), nút **Lưu app**, nút Thêm token via này (khóa tới khi via có đủ App ID + Secret).
- Lưu ở `config/via_apps.json` theo via_id. Secret không log, không trả về giao diện, được che khi Gửi Log. File nằm trong .gitignore và bị chặn khi đóng gói.
- **Lưu app**: tool hỏi Meta App Access Token (`grant_type=client_credentials`, tài liệu "App Access Tokens") để kiểm App ID và Secret có khớp. Sai (vd 400 "Error validating client secret") thì báo ở đúng via đó và không lưu. Để trống Secret thì giữ secret cũ (cùng App ID).
- Đổi token (`auth._run`): dùng App ID + Secret của chính via cho cả bước đổi token dài hạn và debug_token. Via thiếu app hoặc sai app thì chỉ via đó báo lỗi; Page/token của via khác giữ nguyên.
- Nâng cấp: lần đầu chạy bản mới, các via đã có được chép sẵn App ID chung + `meta_app_secret.txt` cũ, để không ngừng đăng. Via thêm sau phải nhập app riêng.
- Test: `tests/test_via_apps.py` 7 PASS (Meta giả lập):
  - 2 via với 2 app khác nhau: đổi token cả 2 thành công, mỗi via gọi đúng app của mình, mỗi via chỉ nhận Page của mình;
  - secret sai bị từ chối và chỉ via đó lỗi;
  - token tạo bằng app khác thì báo rõ;
  - nâng cấp 1 lần; xóa via thì xóa app; che secret trong log.
- test_auth / test_vias sửa theo app riêng. Toàn bộ suite PASS, kể cả phase5 19.
- **Chưa kiểm**: đổi token thật với 2 app Meta thật (cần chủ shop nhập App ID/Secret và User token thật).

## Bỏ Sức khỏe hệ thống + Sao lưu & khôi phục (09/12/2026, v0.8.1)
- Giao diện: xóa khối **Sức khỏe hệ thống**, khối **Sao lưu & khôi phục**, đèn "Sức khỏe" trên thanh trên cùng, cùng toàn bộ JS (`loadHealth`, `loadBackups`, Sao lưu ngay, Khôi phục bản này). Màn Cài đặt chỉ còn Token theo via + Cài đặt chung.
- Code: xóa endpoint `/api/health`, `/api/health/run`, `/api/backups`, `/api/backups/now`, `/api/backups/restore`, trường `health_level` trong `/api/status`, hàm `backup.list_backups` / `backup.restore` (khôi phục tay).
- **Giữ lại (chạy ngầm, không có giao diện):**
  - tự sao lưu DB 1 bản/ngày + snapshot quanh bài đăng thật, để tự phục hồi khi DB hỏng do mất điện;
  - bản sao trước mỗi lần Cập nhật;
  - kiểm tra chặn đăng thật khi mất Drive / ổ đĩa < 2 GB / SQLite lỗi;
  - kiểm token trước khi xếp lịch.
- Kiểm trên bản sao dữ liệu thật (DRY_RUN): Cài đặt chỉ có 2 khối, không còn chữ Sức khỏe / Sao lưu ở đâu, `/api/health` và `/api/backups` trả 404, 4 màn mở không lỗi.
- Test: ui_trim thêm test bỏ hẳn; history_ui (9 khối); phase5 sửa test sao lưu. Toàn bộ suite PASS, kể cả phase5 19.

## Bản chốt gộp 10/12/2026 (v0.8.2) - đối chiếu 10 mục
| Mục | Trạng thái |
|---|---|
| 1. Desktop app | Đã có từ trước:<br>• Electron 1 cửa sổ có icon, tắt cửa sổ là tắt server;<br>• khay hệ thống Mở app / Dừng lịch / Thoát;<br>• lỗi khởi động hiện hộp lỗi + logs/app.log;<br>• Setup có shortcut Desktop + Start Menu, tùy chọn chạy cùng Windows, cập nhật giữ dữ liệu. |
| 2. Bỏ txt, nhập link Set + caption tay | Đã có:<br>• tách Set;<br>• caption sửa tay, đếm 150 ký tự;<br>• dòng link ở CUỐI caption, ĐẦU comment;<br>• thiếu link thì Chờ link. |
| 3. Tên thẻ "Link mua giảm 20%" | **Không làm được qua API.** Graph API đăng Reel không có trường đặt tên thẻ; nút Tùy chỉnh chỉ có trên giao diện Facebook, và không dùng giả lập trình duyệt. Log `LINK_LABEL` nay ghi rõ "thẻ link KHÔNG đổi được tên", giữ dòng chữ ở cuối caption + đầu comment. **Chưa kiểm trên Reel thật.** |
| 4. Botcake theo Page | Đã có:<br>• key theo page_id;<br>• kiểm bằng GET keywords;<br>• client chỉ dùng keywords / keywords/create / keywords/update.<br>Mới:<br>• thanh trái hiện "x/y Page có key" (bỏ chữ "đã kiểm chứng" cũ);<br>• nhãn trạng thái "Chờ điền Botcake".<br>**Chưa nối tự tạo keyword + flow sau khi đăng**, vì:<br>• tài liệu không có endpoint tạo flow;<br>• chưa thử được body tạo keyword (chưa có key Her Daily Look trong tool).<br>Vẫn xuất `botcake_pack_<page>_<mã>.xlsx`. |
| 5. LOG / MANIFEST URL | Mới, không tự bịa URL. Host là server trong app (127.0.0.1:<port>, thư mục support_server/). Mỗi lần mở app kiểm chứng:<br>• GET manifest 200 + hợp lệ (version/url/sha256);<br>• POST log 200 + biên nhận (`x-support-check`, không lưu).<br>Đạt mới điền; không đạt thì để trống, nút báo "Chưa có server…". Gọi thẳng không qua proxy, thử lại 5 lần. Kiểm trên bản sao: không có manifest thì trống + báo chưa có server; có manifest thì điền cả 2 + Cập nhật đọc được. |
| 6. App ID theo via | Đã có (0.8.0). Mới: **bỏ file config/meta_app_secret.txt chung**: chép sang via đã có rồi xóa file; Gửi Log không còn đọc file đó. |
| 7. Đăng ngay + hẹn giờ | Đã có (0.7.7). |
| 8. Giao diện gọn + responsive | Đã có (0.7.4 → 0.8.1). |
| 9. Comment | Giữ nguyên: tự đăng comment đầu, PIN_AUTO_DONE, không ghim tay. |
| 10. GitHub | Commit + push main sau khi kiểm .gitignore (xem bên dưới). |

Test: toàn bộ suite PASS, kể cả phase5 19.

**Chưa kiểm (cần chủ shop, có đăng công khai):**
- đổi token 2 via thật;
- đăng Reel thật mỗi via;
- thẻ link;
- keyword Botcake thật.
