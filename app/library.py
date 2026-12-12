"""Quản lý Page + trạng thái Đã đăng / Chưa đăng của clip (mục 5, FR-05, FR-21, FR-22)."""
from __future__ import annotations

import json
from datetime import date, timedelta
from typing import Any

from . import config as cfg
from . import db
from .logs import log

SESSION_LABEL = {1: "Sáng", 2: "Tối"}


# ---------------- clip + trạng thái đăng ----------------
def clip_view() -> dict[str, Any]:
    """Clip của các Page đang có trong bảng (bỏ Page đã xóa), gắn Đã đăng / Chưa đăng theo PostHistory."""
    pages = {p["drive_folder"]: p for p in cfg.load_pages()}
    hist = db.history_map()
    groups: dict[str, dict[str, Any]] = {}
    counts = {"posted": 0, "unposted": 0, "pending": 0, "wait_link": 0}
    cutoff, excluded = cutoff_date(), _cutoff_excluded()
    q = _queue_info()
    for c in db.all_clips():
        page = pages.get(c["page_folder"])
        if page is None:
            continue
        h = hist.get(c["drive_id"])
        posted = h is not None
        counts["posted" if posted else "unposted"] += 1
        item = {
            "id": c["drive_id"], "page": c["page_folder"], "name": c["name"], "size": c["size"], "code": c["code_key"],
            "day": c["day"], "month": c["month"], "session": c["session"], "code_error": c["code_error"],
            "marked_dang": bool(c["marked_dang"]), "posted": posted,
            "src": h["src"] if h else None, "post_id": h["post_id"] if h else None,
            "posted_at": h["posted_at"] if h else None, "marked_at": h["marked_at"] if h else None,
        }
        # lần chạy đầu: clip có ngày <= ngày cắt được tick sẵn (trừ clip chủ shop đã bỏ tick)
        d = clip_date(c["day"], c["month"], cutoff)
        item["before_cutoff"] = d is not None and d <= cutoff
        item["cut_excluded"] = c["drive_id"] in excluded
        if not posted:   # Chưa đăng: tách rõ Chờ link (chưa có link) / Chờ đăng (đã lưu link, vào lịch) (11/12/2026)
            item.update(_queue_state(c, q))
            counts["pending" if item["queue"] != "WAIT_LINK" else "wait_link"] += 1
        pg = groups.setdefault(c["page_folder"], {"page": c["page_folder"], "page_name": page["page_name"],
                                                   "folders": {}})
        if c["code_key"]:
            fkey, label = c["code_key"], f"{c['code_key']} · {SESSION_LABEL[c['session']]}"
        else:
            fkey, label = "_bad", "Mã sai / không có mã"
        f = pg["folders"].setdefault(fkey, {"key": fkey, "label": label, "day": c["day"] or 0,
                                            "month": c["month"] or 0, "session": c["session"] or 9, "clips": []})
        f["clips"].append(item)
    out = []
    for folder in pages:  # giữ thứ tự bảng Page
        if folder not in groups:
            continue
        g = groups[folder]
        g["folders"] = sorted(g["folders"].values(), key=lambda x: (-x["month"], -x["day"], x["session"]))
        out.append(g)
    return {"pages": out, "counts": counts, "cutoff": cutoff_view(out), "first_run_completed": db.first_run_completed()}


_JOB_OPEN = ("QUEUED", "RETRY_WAIT", "POSTING")
_JOB_BAD = ("FAILED", "HELD", "NEEDS_CHECK")


def _queue_info() -> dict[str, Any]:
    """Đọc 1 lần: link đã lưu, bài theo clip / theo Page+mã, giờ lịch từng buổi."""
    links = {(r["page_folder"], r["code"]) for r in db._q("SELECT page_folder, code FROM post_links")}
    by_clip: dict[str, dict[str, Any]] = {}
    by_code: dict[tuple[str, str], dict[str, Any]] = {}
    for j in db.list_jobs(limit=2000):            # mới nhất trước: giữ bài mới nhất còn ý nghĩa
        if j["status"] == "CANCELLED":
            continue
        by_clip.setdefault(j.get("clip_id") or "", j)
        by_code.setdefault((j["page_folder"], j["code"]), j)
    plan = {(r["page_folder"], r["day"], r["session"]): r["planned_at"]
            for r in db._q("SELECT page_folder, day, session, planned_at FROM day_plan")}
    custom = {(r["page_folder"], r["day"], r["session"]): r["planned_at"]
              for r in db._q("SELECT page_folder, day, session, planned_at FROM slot_times")}
    return {"links": links, "by_clip": by_clip, "by_code": by_code, "plan": plan, "custom": custom}


