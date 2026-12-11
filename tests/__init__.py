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
