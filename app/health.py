"""HealthMonitor, TokenGuard, Watchdog nhịp tim, dọn dẹp định kỳ, số đo tài nguyên (FR-25, FR-27, FR-28, NFR-06/07).

Đèn sức khỏe = 5 mục: (1) Drive/rclone, (2) token Page đang bật, (3) ổ đĩa, (4) SQLite, (5) sao lưu 7 ngày.
OK = xanh, WARN = vàng, ERROR = đỏ. Mục lỗi chặn đăng: Drive, ổ đĩa < 2 GB, SQLite (chặn toàn bộ đăng thật);
token lỗi chỉ chặn riêng Page đó.
"""
from __future__ import annotations

import ctypes
import json
import os
import shutil
import sys
import threading
import time
from datetime import datetime, timedelta
from typing import Any

from . import backup
from . import config as cfg
from . import db
from . import meta_client as meta
from . import rclone_client
from .logs import log

OK, WARN, ERROR = "OK", "WARN", "ERROR"
_RANK = {OK: 0, WARN: 1, ERROR: 2}
CHECK_NAMES = {"drive": "Drive / rclone", "tokens": "Token các Page đang bật", "disk": "Ổ đĩa",
               "sqlite": "Cơ sở dữ liệu SQLite", "backup": "Sao lưu 7 ngày"}


def _item(key: str, level: str, message: str, guide: str = "") -> dict[str, Any]:
    return {"key": key, "name": CHECK_NAMES[key], "level": level, "message": message, "guide": guide}


# ---------------- TokenGuard (FR-25) ----------------
def token_state(folder: str) -> dict[str, Any] | None:
    raw = db.get_state(f"token_state:{folder}")
    return json.loads(raw) if raw else None


def validate_page(page: dict[str, Any]) -> dict[str, Any]:
    folder, pid = page["drive_folder"], str(page.get("page_id") or "")
    token = cfg.load_tokens().get(pid, "") if pid else ""
    s = cfg.load_settings()
    if not pid or not token:
        st = {"state": "MISSING", "message": "Chưa có page_id / token."}
    else:
        r = meta.check_page_token(pid, token, s.get("graph_version", "v27.0"), int(s.get("command_timeout_sec", 120)))
        if r["ok"]:
            st = {"state": "VALID", "message": r["message"]}
        elif r["code"] in ("TOKEN_INVALID_190", "TOKEN_WRONG_PAGE"):
            from . import auth
            vname = auth.mark_via_problem(pid, r.get("reason", ""), r["message"])
            st = {"state": "INVALID", "message": f"Via {vname}: {r['message']}" if vname else r["message"]}
        else:  # mạng / rate limit: không kết luận token sai
            st = {"state": "UNKNOWN", "message": r["message"]}
    st["checked_at"] = db.now_iso()
    db.set_state(f"token_state:{folder}", json.dumps(st, ensure_ascii=False))
    if st["state"] == "INVALID":
        db.set_state(f"page_token_bad:{folder}", f"Page {page.get('page_name', folder)}: {st['message']}")
    elif st["state"] == "VALID":
        db.set_state(f"page_token_bad:{folder}", "")
    log.info("TOKEN_GUARD page=%s state=%s", folder, st["state"])
    return st


def validate_all_enabled() -> dict[str, dict[str, Any]]:
    out = {}
    for p in cfg.load_pages():
        if p.get("enabled", True):
            out[p["drive_folder"]] = validate_page(p)
    db.set_state("token_guard_day", datetime.now(db.VN_TZ).strftime("%Y-%m-%d"))
    return out


# ---------------- 5 mục sức khỏe ----------------
def check_drive() -> dict[str, Any]:
    from .scanner import scanner
    if not shutil.which("rclone"):
        return _item("drive", ERROR, "Chưa cài rclone.", "Cài rclone rồi mở lại app (xem hướng dẫn cài đặt).")
    st = scanner.state
    if st.get("ok") is False:
        return _item("drive", ERROR, f"Quét Drive lỗi: {st.get('message', '')}",
                     "Kiểm tra mạng và remote rclone trong Cài đặt, rồi bấm Quét Drive.")
    if st.get("ok") is None:
        return _item("drive", WARN, "Chưa quét Drive xong lần nào kể từ khi mở app.", "Chờ lượt quét đầu tiên chạy xong.")
    if any(rclone_client.SHARED_CLIENT_ID_HINT in w for w in st.get("warnings", [])) or \
            any("client_id" in str(w) for w in st.get("warnings", [])):
        return _item("drive", WARN, "Đọc được Drive nhưng rclone đang dùng client_id dùng chung (chậm, sắp ngừng).",
                     "Tạo client_id Google riêng cho rclone theo hướng dẫn.")
    return _item("drive", OK, f"Đọc được Drive ({st.get('finished_at') or ''}).")


