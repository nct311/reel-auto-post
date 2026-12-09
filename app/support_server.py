"""Server hỗ trợ chạy NGAY TRONG app (09/12/2026, chủ shop yêu cầu Claude "làm server luôn").

  POST /support/logs                  nhận gói log .zip khi bấm Gửi Log -> lưu support_server/logs/, trả mã tiếp nhận
  GET  /support/releases/<file>       phát manifest.json + gói cập nhật .zip cho nút Cập nhật

LOG_UPLOAD_URL / UPDATE_MANIFEST_URL được tự điền trỏ về đây (http://127.0.0.1:<port>/support/...), chỉ nằm trong
config nội bộ. Chỉ nhận kết nối từ chính máy này. Bản cập nhật được phát hành vào support_server/releases/
bằng tools/phat_hanh_ban_moi.py. Log KHÔNG rời khỏi máy - đọc trong thư mục support_server/logs/.
"""
from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path
from typing import Any

from . import config as cfg

BASE = cfg.ROOT / "support_server"
LOG_DIR = BASE / "logs"
RELEASE_DIR = BASE / "releases"
MAX_BYTES = 100 * 1024 * 1024
SAFE_NAME = re.compile(r"^[A-Za-z0-9._-]{1,120}$")
_lock = threading.Lock()


def urls(port: int) -> dict[str, str]:
    return {"log_upload_url": f"http://127.0.0.1:{port}/support/logs",
            "update_manifest_url": f"http://127.0.0.1:{port}/support/releases/manifest.json"}


def ensure_urls() -> dict[str, str]:
    """Điền sẵn 2 URL vào config/settings.yaml nếu đang trống (người dùng không cần nhập tay)."""
    s = cfg.load_settings()
    want = urls(int(s.get("port") or 8765))
    missing = {k: v for k, v in want.items() if not str(s.get(k) or "").strip()}
    if missing:
        cfg.update_settings(missing)
    return {k: str(cfg.load_settings().get(k)) for k in want}


def save_log(data: bytes, headers: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    if not data or len(data) > MAX_BYTES:
        return 400, {"error": "gói log trống hoặc quá lớn"}
    if not data.startswith(b"PK"):
        return 400, {"error": "không phải file zip"}
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    with _lock:
        day = time.strftime("%Y-%m%d")
        k = len(list(LOG_DIR.glob(f"LOG-{day}-*.zip"))) + 1
        receipt = f"LOG-{day}-{k:03d}"
        (LOG_DIR / f"{receipt}.zip").write_bytes(data)
    meta = {h: headers.get(h) for h in ("x-pack-name", "x-app-version", "x-install-id")}
    meta["received_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    (LOG_DIR / f"{receipt}.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    return 200, {"receipt": receipt}


def release_file(name: str) -> Path | None:
    if not SAFE_NAME.match(name or "") or ".." in name:
        return None
    f = RELEASE_DIR / name
    return f if f.is_file() else None
