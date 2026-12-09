# Hướng dẫn cài đặt Reels Auto Poster

App chạy trên máy của bạn tại `http://127.0.0.1:8765`. Không cần server, không deploy cloud.
Lịch đăng chỉ chạy khi app đang mở và máy đang bật.

## 1. Cần có

| Thứ | Ghi chú |
|---|---|
| Windows 10 / 11 | |
| Python 3.11 trở lên | Tải ở python.org. Lúc cài **tick ô "Add python.exe to PATH"** |
| rclone | Mục 2 bên dưới |
| Thư mục app | Giải nén vào chỗ cố định, ví dụ `C:\ReelsAutoPoster` (đường dẫn không nên có dấu) |

## 2. Cài rclone

1. Tải bản Windows 64-bit ở trang rclone.org → Downloads.
2. Giải nén, chép `rclone.exe` vào `C:\rclone\`.
3. Thêm `C:\rclone` vào PATH: Start → gõ "environment variables" → Environment Variables → Path → New → `C:\rclone`.
4. Mở cửa sổ CMD **mới**, gõ `rclone version`. Thấy số phiên bản là được.

App không tự cài rclone. Nếu chưa có rclone, app vẫn mở được nhưng không đọc được Drive, và đèn sức khỏe sẽ báo.

## 3. Tạo client_id Google riêng cho rclone (bắt buộc làm sớm)

rclone báo client_id dùng chung của nó **sẽ ngừng hoạt động trong năm 2026**, và nó còn chậm vì bị giới hạn tốc độ.
App hiện cảnh báo này trong Cài đặt và trên đèn sức khỏe. Cách tạo client_id riêng (khoảng 10 phút, miễn phí):

1. Vào console.cloud.google.com bằng tài khoản Google đang giữ Drive → **Create project** (đặt tên tùy ý, ví dụ `rclone-reels`).
2. **APIs & Services → Library** → tìm **Google Drive API** → **Enable**.
3. **APIs & Services → OAuth consent screen**:
   - User type **External**.
   - Điền tên app và email của bạn.
   - Ở **Test users**, thêm chính email Google giữ Drive.
   - Có thể để ở trạng thái Testing.
4. **APIs & Services → Credentials → Create credentials → OAuth client ID** → Application type **Desktop app** → Create.
5. Chép **Client ID** và **Client secret**. Giữ kín, không gửi cho ai, không dán vào app.

## 4. Cấu hình remote `muse-drive`

Mở CMD, gõ `rclone config`.

**Nếu đã có remote `muse-drive`** (chỉ cần gắn client_id mới):
1. Chọn `e` (Edit existing remote) → chọn `muse-drive`.
2. Dán `client_id` và `client_secret` vừa tạo.
3. Các câu khác Enter để giữ nguyên.
4. Khi hỏi "Refresh token?" chọn **y**, trình duyệt mở ra, đăng nhập đúng tài khoản Google giữ Drive.

**Nếu chưa có remote:**
1. Chọn `n` (New remote), name: `muse-drive`, storage: `drive`.
2. Dán `client_id` và `client_secret`.
3. scope: chọn **`drive.readonly`**. App chỉ đọc Drive, không bao giờ ghi.
4. root_folder_id, service_account_file: để trống (Enter).
5. Edit advanced config: `n`. Use web browser to authenticate: `y`, rồi đăng nhập Google.
6. Configure as Shared Drive: `n` (trừ khi FreeTraffic nằm trong Shared Drive).

Kiểm tra: `rclone lsjson muse-drive:FreeTraffic --dirs-only` phải liệt kê được các folder Page.
Tên remote và thư mục đổi được trong app ở **Cài đặt Hệ thống**, không cần sửa code.

## 5. Cài đặt và mở app

- Chạy **`Setup ReelsAutoPoster.exe`** 1 lần. Setup tự cài vào `%LOCALAPPDATA%\Programs\reels-auto-poster`, tự tạo icon **Reels Auto Poster** trên Desktop và trong Start Menu. Không cần quyền Admin.
- Từ đó chỉ cần bấm icon Reels Auto Poster trên Desktop. App mở trong cửa sổ riêng, không mở trình duyệt, không có cửa sổ đen.
- Lần đầu mở:
  - Nếu máy còn thư mục app cũ (vd `Downloads\reel-auto-post`), app hỏi có **chuyển dữ liệu** không. Dữ liệu gồm Page, token, cấu hình, SQLite và bản sao lưu. Thư mục cũ giữ nguyên. Nhớ tắt app cũ trước.
  - App tự tạo môi trường Python và cài thư viện (cần mạng, 1-2 phút). Các lần sau cửa sổ hiện sau khoảng 5 giây.
- Dữ liệu nằm riêng ở `%LOCALAPPDATA%\ReelsAutoPoster` (`config\`, `data\`, `backup\`, `logs\`), không nằm trong thư mục cài đặt.
- Icon ở khay hệ thống (góc phải dưới, có thể nằm trong mũi tên ^): bấm phải để chọn
  - **Mở app**,
  - **Dừng lịch / Chạy lại lịch** (giống nút Dừng khẩn cấp; vẫn giữ nguyên sau khi mở lại app),
  - **Chạy cùng Windows** (tick = mở máy là app tự chạy ẩn ở khay và chạy lịch; lần cài đầu được bật sẵn),
  - **Thoát**.
- Đóng cửa sổ (nút X) hoặc chọn Thoát = tắt app và tắt lịch. Mở lại thì app chạy tiếp lịch đã lưu. Nếu đang có bài đăng dở, app hỏi lại trước khi tắt.
- App chỉ chạy 1 bản: bấm icon lần nữa thì app chỉ đưa cửa sổ đang mở lên trước.
- **Cập nhật bằng Setup:** chạy `Setup ReelsAutoPoster.exe` bản mới đè lên. Chương trình được thay; SQLite, token, cấu hình giữ nguyên. Nút **Cập nhật** trong app vẫn dùng được như cũ.
- **Gỡ cài đặt:** Settings › Apps › Reels Auto Poster › Uninstall. App bị xóa sạch: chương trình, icon, chạy cùng Windows và **toàn bộ dữ liệu** (SQLite, token, cấu hình, sao lưu). Muốn giữ dữ liệu thì chép thư mục `%LOCALAPPDATA%\ReelsAutoPoster` ra chỗ khác trước khi gỡ.

## 6. Lần đầu dùng

1. **Token Page dài hạn** (Cài đặt Hệ thống):
   - Nhập **Meta App ID** trong ô Cài đặt.
   - Mở file `config/meta_app_secret.txt` bằng Notepad, dán **App Secret** vào 1 dòng, lưu. Không dán App Secret vào trình duyệt hay Graph API Explorer.
   - Trong Graph API Explorer chọn đúng App, cấp quyền `pages_show_list, pages_manage_posts, pages_read_engagement, pages_manage_engagement`, chọn đủ các Page, lấy **User token**.
   - Dán User token vào ô **Đổi token & lấy token Page** và bấm ngay (token Explorer chỉ sống 1-2 giờ). App tự đổi sang token dài hạn, lấy token từng Page, chỉ lưu token không hết hạn và Page có quyền tạo nội dung. Page nào bị từ chối thì bảng kết quả ghi rõ lý do.
   - Bấm **Test token** để kiểm lại.
2. **Quản lý & Chọn Page**: bấm Quét Drive, tick các clip/folder **đã đăng trước đây**, bấm **Đánh dấu đã đăng**, rồi bấm **Hoàn tất đánh dấu lần đầu**. Trước bước này lịch đăng bị khóa.
3. App mặc định **DRY_RUN** (chỉ mô phỏng). Muốn đăng thật: Cài đặt → gõ `DANG THAT` → Tắt DRY_RUN.

## 7. Gửi Log và Cập nhật

- **Gửi Log** (thanh trên, màn Nhật ký, màn Cài đặt):
  - App tự đóng gói log 7 ngày + lịch sử + lỗi gần nhất, che hết token/mật khẩu, gửi về Antigravity.
  - Gửi được thì app hiện **mã tiếp nhận** (ví dụ `LOG-2026-1204-001`). Báo mã này cho Antigravity.
  - Gửi lỗi thì bấm **Thử lại**, hoặc **Tải file log** để gửi tay.
- **Cập nhật**:
  - Có bản mới thì nút hiện chấm đỏ + số phiên bản. Bấm vào để xem thay đổi, rồi bấm **Cập nhật ngay**.
  - App tải bản mới, kiểm tra mã SHA256, sao lưu, cài, rồi tự mở lại.
  - Cấu hình, token, danh sách Page, lịch sử đăng được giữ nguyên.
  - Nếu bản mới lỗi, app tự quay lại bản cũ.
  - Đang có bài **Đang đăng** thì nút Cập nhật bị khóa.
- Hai địa chỉ server `LOG_UPLOAD_URL` và `UPDATE_MANIFEST_URL` nằm trong Cài đặt và phải là `https://`. Antigravity cung cấp hai địa chỉ này.

