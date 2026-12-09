"""Mọi test ghi log vào thư mục tạm - không lẫn log giả (Page 10, Page 14...) vào Nhật ký thật."""
import os
import tempfile

os.environ.setdefault("RAP_LOG_DIR", tempfile.mkdtemp(prefix="rap_testlog_"))