def _preview_at(q: dict[str, Any], day: str, folder: str, session: int) -> str:
    """Ngày chưa lập lịch: giờ dự kiến (cùng cách tính với bảng Nhập link, không lưu gì)."""
    cache = q.setdefault("preview", {})
    if day not in cache:
        try:
            from datetime import datetime as _dt

            from . import scheduler
            rows = scheduler.compute_plan(_dt.strptime(day, "%Y-%m-%d").replace(tzinfo=db.VN_TZ))
            cache[day] = {(r["page_folder"], r["session"]): r["planned_at"] for r in rows}
        except Exception:  # không có giờ dự kiến thì hiện "theo lịch"
            cache[day] = {}
    return cache[day].get((folder, session), "")


def _queue_state(c: dict[str, Any], q: dict[str, Any]) -> dict[str, Any]:
    """Trạng thái clip chưa đăng: WAIT_LINK | PENDING (Chờ đăng) | POSTING | ERROR, kèm giờ sẽ đăng nếu biết."""
    code, folder = c["code_key"], c["page_folder"]
    job = q["by_clip"].get(c["drive_id"]) or (q["by_code"].get((folder, code)) if code else None)
    if job and job["status"] == "POSTING":
        return {"queue": "POSTING", "queue_label": "Đang đăng", "queue_at": ""}
    if job and job["status"] in _JOB_OPEN:
        return {"queue": "PENDING", "queue_label": "Chờ đăng", "queue_at": job["run_at"]}
    if job and job["status"] in _JOB_BAD:
        return {"queue": "ERROR", "queue_label": "Lỗi - xem Lịch sử", "queue_at": "",
                "queue_note": job.get("error_message") or ""}
    if code and (folder, code) in q["links"]:
        at = ""
        if c["day"] and c["month"] and c["session"]:
            year = date.today().year
            day = f"{year}-{int(c['month']):02d}-{int(c['day']):02d}"
            at = (q["custom"].get((folder, day, c["session"])) or q["plan"].get((folder, day, c["session"]))
                  or _preview_at(q, day, folder, c["session"]))
        return {"queue": "PENDING", "queue_label": "Chờ đăng", "queue_at": at}
    return {"queue": "WAIT_LINK", "queue_label": "Chờ link", "queue_at": ""}


# ---------------- lần chạy đầu: tự đánh dấu theo ngày cắt ----------------
CUTOFF_EXCLUDED_KEY = "cutoff_unmarked_ids"  # clip chủ shop đã bỏ đánh dấu tự động -> không tự tick lại
CUTOFF_APPLIED_KEY = "cutoff_applied"        # ngày cắt đã áp dụng đủ (sau 1 lượt quét Drive trọn vẹn)
IN_FLIGHT = ("QUEUED", "POSTING", "RETRY_WAIT", "NEEDS_CHECK")  # bài đang chạy: không tự đánh dấu


def cutoff_date() -> date:
    raw = str(cfg.load_settings().get("first_run_cutoff") or "2026-12-10")
    return date.fromisoformat(raw)


def clip_date(day: int | None, month: int | None, cutoff: date) -> date | None:
    """Mã D.M.S không có năm: lấy năm của ngày cắt; nếu ra ngày quá xa sau ngày cắt (> 6 tháng)
    thì coi là năm trước (vd ngày cắt 15/1, folder 20.12 -> 20/12 năm trước)."""
    if not day or not month:
        return None
    try:
        d = date(cutoff.year, int(month), int(day))
    except ValueError:  # ngày không có thật (vd 31.11) -> không đoán
        return None
    if d > cutoff + timedelta(days=183):
        try:
            d = date(cutoff.year - 1, int(month), int(day))
        except ValueError:
            return None
    return d


def _cutoff_excluded() -> set[str]:
    try:
        return set(json.loads(db.get_state(CUTOFF_EXCLUDED_KEY, "[]") or "[]"))
    except ValueError:
        return set()


