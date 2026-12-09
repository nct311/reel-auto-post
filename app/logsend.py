"""LogService - nút Gửi Log (FR-18, mục 13, Luồng 5).

Bấm là app tự làm:
1. Đóng gói log 7 ngày + lịch sử đăng + lỗi gần nhất + thông tin máy thành 1 file .zip.
2. Che mọi bí mật (token, mật khẩu, cookie, client_secret) rồi quét lại cả gói: còn sót bí mật thì không gửi.
3. Gửi HTTPS thẳng về LOG_UPLOAD_URL (server Antigravity), hiện mã tiếp nhận server trả về.
Thất bại thì giữ nguyên gói: có Thử lại và Tải file log về máy.

KHÔNG BAO GIỜ đưa vào gói: file config/page_tokens.json, mật khẩu, cookie, nội dung clip, dữ liệu Drive.
Ngoài nút bấm, chỉ tự gửi khi chủ shop bật ô "Tự động gửi log khi có lỗi nghiêm trọng" (mặc định TẮT).
"""
from __future__ import annotations

import io
import json
import os
import platform
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zipfile
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from . import config as cfg
from . import db
from .logs import log, mask_secrets
from .version import VERSION

PACK_DIR = cfg.ROOT / "data" / "logpacks"
KEEP_PACKS = 10
SEND_TIMEOUT_SEC = 60
AUTO_MIN_GAP_SEC = 3600
_lock = threading.Lock()

# Các khóa cấu hình không bao giờ gửi đi (phòng khi sau này có thêm)
_SECRET_KEYS = re.compile(r"token|secret|password|passwd|cookie|app_secret|client_secret", re.I)
_RECEIPT_KEYS = ("receipt", "code", "ma_tiep_nhan", "id")


def install_id() -> str:
    """Mã máy ẩn danh: chỉ để Antigravity phân biệt máy, không chứa thông tin cá nhân."""
    v = db.get_state("install_id")
    if not v:
        v = uuid.uuid4().hex[:16]
        db.set_state("install_id", v)
    return v


def _secret_values() -> list[str]:
    vals = []
    try:
        vals += [v for v in cfg.load_tokens().values() if len(v) >= 8]
    except Exception:
        pass
    try:
        if len(cfg.load_app_secret()) >= 8:
            vals.append(cfg.load_app_secret())
    except Exception:
        pass
    s = cfg.load_settings()
    vals += [str(v) for k, v in s.items() if _SECRET_KEYS.search(k) and isinstance(v, str) and len(v) >= 8]
    return sorted(set(vals), key=len, reverse=True)


def scrub(text: str, secrets: list[str] | None = None) -> str:
    """Che bí mật: theo mẫu (access_token=, EAA..., password: ...) và theo đúng giá trị token đang có."""
    text = mask_secrets(text)
    for v in secrets if secrets is not None else _secret_values():
        text = text.replace(v, "***")
    return text


def scrub_obj(obj: Any, secrets: list[str]) -> Any:
    """Che bí mật trong dữ liệu JSON theo từng giá trị (giữ JSON hợp lệ)."""
    if isinstance(obj, dict):
        return {k: ("***" if _SECRET_KEYS.search(str(k)) and isinstance(v, str) and v else scrub_obj(v, secrets))
                for k, v in obj.items()}
    if isinstance(obj, list):
        return [scrub_obj(v, secrets) for v in obj]
    if isinstance(obj, str):
        return scrub(obj, secrets)
    return obj


def find_secrets(text: str, secrets: list[str]) -> list[str]:
    """Trả về các loại bí mật còn sót trong text (rỗng = sạch)."""
    found = [f"token…{v[-4:]}" for v in secrets if v in text]
    if re.search(r"\bEAA[A-Za-z0-9]{20,}", text):
        found.append("chuỗi dạng token Meta (EAA...)")
    if re.search(r"access_token=(?!\*\*\*)[^&\s\"']+", text, re.I):
        found.append("access_token=")
    return found


def _safe_settings() -> dict[str, Any]:
    out = {}
    for k, v in cfg.load_settings().items():
        if _SECRET_KEYS.search(k):
            out[k] = "***"
        elif isinstance(v, str) and k.endswith("_url") and v:
            u = urllib.parse.urlsplit(v)  # bỏ query (có thể chứa khóa)
            out[k] = urllib.parse.urlunsplit((u.scheme, u.netloc, u.path, "", ""))
        else:
            out[k] = v
    return out


def _rclone_version() -> str:
    try:
        from . import rclone_client
        return rclone_client.version(timeout=15).splitlines()[0]
    except Exception as e:
        return f"không đọc được ({type(e).__name__})"


def _rows(sql: str, args: tuple = ()) -> list[dict[str, Any]]:
    try:
        return [dict(r) for r in db._q(sql, args)]
    except Exception as e:
        return [{"error": str(e)}]


