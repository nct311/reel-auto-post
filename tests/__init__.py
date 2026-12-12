"""Mọi test ghi log vào thư mục tạm - không lẫn log giả (Page 10, Page 14...) vào Nhật ký thật."""
import os
import tempfile

os.environ.setdefault("RAP_LOG_DIR", tempfile.mkdtemp(prefix="rap_testlog_"))


# Test không bao giờ gọi Shopee thật (đổi link rút gọn -> link dài lúc lưu link / lúc đăng): mặc định "mất mạng".
# Test nào cần giả lập Shopee thì tự gán shopee.opener_factory riêng.
class _NoNetOpener:
    def open(self, req, timeout=0):
        import urllib.error
        raise urllib.error.URLError("tests: no network")


from app import shopee as _shopee  # noqa: E402

_shopee.opener_factory = _NoNetOpener


def seed_clips(folder: str, clips: dict[str, str]) -> None:
    """clips = {mã: drive_id giống Drive giả của test}. Lưu link bắt buộc có clip đúng Page + ngày + buổi
    (12/12/2026). INSERT OR IGNORE + cùng drive_id: lần quét giả sau đó vẫn thay đúng dòng, không thêm clip lạ."""
    from app import db
    for code, drive_id in clips.items():
        d, m, s = (int(x) for x in code.split("."))
        db._q("INSERT OR IGNORE INTO drive_clips(drive_id, page_folder, name, size, mod_time, code_key, day, month, "
              "session, code_error, marked_dang, scanned_at) VALUES (?,?,?,?,?,?,?,?,?,NULL,0,?)",
              (drive_id, folder, f"{code}_seed.mp4", 1, "t", code, d, m, s, db.now_iso()))