def auto_mark_cutoff() -> dict[str, Any]:
    """Chỉ chạy khi CHƯA Hoàn tất đánh dấu lần đầu: mọi clip trong folder ngày/buổi có ngày <= ngày cắt
    tự ghi PostHistory nguồn AUTO_CUTOFF_7_12. Folder sau ngày cắt giữ Chưa đăng. Clip chủ shop đã bỏ
    đánh dấu thì không tự tick lại. Gọi lại nhiều lần vẫn an toàn (INSERT OR IGNORE)."""
    cutoff = cutoff_date()
    catch_up = db.first_run_completed()
    if catch_up and db.get_state(CUTOFF_APPLIED_KEY) == cutoff.isoformat():
        return {"ok": True, "added": 0, "skipped": "FIRST_RUN_DONE"}
    # catch_up: máy đã Hoàn tất lần đầu với ngày cắt CŨ (vd 7/12) -> bù 1 lần cho tới ngày cắt mới (10/12)
    pages = {p["drive_folder"] for p in cfg.load_pages()}
    posted = db.posted_ids()
    excluded = _cutoff_excluded()
    busy = {j["clip_id"] for j in db.list_jobs(IN_FLIGHT, limit=5000)} if catch_up else set()
    todo = []
    for c in db.all_clips():
        if c["page_folder"] not in pages or c["drive_id"] in posted or c["drive_id"] in excluded:
            continue
        if c["drive_id"] in busy:
            continue
        d = clip_date(c["day"], c["month"], cutoff)
        if d is not None and d <= cutoff:
            todo.append(c)
    added = db.mark_manual(todo, db.SRC_AUTO_CUTOFF)[0] if todo else 0
    if added:
        log.info("%s cutoff=%s added=%s pages=%s", "CUTOFF_CATCH_UP" if catch_up else "FIRST_RUN_AUTO_CUTOFF",
                 cutoff.isoformat(), added,
                 sorted({c["page_folder"] for c in todo}))
    return {"ok": True, "added": added}


def cutoff_scan_done() -> None:
    """Gọi sau 1 lượt quét Drive KHÔNG lỗi: ngày cắt hiện tại đã áp dụng cho đủ mọi Page -> không bù lại nữa."""
    if db.first_run_completed():
        db.set_state(CUTOFF_APPLIED_KEY, cutoff_date().isoformat())


def cutoff_view(groups: list[dict[str, Any]]) -> dict[str, Any]:
    """Danh sách folder ngày/buổi đang có clip tự đánh dấu theo ngày cắt (cho màn đánh dấu lần đầu)."""
    folders, total = [], 0
    for g in groups:
        for f in g["folders"]:
            ids = [c["id"] for c in f["clips"] if c["src"] == db.SRC_AUTO_CUTOFF]
            if ids:
                total += len(ids)
                folders.append({"page": g["page"], "page_name": g["page_name"], "label": f["label"], "ids": ids,
                                "clips": len(f["clips"])})
    c = cutoff_date()
    return {"date": c.isoformat(), "label": f"{c.day}/{c.month}", "total": total, "folders": folders,
            "excluded": len(_cutoff_excluded())}


def mark_posted(ids: list[str]) -> dict[str, Any]:
    """Đánh dấu đã đăng thủ công. Đang ở chế độ lần đầu -> MANUAL_FIRST_RUN, sau đó -> MANUAL."""
    clips = db.clips_by_ids(list(dict.fromkeys(ids)))
    if not clips:
        return {"ok": False, "message": "Không có clip hợp lệ nào được chọn."}
    first_run = not db.first_run_completed()
    src = db.SRC_FIRST_RUN if first_run else db.SRC_MANUAL
    added, skipped = db.mark_manual(clips, src)
    log.info("%s added=%s skipped_already=%s pages=%s", "FIRST_RUN_MARKED" if first_run else "MANUAL_MARKED",
             added, skipped, sorted({c["page_folder"] for c in clips}))
    return {"ok": True, "src": src, "added": added, "skipped": skipped,
            "message": f"Đã đánh dấu {added} clip là Đã đăng" + (f" ({skipped} clip đã có từ trước)" if skipped else "")}


def unmark_posted(drive_id: str) -> dict[str, Any]:
    r = unmark_many([drive_id])
    if not r["ok"]:
        return r
    return {"ok": True, "message": f"Đã bỏ đánh dấu {r['names'][0]}."}