def check_tokens() -> dict[str, Any]:
    pages = [p for p in cfg.load_pages() if p.get("enabled", True)]
    bad, missing, unknown = [], [], []
    for p in pages:
        f = p["drive_folder"]
        if db.get_state(f"page_token_bad:{f}"):
            bad.append(p.get("page_name", f))
            continue
        st = token_state(f)
        if not p.get("page_id") or not cfg.load_tokens().get(str(p.get("page_id"))):
            missing.append(p.get("page_name", f))
        elif st and st["state"] == "UNKNOWN":
            unknown.append(p.get("page_name", f))
    if bad:
        return _item("tokens", ERROR, f"Token lỗi: {', '.join(bad)} - các Page này bị dừng riêng.",
                     "Xem lý do ở Cài đặt từng Page, rồi làm lại bước đổi token ở Cài đặt > Token Page dài hạn.")
    if missing:
        return _item("tokens", WARN, f"{len(missing)}/{len(pages)} Page chưa có page_id / token - không đăng thật được.",
                     "Vào Cài đặt > Token Page dài hạn, dán User token và bấm Đổi token.")
    if unknown:
        return _item("tokens", WARN, f"Chưa kiểm tra được token: {', '.join(unknown)} (mạng / Meta).",
                     "Kiểm tra mạng; app sẽ tự kiểm tra lại.")
    return _item("tokens", OK, f"{len(pages)} Page đang bật có token.")


def check_disk() -> dict[str, Any]:
    s = cfg.load_settings()
    free_gb = shutil.disk_usage(cfg.ROOT).free / 1024 ** 3
    if free_gb < float(s.get("disk_stop_gb", 2)):
        return _item("disk", ERROR, f"Ổ đĩa chỉ còn {free_gb:.1f} GB - đã dừng tải clip và đăng.",
                     "Dọn ổ đĩa cho tới khi còn trên 5 GB trống.")
    if free_gb < float(s.get("disk_warn_gb", 5)):
        return _item("disk", WARN, f"Ổ đĩa còn {free_gb:.1f} GB.", "Nên dọn ổ đĩa (dưới 2 GB app sẽ dừng đăng).")
    return _item("disk", OK, f"Còn {free_gb:.0f} GB trống.")


def check_sqlite() -> dict[str, Any]:
    try:
        db.set_state("health_probe", db.now_iso())
        assert db.get_state("health_probe")
        r = db._q("PRAGMA quick_check")[0][0]
        if r != "ok":
            raise RuntimeError(r)
        return _item("sqlite", OK, "Đọc/ghi bình thường.")
    except Exception as e:
        return _item("sqlite", ERROR, f"SQLite lỗi: {e}", "Vào Cài đặt > Sao lưu, khôi phục từ bản sao lưu gần nhất.")


def check_backup() -> dict[str, Any]:
    err = db.get_state("backup_error")
    if err:
        return _item("backup", WARN, f"Sao lưu lần gần nhất lỗi: {err}", "Kiểm tra ổ đĩa / quyền ghi thư mục backup.")
    age = backup.latest_daily_age_days()
    if age is None or age > 7:
        return _item("backup", WARN, "Chưa có bản sao lưu trong 7 ngày gần nhất.", "Bấm Sao lưu ngay trong Cài đặt.")
    return _item("backup", OK, f"Bản sao lưu gần nhất cách đây {age * 24:.0f} giờ.")


def run_checks() -> dict[str, Any]:
    items = []
    for fn in (check_drive, check_tokens, check_disk, check_sqlite, check_backup):
        try:
            items.append(fn())
        except Exception as e:
            key = fn.__name__.removeprefix("check_")
            items.append(_item(key, ERROR, f"Không kiểm tra được: {e}", "Bấm Gửi Log để báo Antigravity."))
    level = max((i["level"] for i in items), key=lambda x: _RANK[x])
    res = {"level": level, "items": items, "checked_at": db.now_iso()}
    try:
        prev = db.get_state("health_level")
        db.set_state("health_last", json.dumps(res, ensure_ascii=False))
        db.set_state("health_level", level)
        if prev != level:
            log.log(30 if level != OK else 20, "HEALTH_%s %s", level,
                    "; ".join(f"{i['key']}={i['level']}" for i in items if i["level"] != OK))
    except Exception:
        pass
    return res


def last_result() -> dict[str, Any] | None:
    raw = db.get_state("health_last")
    return json.loads(raw) if raw else None