## 8. Dữ liệu nằm ở đâu

Bản cài đặt dùng thư mục `%LOCALAPPDATA%\ReelsAutoPoster`:

| Thư mục | Nội dung | Cập nhật (Setup mới / nút Cập nhật) có đụng tới? |
|---|---|---|
| `config/` | Cài đặt, danh sách Page, token (`page_tokens.json`) | Không bao giờ |
| `data/` | SQLite: hàng chờ, lịch sử đăng, khóa chống trùng | Không bao giờ |
| `backup/` | Sao lưu ngày (7 bản), snapshot, bản trước cập nhật | Không bao giờ |
| `logs/` | Log 7 ngày (đã che bí mật) | Không bao giờ |
| `app/`, `tools/`, `boot.py` | Chương trình | Có - được thay khi cập nhật |

Thư mục cài đặt `%LOCALAPPDATA%\Programs\reels-auto-poster` chỉ chứa cửa sổ desktop (Electron) và bản code đóng kèm.
Đóng gói lại bộ cài bằng `tools\build_exe.bat`. Bộ cài không bao giờ chứa token, App Secret, danh sách Page hay SQLite.

Chuyển sang máy khác: cài Setup trên máy mới, chép thư mục `%LOCALAPPDATA%\ReelsAutoPoster` sang (có thể bỏ `.venv`, vì app tự tạo lại). Token nằm trong `config/`, nên chép bằng USB, không gửi qua chat.