def unmark_many(ids: list[str]) -> dict[str, Any]:
    """Bỏ đánh dấu Đã đăng (thủ công hoặc tự động theo ngày cắt). Bài app đã đăng thật không bỏ được.
    Clip tự đánh dấu bị bỏ thì ghi nhớ để lần quét sau không tự tick lại."""
    names, auto, refused = [], [], 0
    for i in dict.fromkeys(ids):
        row = db.unmark_manual(i)
        if row is None:
            refused += 1
            continue
        names.append(row["file_name"])
        auto.append(i)  # mọi clip chủ shop bỏ đánh dấu: không bao giờ tự tick lại (kể cả lượt bù ngày cắt)
        log.info("UNMARK_POSTED page=%s clip=%s src=%s", row["page_folder"], row["file_name"], row["src"])
    if auto:
        db.set_state(CUTOFF_EXCLUDED_KEY, json.dumps(sorted(_cutoff_excluded() | set(auto))))
    if not names:
        return {"ok": False, "message": "Chỉ bỏ được đánh dấu thủ công / tự động; bài app đã đăng thật không bỏ được."}
    msg = f"Đã bỏ đánh dấu {len(names)} clip" + (f" ({refused} clip app đã đăng thật - giữ nguyên)" if refused else "")
    return {"ok": True, "names": names, "count": len(names), "message": msg}


def complete_first_run() -> dict[str, Any]:
    db.set_state("first_run_completed", "true")
    db.set_state("first_run_completed_at", db.now_iso())
    db.set_state(CUTOFF_APPLIED_KEY, cutoff_date().isoformat())
    log.info("FIRST_RUN_COMPLETED history=%s", db.history_count())
    return {"ok": True}


# ---------------- Page ----------------
def save_page_configs(items: list[dict[str, Any]]) -> int:
    """Nút 'Lưu cấu hình ngày': lưu enabled / slots / botcake_enabled cho nhiều Page."""
    pages = cfg.load_pages()
    by = {p["drive_folder"]: p for p in pages}
    n = 0
    for it in items:
        p = by.get(it.get("drive_folder"))
        if not p:
            continue
        if "enabled" in it:
            p["enabled"] = bool(it["enabled"])
        if "botcake_enabled" in it:
            p["botcake_enabled"] = bool(it["botcake_enabled"])
        if "botcake_auto" in it:
            p["botcake_auto"] = bool(it["botcake_auto"])
        if "comment_reply" in it:
            p["comment_reply"] = bool(it["comment_reply"])
        if "browser_cart" in it:
            p["browser_cart"] = bool(it["browser_cart"])
        if "browser_banner_fail" in it:
            p["browser_banner_fail"] = "stop" if it["browser_banner_fail"] == "stop" else "post"
        if "slots" in it:
            p["slots"] = sorted({int(x) for x in it["slots"] if int(x) in (1, 2)})
        n += 1
    cfg.save_pages(pages)
    log.info("PAGE_CONFIG_SAVED count=%s", n)
    return n


def delete_pages(folders: list[str]) -> list[str]:
    """Xóa Page khỏi bảng + ghi danh sách đã xóa. Không đụng Drive, không xóa lịch sử."""
    pages = cfg.load_pages()
    deleted = cfg.load_deleted_pages()
    gone = [p for p in pages if p["drive_folder"] in folders]
    if not gone:
        return []
    keep = [p for p in pages if p["drive_folder"] not in folders]
    archive = cfg.load_deleted_page_configs()
    for p in gone:
        archive[p["drive_folder"]] = p
        if p["drive_folder"] not in deleted:
            deleted.append(p["drive_folder"])
        log.info("PAGE_DELETED %s", p["drive_folder"])
    cfg.save_pages(keep, deleted, archive)
    return [p["drive_folder"] for p in gone]


def restore_page(folder: str) -> bool:
    pages = cfg.load_pages()
    deleted = cfg.load_deleted_pages()
    if folder not in deleted:
        return False
    archive = cfg.load_deleted_page_configs()
    old = archive.pop(folder, None)
    if not any(p["drive_folder"] == folder for p in pages):
        pages.append(old or cfg.new_page_entry(folder, cfg.page_name_from_folder(folder)))
    deleted.remove(folder)
    cfg.save_pages(pages, deleted, archive)
    log.info("PAGE_RESTORED %s", folder)
    return True
