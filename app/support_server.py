"""Server hỗ trợ chạy NGAY TRONG app (09/12/2026, chủ shop yêu cầu Claude "làm server luôn").

  POST /support/logs                  nhận gói log .zip khi bấm Gửi Log -> lưu support_server/logs/, trả mã tiếp nhận
  GET  /support/releases/<file>       phát manifest.json + gói cập nhật .zip cho nút Cập nhật

HOST: chính máy đang chạy app (http://127.0.0.1:<port>), dữ liệu ở thư mục support_server/ cạnh config/.
LOG_UPLOAD_URL / UPDATE_MANIFEST_URL chỉ được điền SAU KHI KIỂM CHỨNG (chốt 10/12/2026, không tự bịa URL):
  - GET manifest phải trả 200 + manifest.json hợp lệ (version, url, sha256 64 hex) -> mới điền UPDATE_MANIFEST_URL;
  - POST kiểm tra tới /support/logs phải trả 200 + mã biên nhận -> mới điền LOG_UPLOAD_URL.
Không kiểm chứng được thì để TRỐNG: nút Gửi Log / Cập nhật báo "chưa có server", không gửi log đi đâu.
Chỉ nằm trong config nội bộ. Chỉ nhận kết nối từ chính máy này. Bản cập nhật được phát hành vào support_server/releases/
bằng tools/phat_hanh_ban_moi.py. Log KHÔNG rời khỏi máy - đọc trong thư mục support_server/logs/.
"""
from __future__ import annotations

import json
import re
import socket
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from . import config as cfg
from .logs import log

BASE = cfg.ROOT / "support_server"
LOG_DIR = BASE / "logs"
RELEASE_DIR = BASE / "releases"
MAX_BYTES = 100 * 1024 * 1024
SAFE_NAME = re.compile(r"^[A-Za-z0-9._-]{1,120}$")
_lock = threading.Lock()


def urls(port: int) -> dict[str, str]:
    return {"log_upload_url": f"http://127.0.0.1:{port}/support/logs",
            "update_manifest_url": f"http://127.0.0.1:{port}/support/releases/manifest.json"}


CHECK_HEADER = "x-support-check"   # POST kiểm tra: server trả biên nhận nhưng không lưu gì
SHA_RE = re.compile(r"^[0-9a-f]{64}$")


def _is_ours(url: str, key: str, port: int) -> bool:
    """URL do chính tool tự điền (server trong app ở cổng này) - URL khác do chủ shop cấu hình thì không đụng."""
    return url == urls(port)[key]


def manifest_ok(raw: bytes) -> bool:
    try:
        m = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return False
    return isinstance(m, dict) and bool(str(m.get("version") or "").strip()) and bool(str(m.get("url") or "").strip()) \
        and bool(SHA_RE.match(str(m.get("sha256") or "").lower()))


_DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}))   # 127.0.0.1: không đi qua proxy hệ thống


def _probe_manifest(url: str, timeout: float = 5) -> bool:
    try:
        with _DIRECT.open(urllib.request.Request(url, method="GET"), timeout=timeout) as r:
            return r.status == 200 and manifest_ok(r.read(1_000_000))
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return False


def _probe_log(url: str, timeout: float = 5) -> bool:
    req = urllib.request.Request(url, data=b"PK-check", method="POST",
                                 headers={CHECK_HEADER: "1", "Content-Type": "application/zip"})
    try:
        with _DIRECT.open(req, timeout=timeout) as r:
            body = json.loads(r.read(10_000).decode("utf-8"))
            return r.status == 200 and bool(str(body.get("receipt") or "").strip())
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return False


def verify_urls(port: int, probe_manifest=_probe_manifest, probe_log=_probe_log, tries: int = 1,
                delay: float = 1.0) -> dict[str, str]:
    """Kiểm chứng server trong app rồi mới điền URL; không đạt thì để trống. URL https do chủ shop tự cấu hình
    (không phải máy này) thì giữ nguyên, tool không tự dò server bên ngoài."""
    s = cfg.load_settings()
    want = urls(port)
    out: dict[str, str] = {}
    for key, probe in (("update_manifest_url", probe_manifest), ("log_upload_url", probe_log)):
        cur = str(s.get(key) or "").strip()
        if cur and not _is_ours(cur, key, port):
            out[key] = cur
            continue
        ok = False
        for i in range(tries):            # server vừa mở cổng có thể chưa sẵn sàng: thử lại vài lần
            ok = probe(want[key])
            if ok:
                break
            if i + 1 < tries:
                time.sleep(delay)
        out[key] = want[key] if ok else ""
        log.info("SUPPORT_URL_CHECK %s=%s host=127.0.0.1:%s", key, "OK" if ok else "CHUA_CO_SERVER", port)
    changed = {k: v for k, v in out.items() if str(s.get(k) or "") != v}
    if changed:
        cfg.update_settings(changed)
    return out


def clear_local_urls(port: int) -> None:
    """Lúc khởi động: xóa URL tool tự điền lần trước, chỉ điền lại sau khi kiểm chứng xong."""
    s = cfg.load_settings()
    stale = {k: "" for k in ("log_upload_url", "update_manifest_url") if _is_ours(str(s.get(k) or ""), k, port)}
    if stale:
        cfg.update_settings(stale)


def verify_when_up(port: int, wait_sec: float = 60) -> None:
    """Chạy nền: chờ server trong app lắng nghe rồi kiểm chứng 2 URL."""
    def _go() -> None:
        end = time.time() + wait_sec
        while time.time() < end:
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=1):
                    break
            except OSError:
                time.sleep(0.5)
        try:
            verify_urls(port, tries=5, delay=1.5)
        except Exception as e:  # noqa: BLE001
            log.warning("SUPPORT_URL_CHECK_FAIL %s", type(e).__name__)
    threading.Thread(target=_go, name="support-url-check", daemon=True).start()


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
