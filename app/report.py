"""Báo cáo ngày + Lịch sử có lọc (FR-17); đọc log lỗi cho gói Gửi Log."""
from __future__ import annotations

import hashlib
import re
from datetime import datetime, timedelta
from typing import Any

from . import botcake_push
from . import config as cfg
from . import db
from . import meta_client as meta
from . import publisher as pub
from . import scheduler

POSTED_SET = set(pub.POSTED_STATES)
UNPOSTED_SET = {pub.QUEUED, pub.POSTING, pub.RETRY_WAIT, pub.FAILED, pub.NEEDS_CHECK, pub.HELD,
                pub.SKIPPED, pub.SIMULATED, pub.CANCELLED}

# Mã lỗi -> 1 câu hướng dẫn tiếng Việt (NFR-10)
GUIDE = {
    "TOKEN_INVALID_190": "Lấy token Page mới, dán vào Cài đặt Page, bấm Test token.",
    "TOKEN_MISSING": "Dán token cho Page trong Cài đặt Page.",
    "PAGE_NO_ID": "Dán page_id cho Page trong Cài đặt Page.",
    "META_RATE_LIMIT": "Không cần làm gì - app tự chờ hết giờ tạm dừng rồi đăng tiếp.",
    "META_NETWORK_ERROR": "Kiểm tra mạng. App tự thử lại tối đa 3 lần.",
    "META_TEMPORARY": "Meta lỗi tạm thời - app tự thử lại; hết lượt thì bấm Thử lại sau.",
    "META_PERMISSION": "Token thiếu quyền pages_manage_posts / pages_read_engagement - tạo token mới đủ quyền.",
    "META_ERROR": "Đọc chi tiết lỗi; sửa xong bấm Thử lại.",
    "RCLONE_COPY_FAILED": "Kiểm tra mạng / clip còn trên Drive, rồi bấm Thử lại.",
    "TASK_TIMEOUT": "Lệnh chạy quá lâu đã bị hủy - kiểm tra mạng; app tự thử lại.",
    "RECONCILE_UNSURE": "Mở Page xem Reel đã lên chưa, rồi bấm 'Đã có trên Page' hoặc 'Chưa có - đăng lại'.",
    "FIRST_RUN_LOCK": "Hoàn tất đánh dấu lần đầu ở màn Quản lý.",
    "MISSED_WINDOW": "App tắt / dừng qua khung giờ - nếu cần, Tạo bài tay ở Hàng chờ.",
    "WAIT_LINK": "Dán link Shopee cho bài này ở Hàng chờ › Nhập link - tool tự sinh caption và tự đăng.",
}


def _day_bounds(day: str) -> tuple[str, str]:
    d = datetime.strptime(day, "%Y-%m-%d")
    return day + " 00:00:00", (d + timedelta(days=1)).strftime("%Y-%m-%d") + " 00:00:00"


