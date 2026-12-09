"""Luồng 2 - ghép clip (Drive) với link Shopee (nhập trong tool) cho 1 Page / 1 ngày.

Mỗi Page tốn 2 lệnh rclone lsjson chỉ đọc (gốc Page + .done). Không tải file nào từ Drive:
link lấy từ bảng post_links (form Nhập link), không còn file txt.
"""
from __future__ import annotations

import copy
import shutil
from datetime import datetime, timedelta, timezone
from typing import Any

from . import config as cfg
from . import content, db, rclone_client
from .logs import log
from .matcher import match_page

VN_TZ = timezone(timedelta(hours=7))
LAST_READY: dict[tuple[str, str], dict[str, Any]] = {}
TMP_DIR = cfg.ROOT / "tmp"


def today_vn() -> datetime:
    return datetime.now(VN_TZ)


def _page_path(folder: str) -> str:
    s = cfg.load_settings()
    return f"{s['drive_remote']}:{s['drive_path']}/{folder}"


def match_one_page(drive_folder: str, day: int, month: int) -> dict[str, Any]:
    s = cfg.load_settings()
    timeout = int(s["command_timeout_sec"])
    page = next((p for p in cfg.load_pages() if p["drive_folder"] == drive_folder), None)
    if page is None:
        return {"page": drive_folder, "error": "PAGE_NOT_FOUND", "message": "Không có Page này trong bảng."}
    if not page.get("enabled", True):
        return {"page": drive_folder, "rows": [], "skipped": "Page đang tắt."}
    base = _page_path(drive_folder)
    try:
        root, _ = rclone_client.lsjson(base, timeout)
        has_done = any(e["IsDir"] and e["Name"] == ".done" for e in root)
        done, _ = rclone_client.lsjson(f"{base}/.done", timeout) if has_done else ([], [])
    except rclone_client.RcloneError as e:
        log.warning("MATCH_DRIVE_ERROR page=%s %s", drive_folder, e.code)
        return {"page": drive_folder, "error": e.code, "message": e.message, "rows": []}

    result = match_page(page, day, month, done, lambda code: db.get_link(drive_folder, code), db.posted_ids())
    content.enrich_rows(page, result["rows"])  # caption + 6 hashtag, comment link, gói Botcake - tự sinh
    for r in result["rows"]:  # Phase 4: nút "Tạo bài" lấy dữ liệu từ lần ghép gần nhất ở server
        if r["status"] == "READY":
            LAST_READY[(drive_folder, r["code"])] = copy.deepcopy({**r, "doc": r.get("doc")})
        else:
            LAST_READY.pop((drive_folder, r["code"]), None)
    for r in result["rows"]:
        for pc in r.get("posted_clips", []):
            log.info("SKIP_ALREADY_POSTED page=%s clip=%s", drive_folder, pc["name"])
        if r.get("doc"):
            r["doc"]["code"] = r["code"]
        log.info("MATCH page=%s code=%s status=%s", drive_folder, r["code"], r["status"])
    return result


def cleanup_tmp(max_age_sec: int = 3600) -> int:
    """Dọn file/folder tạm quá hạn (mục 2, 15.1)."""
    if not TMP_DIR.exists():
        return 0
    import time
    n = 0
    for p in TMP_DIR.iterdir():
        if time.time() - p.stat().st_mtime > max_age_sec:
            shutil.rmtree(p, ignore_errors=True) if p.is_dir() else p.unlink(missing_ok=True)
            n += 1
    return n