def _system_info() -> dict[str, Any]:
    s = cfg.load_settings()
    state = {k: db.get_state(k) for k in ("first_run_completed", "health_level", "health_last", "recovery_report",
                                          "publisher_stopped", "last_backup_at", "heartbeat", "update_state")}
    pages = [{"page": p.get("drive_folder"), "name": p.get("page_name"), "enabled": p.get("enabled", True),
              "has_page_id": bool(p.get("page_id"))} for p in cfg.load_pages()]
    return {
        "app_version": VERSION,
        "install_id": install_id(),
        "created_at": db.now_iso(),
        "os": platform.platform(),
        "python": platform.python_version(),
        "rclone": _rclone_version(),
        "drive_remote": f"{s.get('drive_remote')}:{s.get('drive_path')}",
        "settings": _safe_settings(),
        "state": state,
        "pages": pages,
        "tokens": {"pages_with_token": len(cfg.load_tokens())},  # chỉ đếm, không gửi giá trị
    }


def _log_files(days: int = 7) -> list[Path]:
    cutoff = time.time() - days * 86400
    files = [f for f in cfg.LOG_DIR.glob("app.log*") if f.is_file() and f.stat().st_mtime >= cutoff]
    return sorted(files)


def build_pack(reason: str = "manual") -> dict[str, Any]:
    """Đóng gói log. Ghi ra .part rồi đổi tên; quét bí mật lần cuối trước khi coi là gói hợp lệ."""
    PACK_DIR.mkdir(parents=True, exist_ok=True)
    secrets = _secret_values()
    since = (datetime.now(db.VN_TZ) - timedelta(days=7)).strftime("%Y-%m-%d")
    name = f"log_{datetime.now(db.VN_TZ).strftime('%Y%m%d_%H%M%S')}_{install_id()[:6]}.zip"
    data: dict[str, Any] = {
        "system.json": _system_info(),
        "history.json": _rows("SELECT * FROM post_history ORDER BY rowid DESC LIMIT 5000"),
        "jobs_7d.json": _rows("SELECT * FROM post_jobs WHERE created_at >= ? OR updated_at >= ? ORDER BY created_at",
                              (since, since)),
        "job_events_7d.json": _rows("SELECT * FROM job_events WHERE at >= ? ORDER BY at", (since,)),
        "plan_7d.json": _rows("SELECT * FROM day_plan WHERE day >= ?", (since,)),
        "journal_7d.json": _rows("SELECT * FROM journal WHERE created_at >= ?", (since,)),
    }
    try:
        from . import report
        data["errors_recent.json"] = report.logs(level="WARNING", limit=300)
    except Exception as e:
        data["errors_recent.json"] = [{"error": str(e)}]
    # JSON: che theo từng giá trị để file vẫn là JSON hợp lệ; log chữ: che theo mẫu + giá trị
    files: dict[str, str] = {k: json.dumps(scrub_obj(v, secrets), ensure_ascii=False, indent=1) for k, v in data.items()}
    files["README.txt"] = ("Gói log Reels Auto Poster gửi Antigravity.\n"
                           f"Lý do: {reason}\nĐã che token / mật khẩu / cookie. Không có file token, không có clip.\n")
    for f in _log_files():
        files[f"logs/{f.name}"] = scrub(f.read_bytes().decode("utf-8", errors="replace"), secrets)

    clean: dict[str, str] = {}
    for k, v in files.items():
        left = find_secrets(v, secrets)
        if left:  # không bao giờ xảy ra nếu scrub đúng - chặn cứng cho chắc
            log.error("LOG_PACK_SECRET_LEFT file=%s kinds=%s", k, len(left))
            return {"ok": False, "message": "Gói log còn sót bí mật - đã hủy, không gửi."}
        clean[k] = v

    dest = PACK_DIR / name
    part = dest.with_suffix(".zip.part")
    with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED) as z:
        for k, v in clean.items():
            z.writestr(k, v)
    with open(part, "r+b") as fh:
        os.fsync(fh.fileno())
    os.replace(part, dest)
    for old in sorted(PACK_DIR.glob("log_*.zip"))[:-KEEP_PACKS]:
        old.unlink(missing_ok=True)
    for old in PACK_DIR.glob("*.part"):
        old.unlink(missing_ok=True)
    _save_last({"file": dest.name, "created_at": db.now_iso(), "status": "PENDING", "receipt": None,
                "error": None, "reason": reason, "size_kb": dest.stat().st_size // 1024})
    db.journal("logsend", dest.name, "PACKED", reason)
    log.info("LOG_PACK_BUILT %s files=%s size_kb=%s", dest.name, len(clean), dest.stat().st_size // 1024)
    return {"ok": True, "file": dest.name, "path": str(dest)}


def _save_last(d: dict[str, Any]) -> None:
    db.set_state("log_pack_last", json.dumps(d, ensure_ascii=False))


def last() -> dict[str, Any] | None:
    raw = db.get_state("log_pack_last")
    if not raw:
        return None
    d = json.loads(raw)
    d["exists"] = (PACK_DIR / d["file"]).exists()
    return d


def pack_path(name: str | None = None) -> Path | None:
    name = name or (last() or {}).get("file")
    if not name or "/" in name or "\\" in name or ".." in name:
        return None
    p = PACK_DIR / name
    return p if p.exists() else None


def check_url(url: str) -> str | None:
    """None nếu dùng được. Bắt buộc HTTPS; riêng máy này (127.0.0.1 / localhost) cho http để thử."""
    if not url:
        return "Tool chưa được cấu hình địa chỉ nhận log - bấm Tải file log để gửi tay."
    u = urllib.parse.urlsplit(url)
    if u.scheme == "https" and u.netloc:
        return None
    if u.scheme == "http" and u.hostname in ("127.0.0.1", "localhost"):
        return None
    return "LOG_UPLOAD_URL phải là địa chỉ https://"


def _post(url: str, data: bytes, name: str) -> dict[str, Any]:
    req = urllib.request.Request(url, data=data, method="POST", headers={
        "Content-Type": "application/zip",
        "X-Pack-Name": name,
        "X-App-Version": VERSION,
        "X-Install-Id": install_id(),
        "User-Agent": f"ReelsAutoPoster/{VERSION}",
    })
    with urllib.request.urlopen(req, timeout=SEND_TIMEOUT_SEC) as r:
        body = r.read(65536).decode("utf-8", errors="replace")
    try:
        js = json.loads(body)
    except ValueError:
        raise RuntimeError("Server trả về không phải JSON.")
    receipt = next((str(js[k]) for k in _RECEIPT_KEYS if js.get(k)), None)
    if not receipt:
        raise RuntimeError("Server không trả mã tiếp nhận.")
    return {"receipt": receipt[:64]}


def send(build_new: bool = True, reason: str = "manual") -> dict[str, Any]:
    """Bấm Gửi Log: đóng gói mới (hoặc gửi lại gói cũ khi Thử lại) rồi gửi."""
    if not _lock.acquire(blocking=False):
        return {"ok": False, "busy": True, "message": "Đang gửi log, vui lòng chờ."}
    try:
        if build_new or not pack_path():
            b = build_pack(reason)
            if not b["ok"]:
                return b
        info = last()
        path = pack_path(info["file"])
        if not path:
            return {"ok": False, "message": "Không tìm thấy gói log - bấm Gửi Log để đóng gói lại."}
        url = str(cfg.load_settings().get("log_upload_url") or "").strip()
        err = check_url(url)
        if not err:
            try:
                res = _post(url, path.read_bytes(), path.name)
            except urllib.error.HTTPError as e:
                err = f"Server báo lỗi {e.code} - bấm Thử lại sau."
            except (urllib.error.URLError, TimeoutError, OSError) as e:
                err = f"Không kết nối được server ({getattr(e, 'reason', e)}) - kiểm tra mạng rồi bấm Thử lại."
            except RuntimeError as e:
                err = f"{e} Bấm Thử lại sau."
        if err:
            info.update(status="FAILED", error=err, tried_at=db.now_iso())
            _save_last(info)
            db.journal("logsend", info["file"], "FAILED", err[:200])
            log.warning("LOG_SEND_FAILED %s %s", info["file"], err)
            return {"ok": False, "message": err, "file": info["file"], "can_retry": True, "can_download": True}
        info.update(status="SENT", receipt=res["receipt"], error=None, sent_at=db.now_iso())
        _save_last(info)
        db.journal("logsend", info["file"], "SENT", res["receipt"])
        log.info("LOG_SENT %s receipt=%s", info["file"], res["receipt"])
        return {"ok": True, "receipt": res["receipt"], "file": info["file"],
                "message": f"Đã gửi - mã tiếp nhận {res['receipt']}. Báo mã này khi cần hỗ trợ."}
    finally:
        _lock.release()


def maybe_auto_send(reason: str) -> bool:
    """Chỉ chạy khi chủ shop bật ô tự gửi (mặc định TẮT); tối đa 1 lần/giờ."""
    try:
        if not cfg.load_settings().get("auto_send_log_on_error"):
            return False
        last_auto = float(db.get_state("log_auto_last_ts") or 0)
        if time.time() - last_auto < AUTO_MIN_GAP_SEC:
            return False
        db.set_state("log_auto_last_ts", str(time.time()))
    except Exception:
        return False
    threading.Thread(target=lambda: send(True, f"tự động: {reason}"), name="logsend-auto", daemon=True).start()
    return True


def pack_bytes_for_test(path: Path) -> dict[str, str]:
    with zipfile.ZipFile(io.BytesIO(path.read_bytes())) as z:
        return {n: z.read(n).decode("utf-8", errors="replace") for n in z.namelist()}