def daily(day: str) -> dict[str, Any]:
    plan = scheduler.plan_view(day)
    a, b = _day_bounds(day)
    jobs = [j for j in db.list_jobs(limit=5000) if a <= j["run_at"] < b or a <= j["created_at"] < b]
    st = lambda *xs: [j for j in jobs if j["status"] in xs]  # noqa: E731
    held_plan = [r for r in plan if r["status"] in (scheduler.HELD, scheduler.NO_CLIP, scheduler.WAIT_LINK)]
    # 1 danh sách duy nhất "Bài bị giữ / lỗi", mỗi dòng có cách Thử lại
    problems = []
    for j in st(pub.FAILED, pub.NEEDS_CHECK, pub.HELD, pub.COMMENT_FAILED):
        act = {pub.FAILED: "retry", pub.HELD: "retry", pub.COMMENT_FAILED: "retry_comment"}.get(j["status"])
        if j["status"] in (pub.FAILED, pub.HELD) and j["step"] in pub.AFTER_FINISH:
            act = None
        problems.append({"kind": "job", "id": j["id"], "action": act,
                         "page": j["page_name"], "code": j["code"], "status": pub.STATUS_LABEL[j["status"]],
                         "error_code": j["error_code"], "message": j["error_message"],
                         "guide": GUIDE.get(j["error_code"] or "", "")})
    # "Lỡ khung giờ" (app tắt) không xử lý được (không đăng bù) -> không tính là Lỗi, chỉ ghi ở Lịch đăng hôm nay.
    for r in held_plan + [r for r in plan if r["status"] in (scheduler.SKIPPED_TOKEN, scheduler.NO_PAGE_ID)]:
        code = (r["note"] or "").split(":")[0]
        problems.append({"kind": "plan", "day": day, "page_folder": r["page_folder"], "session": r["session"],
                         "action": "link" if r["status"] == scheduler.WAIT_LINK
                         else "plan_retry" if r["status"] in scheduler.RETRYABLE else None,
                         "page": r["page_name"], "code": f"buổi {'sáng' if r['session'] == 1 else 'tối'}",
                         "status": r["label"], "error_code": code if code in GUIDE else r["status"],
                         "message": r["note"], "guide": GUIDE.get(code, GUIDE.get(r["status"], "")),
                         "link_code": f"{int(day[8:10])}.{int(day[5:7])}.{r['session']}"})
    times = [r["planned_at"][11:16] for r in plan]
    return {
        "day": day,
        "planned": len(plan),
        "queued": len(st(pub.QUEUED, pub.RETRY_WAIT, pub.POSTING)),
        "posted": len(st(*pub.POSTED_STATES)),
        "simulated": len(st(pub.SIMULATED)),
        "held": len(held_plan) + len(st(pub.HELD)),
        "failed": len(st(pub.FAILED, pub.NEEDS_CHECK)),
        "missed": len([r for r in plan if r["status"] == scheduler.MISSED]),
        "comment_first": len(st(pub.PIN_AUTO_DONE)),
        "comment_not_first": len([j for j in st(pub.POSTED) if j.get("comment_status") == "OK"]),
        "ai_unconfirmed": [{"page": j["page_name"], "code": j["code"], "post_id": j["post_id"]}
                           for j in st(*pub.POSTED_STATES) if j.get("ai_label_status") != pub.AI_CONFIRMED],
        "same_minute": len(times) - len(set(times)),
        "errors": len(problems),  # số "Lỗi" trên giao diện = đúng số dòng danh sách Bài bị giữ / lỗi
        "problems": problems,
        "plan": plan,
    }