def posting_block_reason() -> str | None:
    """Mục lỗi chặn TOÀN BỘ đăng thật: Drive, ổ đĩa < 2 GB, SQLite."""
    r = last_result()
    if not r:
        return None
    for i in r["items"]:
        if i["level"] == ERROR and i["key"] in ("drive", "disk", "sqlite"):
            return f"{i['name']}: {i['message']}"
    return None


# ---------------- số đo tài nguyên (NFR-06/07) ----------------
def process_rss_mb() -> float:
    if sys.platform == "win32":
        class PMC(ctypes.Structure):
            _fields_ = [("cb", ctypes.c_ulong), ("PageFaultCount", ctypes.c_ulong),
                        ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                        ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]
        pmc = PMC()
        pmc.cb = ctypes.sizeof(PMC)
        k32, psapi = ctypes.WinDLL("kernel32"), ctypes.WinDLL("psapi")
        k32.GetCurrentProcess.restype = ctypes.c_void_p
        psapi.GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.POINTER(PMC), ctypes.c_ulong]
        h = k32.GetCurrentProcess()
        if psapi.GetProcessMemoryInfo(h, ctypes.byref(pmc), pmc.cb):
            return pmc.WorkingSetSize / 1024 ** 2
        return 0.0
    try:
        import resource
        return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
    except Exception:
        return 0.0


_cpu_prev = {"t": time.monotonic(), "c": sum(os.times()[:2])}


def cpu_percent() -> float:
    now, c = time.monotonic(), sum(os.times()[:2])
    dt = now - _cpu_prev["t"]
    pct = 100 * (c - _cpu_prev["c"]) / dt / (os.cpu_count() or 1) if dt > 0 else 0.0
    _cpu_prev.update(t=now, c=c)
    return round(pct, 1)


def tmp_file_count() -> int:
    from .publisher import TMP_DIR as d
    return sum(1 for _ in d.rglob("*") if _.is_file()) if d.exists() else 0


# ---------------- dọn dẹp định kỳ ----------------
def cleanup_old_logs(days: int = 7) -> int:
    n = 0
    limit = time.time() - days * 86400
    for f in cfg.LOG_DIR.glob("app.log.*"):
        if f.stat().st_mtime < limit:
            f.unlink(missing_ok=True)
            n += 1
    return n


def maintenance() -> None:
    from . import publisher
    age = int(cfg.load_settings().get("temp_file_max_age_min", 60)) * 60
    active = {f"job_{publisher.publisher.current}"} if publisher.publisher.current else set()
    tmp = publisher.TMP_DIR
    if tmp.exists():
        for p in tmp.iterdir():
            if p.name not in active and time.time() - p.stat().st_mtime > age:
                shutil.rmtree(p, ignore_errors=True) if p.is_dir() else p.unlink(missing_ok=True)
                log.info("TMP_CLEANED %s", p.name)
    cleanup_old_logs()
    backup.backup_daily()
    # snapshot mỗi 15 phút khi đang có job active (FR-32)
    if db.list_jobs(("QUEUED", "POSTING", "RETRY_WAIT")):
        last = db.get_state("last_snapshot_at") or ""
        if last < (datetime.now(db.VN_TZ) - timedelta(minutes=15)).strftime("%Y-%m-%d %H:%M:%S"):
            backup.snapshot("periodic")
    # bỏ số đo quá 30 ngày
    db._q("DELETE FROM metrics WHERE at < ?", ((datetime.now(db.VN_TZ) - timedelta(days=30)).strftime("%Y-%m-%d"),))


# ---------------- luồng nền: nhịp tim 1 phút, sức khỏe 5 phút ----------------
class Monitor:
    def __init__(self) -> None:
        self._thread: threading.Thread | None = None
        self._wake = threading.Event()
        self.last_check = 0.0

    def start_background(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._loop, name="health", daemon=True)
        self._thread.start()

    def request(self) -> None:
        self.last_check = 0.0
        self._wake.set()

    def tick(self) -> None:
        db.set_state("heartbeat", db.now_iso())  # Watchdog.beat()
        s = cfg.load_settings()
        if time.monotonic() - self.last_check >= int(s.get("health_interval_min", 5)) * 60:
            self.last_check = time.monotonic()
            run_checks()
            try:
                maintenance()
            except Exception:
                log.exception("MAINTENANCE_ERROR")
            db.add_metric(round(process_rss_mb(), 1), cpu_percent(), tmp_file_count())

    def _loop(self) -> None:
        while True:
            try:
                self.tick()
            except Exception:
                log.exception("HEALTH_LOOP_ERROR")
            self._wake.wait(int(cfg.load_settings().get("heartbeat_sec", 60)))
            self._wake.clear()


monitor = Monitor()