def history(*, day_from: str = "", day_to: str = "", page: str = "", status: str = "", posted: bool = True,
            unposted: bool = True, page_no: int = 1, per_page: int = 50) -> dict[str, Any]:
    rows = db.list_jobs(limit=20000)
    allowed = (POSTED_SET if posted else set()) | (UNPOSTED_SET if unposted else set())
    out = []
    for j in rows:
        d = j["run_at"][:10]
        if day_from and d < day_from or day_to and d > day_to:
            continue
        if page and j["page_folder"] != page:
            continue
        if status and j["status"] != status:
            continue
        if j["status"] not in allowed:
            continue
        j["label"] = pub.STATUS_LABEL.get(j["status"], j["status"])
        j["guide"] = GUIDE.get(j["error_code"] or "", "")
        if j["status"] in POSTED_SET and j.get("post_id") and not str(j["post_id"]).startswith("video:"):
            j["botcake"] = botcake_push.status_for(j["page_folder"], j["code"])
        out.append(j)
    total = len(out)
    pages = max(1, -(-total // per_page))
    page_no = min(max(1, int(page_no)), pages)  # không bao giờ trả "Trang 2/1" rỗng
    start = (page_no - 1) * per_page
    return {"total": total, "page_no": page_no, "pages": pages, "rows": out[start:start + per_page]}


def delete_filtered(**filters: Any) -> dict[str, Any]:
    """Nút Xóa tất cả: xóa mọi dòng đang khớp bộ lọc, BỎ QUA bài Đang chờ / Đang đăng."""
    rows = history(**filters, page_no=1, per_page=1_000_000)["rows"]
    deleted = skipped = 0
    for j in rows:
        if j["status"] in pub.DELETE_BLOCKED:
            skipped += 1
            continue
        if pub.delete_job(j["id"])["ok"]:
            deleted += 1
    msg = f"Đã xóa {deleted} dòng khỏi Lịch sử (Reel trên Facebook không bị xóa)."
    if skipped:
        msg += f" Giữ lại {skipped} bài Đang chờ / Đang đăng."
    return {"ok": True, "deleted": deleted, "skipped": skipped, "message": msg}


def stamp(day: str = "") -> str:
    """Dấu thay đổi rẻ cho màn Lịch sử / Báo cáo: giao diện chỉ tải lại khi dấu này đổi."""
    j = db._q("SELECT COUNT(*), COALESCE(MAX(updated_at), '') FROM post_jobs")[0]
    e = db._q("SELECT COALESCE(MAX(id), 0) FROM job_events")[0]
    p = db._q("SELECT COUNT(*), COALESCE(group_concat(status || ':' || COALESCE(job_id, '') || ':' || "
              "COALESCE(note, ''), '|'), '') FROM day_plan WHERE day = ?", (day,))[0]
    raw = f"{j[0]}|{j[1]}|{e[0]}|{p[0]}|{p[1]}|{day}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


FULL_POST_ID = re.compile(r"^\d+_\d+$")
COMMENT_STATE = {pub.PIN_AUTO_DONE: "PIN_AUTO_DONE", pub.COMMENT_FAILED: "COMMENT_FAILED"}


def reel_url(job: dict[str, Any]) -> str:
    """Link mở Reel: facebook.com/reel/{video_id}; chưa có video_id thì mở theo ID bài {page_id}_{post_id}."""
    if job.get("video_id"):
        return f"https://www.facebook.com/reel/{job['video_id']}"
    return f"https://www.facebook.com/{job['post_id']}"


def posted(*, day: str = "", page: str = "", limit: int = 500) -> dict[str, Any]:
    """Bài đăng thành công: chỉ bài ĐÃ ĐĂNG THẬT có post_id đầy đủ (không DRY_RUN, không đang đăng, không lỗi đăng)."""
    out = []
    hist = db.history_map()
    for j in db.list_jobs(pub.POSTED_STATES, limit=20000):
        raw = str(j.get("post_id") or "")
        if j.get("dry_run") or not raw or raw.startswith("video:") or not raw.replace("_", "").isdigit():
            continue  # chưa có post_id thật (Meta chưa trả / kiểm tay) -> không vào khối này
        pid = meta.full_post_id(j["page_id"], raw)  # bài cũ lưu post_id trần -> hiện ID đầy đủ
        h = hist.get(j["clip_id"]) or {}
        at = h.get("posted_at") or j["updated_at"]  # giờ Reel lên (ghi lúc có post_id)
        if day and not (j["run_at"][:10] == day or at[:10] == day):
            continue
        if page and j["page_folder"] != page:
            continue
        if j["status"] == pub.PIN_AUTO_DONE:
            cmt = "PIN_AUTO_DONE"
        elif j.get("comment_status") == "OK":
            cmt = "COMMENT_POSTED"
        elif j.get("comment_status") == "SKIPPED":
            cmt = "NO_COMMENT"
        else:
            cmt = "COMMENT_FAILED"
        out.append({"id": j["id"], "at": at, "page_folder": j["page_folder"], "page_name": j["page_name"],
                    "code": j["code"], "post_id": pid, "url": reel_url(j), "comment": cmt,
                    "ai_label": "CONFIRMED" if j.get("ai_label_status") == pub.AI_CONFIRMED else "UNCONFIRMED"})
    out.sort(key=lambda x: x["at"], reverse=True)
    return {"total": len(out), "rows": out[:limit]}


LOG_RE = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d),\d+ (\w+) (.*)$")


def logs(*, level: str = "", page: str = "", q: str = "", limit: int = 500) -> list[dict[str, Any]]:
    f = cfg.LOG_DIR / "app.log"
    if not f.exists():
        return []
    with open(f, "rb") as fh:
        fh.seek(0, 2)
        size = fh.tell()
        fh.seek(max(0, size - 3 * 1024 * 1024))
        text = fh.read().decode("utf-8", errors="replace")
    levels = {"ERROR": ("ERROR", "CRITICAL"), "WARNING": ("WARNING", "ERROR", "CRITICAL")}.get(level.upper())
    out = []
    for line in reversed(text.splitlines()):
        m = LOG_RE.match(line)
        if not m:
            continue
        at, lv, msg = m.groups()
        if levels and lv not in levels:
            continue
        if page and page not in msg:
            continue
        if q and q.lower() not in msg.lower() and q.lower() not in GUIDE.get(msg.split(" ", 1)[0], "").lower():
            continue
        code = msg.split(" ", 1)[0]
        out.append({"at": at, "level": lv, "code": code, "message": msg, "guide": GUIDE.get(code, "")})
        if len(out) >= limit:
            break
    return out

