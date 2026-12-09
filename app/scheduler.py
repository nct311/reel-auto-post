"""Scheduler - lịch đăng cả ngày (FR-12, NFR-02, FR-29, Luồng 2).

- Mỗi ngày lập 1 kế hoạch cố định (lưu SQLite): mỗi Page bật x mỗi buổi đã chọn (.1 sáng / .2 tối).
  Thứ tự Page trong buổi xáo theo ngày; giờ giữa 2 Page liên tiếp lệch ngẫu nhiên 10-25 phút -> không có 2 bài cùng phút.
- Trước giờ đăng (mặc định 90 phút) Scheduler ghép clip (Drive) + link (nhập trong tool) và tạo PostJob QUEUED đúng giờ.
  Có clip mà chưa có link -> Chờ link; dán link xong là tự kiểm tra lại ngay (không chờ 30 phút).
  Bài bị giữ khác được thử ghép lại mỗi 30 phút cho tới hết khung giờ.
- Quá khung giờ mà chưa đăng (app tắt, dừng khẩn cấp): KHÔNG đăng bù dồn dập; còn trong khung thì dời lên kèm giãn cách,
  hết khung thì ghi MISSED (Lỡ khung giờ) - giữ nhịp tối đa 2 Reel/Page/ngày.
- Bị khóa khi: chưa Hoàn tất đánh dấu lần đầu, đang Dừng khẩn cấp, đang khôi phục sau mất điện.
"""
from __future__ import annotations

import random
import threading
from datetime import datetime, timedelta
from typing import Any

from . import config as cfg
from . import db
from . import publisher as pub
from .logs import log

PLANNED, QUEUED, HELD, NO_CLIP, WAIT_LINK = "PLANNED", "QUEUED", "HELD", "NO_CLIP", "WAIT_LINK"
ALREADY_POSTED, SKIPPED_TOKEN, NO_PAGE_ID, MISSED = "ALREADY_POSTED", "SKIPPED_TOKEN", "NO_PAGE_ID", "MISSED"
PLAN_LABEL = {PLANNED: "Đã xếp giờ", QUEUED: "Đã tạo bài", HELD: "Bị giữ", NO_CLIP: "Chưa có clip", WAIT_LINK: "Chờ link",
              ALREADY_POSTED: "Đã đăng trước đó", SKIPPED_TOKEN: "Bỏ qua - token lỗi", NO_PAGE_ID: "Bỏ qua - chưa có ID",
              MISSED: "Lỡ khung giờ"}
OPEN_STATES = (PLANNED, HELD, NO_CLIP, WAIT_LINK)

LEAD_MIN = 90          # ghép + tạo bài trước giờ đăng
HELD_RECHECK_MIN = 30  # bài bị giữ: ghép lại mỗi 30 phút

_now = lambda: datetime.now(db.VN_TZ)  # noqa: E731 - thay được trong test
match_fn = None  # thay được trong test; mặc định match_service.match_one_page


def _fmt(t: datetime) -> str:
    return t.strftime("%Y-%m-%d %H:%M:%S")


def window(day: datetime, session: int, s: dict[str, Any] | None = None) -> tuple[datetime, datetime]:
    s = s or cfg.load_settings()
    tw = (s.get("time_windows") or {}).get("morning" if session == 1 else "evening") or \
        ("07:30-10:00" if session == 1 else "19:00-21:30")
    a, b = (x.strip() for x in tw.split("-"))
    mk = lambda hm: day.replace(hour=int(hm.split(":")[0]), minute=int(hm.split(":")[1]), second=0, microsecond=0)  # noqa: E731
    return mk(a), mk(b)


def locked_reason() -> str | None:
    if not db.first_run_completed():
        return "Chưa Hoàn tất đánh dấu lần đầu."
    if pub.is_stopped():
        return "Đang Dừng khẩn cấp."
    if db.get_state("recovery_in_progress") == "true":
        return "Đang khôi phục sau tắt đột ngột."
    return None


# ---------------- lập kế hoạch ngày ----------------
def make_plan(day: datetime) -> list[dict[str, Any]]:
    """Kế hoạch cố định cho 1 ngày. Gọi lại trong ngày trả về đúng kế hoạch đã lưu."""
    key = day.strftime("%Y-%m-%d")
    existing = db.plan_for_day(key)
    if existing:
        return existing
    s = cfg.load_settings()
    dry = bool(s["dry_run"])
    jmin, jmax = int(s.get("jitter_min", 10)), int(s.get("jitter_max", 25))
    rng = random.Random(f"plan|{key}")
    pages = [p for p in cfg.load_pages() if p.get("enabled", True)]
    tokens = cfg.load_tokens()
    rows: list[dict[str, Any]] = []
    for session in (1, 2):
        members = [p for p in pages if session in (p.get("slots") or [1, 2])]
        rng.shuffle(members)
        start, end = window(day, session, s)
        gaps = [rng.randint(jmin, jmax) for _ in members[1:]]
        offset = rng.randint(0, 4)
        room = int((end - start).total_seconds() // 60) - offset
        excess = sum(gaps) - room
        while excess > 0 and any(g > jmin for g in gaps):  # nén cho vừa khung, mỗi khoảng vẫn >= jitter_min
            for i in sorted(range(len(gaps)), key=lambda i: -gaps[i]):
                if excess <= 0 or gaps[i] <= jmin:
                    break
                gaps[i] -= 1
                excess -= 1
        t = start + timedelta(minutes=offset)
        for i, p in enumerate(members):
            if i:
                t += timedelta(minutes=gaps[i - 1])
            status, note = PLANNED, ""
            pid = str(p.get("page_id") or "")
            if not dry and (not pid or not tokens.get(pid)):
                status, note = NO_PAGE_ID, "Page chưa có page_id / token - không đăng thật được."
            if t > end:
                note = (note + " " if note else "") + "Khung giờ quá ngắn cho số Page - giờ này vượt khung."
            rows.append({"day": key, "page_folder": p["drive_folder"], "session": session,
                         "planned_at": _fmt(t), "status": status, "note": note})
    db.insert_plan(rows)
    db.journal("scheduler", key, "PLAN_CREATED", f"{len(rows)} bài, dry_run={dry}")
    log.info("PLAN_CREATED day=%s slots=%s dry_run=%s", key, len(rows), dry)
    return db.plan_for_day(key)


# ---------------- 1 nhịp Scheduler ----------------
def _match(folder: str, d: int, m: int) -> dict[str, Any]:
    if match_fn:
        return match_fn(folder, d, m)
    from . import match_service
    return match_service.match_one_page(folder, d, m)


def tick() -> dict[str, Any]:
    reason = locked_reason()
    if reason:
        return {"locked": reason}
    now = _now()
    s = cfg.load_settings()
    key = now.strftime("%Y-%m-%d")
    plan = make_plan(now)

    # TokenGuard 1 lần/ngày trước khung giờ đầu (FR-25): token sai -> Page bị loại khỏi lịch hôm đó ngay từ đầu.
    if db.get_state("token_guard_day") != key and not s["dry_run"]:
        from . import health
        states = health.validate_all_enabled()
        for r in plan:
            if r["status"] in OPEN_STATES and (states.get(r["page_folder"]) or {}).get("state") == "INVALID":
                db.update_plan(key, r["page_folder"], r["session"], status=SKIPPED_TOKEN,
                               note=states[r["page_folder"]]["message"])
        plan = db.plan_for_day(key)

    pages = {p["drive_folder"]: p for p in cfg.load_pages()}
    due: dict[str, list[dict[str, Any]]] = {}
    for r in plan:
        if r["status"] not in OPEN_STATES:
            continue
        planned = pub._parse(r["planned_at"])
        _, wend = window(now, r["session"], s)
        if now > max(wend, planned + timedelta(minutes=5)):
            db.update_plan(key, r["page_folder"], r["session"], status=MISSED,
                           note="Quá khung giờ mà chưa tạo được bài - không đăng bù (giữ tối đa 2 Reel/Page/ngày).")
            log.warning("PLAN_MISSED page=%s session=%s", r["page_folder"], r["session"])
            continue
        if now < planned - timedelta(minutes=LEAD_MIN):
            continue
        if r["status"] != PLANNED and r["checked_at"] and \
                r["checked_at"] > _fmt(now - timedelta(minutes=HELD_RECHECK_MIN)):
            continue
        due.setdefault(r["page_folder"], []).append(r)

    made = 0
    for folder, rows in due.items():
        page = pages.get(folder)
        if not page or not page.get("enabled", True):
            continue
        res = _match(folder, now.day, now.month)
        by_code = {x["code"]: x for x in res.get("rows", [])}
        for r in rows:
            code = f"{now.day}.{now.month}.{r['session']}"
            if res.get("error"):
                db.update_plan(key, folder, r["session"], checked_at=_fmt(now),
                               note=f"Chưa đọc được Drive: {res.get('message', '')} - sẽ thử lại.")
                continue
            x = by_code.get(code)
            if not x or x["status"] == "NO_CLIP":
                db.update_plan(key, folder, r["session"], status=NO_CLIP, checked_at=_fmt(now),
                               note="Chưa có clip mã này trong .done - sẽ kiểm tra lại.")
                continue
            if x["status"] == "ALREADY_POSTED":
                db.update_plan(key, folder, r["session"], status=ALREADY_POSTED, checked_at=_fmt(now),
                               note=x.get("message", ""))
                continue
            if x["status"] == "WAIT_LINK":
                db.update_plan(key, folder, r["session"], status=WAIT_LINK, checked_at=_fmt(now),
                               note="Có clip, chưa có link - dán link Shopee ở Hàng chờ › Nhập link.")
                continue
            if x["status"] != "READY":
                db.update_plan(key, folder, r["session"], status=HELD, checked_at=_fmt(now),
                               note=f"{x['status']}: {x.get('message', '')}")
                continue
            run_at = max(pub._parse(r["planned_at"]), now)
            er = pub.enqueue(page, x, run_at=run_at)
            if er["ok"]:
                db.update_plan(key, folder, r["session"], status=QUEUED, job_id=er["job"]["id"], checked_at=_fmt(now),
                               note="")
                made += 1
            elif er["code"] in ("SKIP_ALREADY_POSTED",):
                db.update_plan(key, folder, r["session"], status=ALREADY_POSTED, checked_at=_fmt(now), note=er["message"])
            elif er["code"] == "JOB_EXISTS":
                existing = [j for j in db.jobs_for_clip(x["clip"]["id"]) if j["status"] in pub.ACTIVE_STATES]
                db.update_plan(key, folder, r["session"], status=QUEUED, checked_at=_fmt(now),
                               job_id=existing[0]["id"] if existing else None, note="Đã có bài tạo tay cho clip này.")
            else:
                db.update_plan(key, folder, r["session"], status=HELD, checked_at=_fmt(now),
                               note=f"{er['code']}: {er['message']}")
    reschedule_overdue_jobs()
    return {"day": key, "created": made}


# ---------------- Thử lại 1 buổi bị giữ (nút trên Báo cáo ngày) ----------------
RETRYABLE = (HELD, NO_CLIP, WAIT_LINK, SKIPPED_TOKEN, NO_PAGE_ID)


def retry_slot(day: str, page_folder: str, session: int) -> dict[str, Any]:
    row = next((r for r in db.plan_for_day(day) if r["page_folder"] == page_folder and r["session"] == session), None)
    if not row:
        return {"ok": False, "message": "Không thấy buổi này trong kế hoạch."}
    if row["status"] == MISSED:
        return {"ok": False, "message": "Buổi này đã quá khung giờ - không đăng bù (tối đa 2 Reel/Page/ngày)."}
    if row["status"] not in RETRYABLE:
        return {"ok": False, "message": "Buổi này không ở trạng thái cần thử lại."}
    db.update_plan(day, page_folder, session, status=PLANNED if row["status"] in (SKIPPED_TOKEN, NO_PAGE_ID)
                   else row["status"], checked_at=None, note="Đã bấm Thử lại - kiểm tra lại ngay ở nhịp lịch kế tiếp.")
    log.info("PLAN_RETRY day=%s page=%s session=%s", day, page_folder, session)
    return {"ok": True, "message": "Đã đưa buổi này vào kiểm tra lại (clip, link, token) ngay."}


def link_saved(page_folder: str, code: str) -> None:
    """Vừa dán / đổi link: buổi đó được kiểm tra lại ngay ở nhịp lịch kế tiếp (không chờ 30 phút)."""
    try:
        d, m, sess = (int(x) for x in code.split("."))
    except ValueError:
        return
    day = f"{_now().year}-{m:02d}-{d:02d}"
    row = next((r for r in db.plan_for_day(day) if r["page_folder"] == page_folder and r["session"] == sess), None)
    if row and row["status"] in (HELD, NO_CLIP, WAIT_LINK):
        db.update_plan(day, page_folder, sess, checked_at=None, note="Đã có link - kiểm tra lại ngay.")
    scheduler.wake()


# ---------------- bài quá giờ (FR-29) ----------------
def reschedule_overdue_jobs() -> dict[str, int]:
    """Bài QUEUED theo lịch mà quá giờ > 5 phút (app tắt / dừng khẩn cấp): còn trong khung -> dời lên kèm giãn cách;
    hết khung -> hủy với ghi chú Lỡ khung giờ. Không bao giờ đăng bù dồn dập."""
    now = _now()
    s = cfg.load_settings()
    jmin, jmax = int(s.get("jitter_min", 10)), int(s.get("jitter_max", 25))
    moved = missed = 0
    overdue = [j for j in db.list_jobs((pub.QUEUED,)) if j["run_at"] < _fmt(now - timedelta(minutes=5))]
    t = now + timedelta(minutes=2)
    for j in overdue:
        plan = db._q("SELECT * FROM day_plan WHERE job_id=?", (j["id"],))
        if not plan:
            continue  # bài tạo tay: Publisher xử lý bình thường
        p = dict(plan[0])
        day = pub._parse(p["planned_at"])
        _, wend = window(day, p["session"], s)
        if t <= wend:
            pub._set(j, pub.QUEUED, run_at=_fmt(t), msg=f"Quá giờ kế hoạch - dời sang {_fmt(t)[11:16]} (không đăng dồn)")
            t += timedelta(minutes=random.randint(jmin, jmax))
            moved += 1
        else:
            pub._set(j, pub.CANCELLED, error_code="MISSED_WINDOW",
                     error_message="Quá khung giờ khi app tắt / dừng - không đăng bù. Có thể Tạo bài tay hôm sau.")
            db.update_plan(p["day"], p["page_folder"], p["session"], status=MISSED, note="Lỡ khung giờ (app tắt / dừng).")
            missed += 1
    if moved or missed:
        log.warning("OVERDUE_RESCHEDULED moved=%s missed=%s", moved, missed)
    return {"moved": moved, "missed": missed}


def plan_view(day: str) -> list[dict[str, Any]]:
    rows = db.plan_for_day(day)
    pages = {p["drive_folder"]: p for p in cfg.load_pages()}
    for r in rows:
        r["page_name"] = (pages.get(r["page_folder"]) or {}).get("page_name", r["page_folder"])
        r["label"] = PLAN_LABEL.get(r["status"], r["status"])
        j = db.get_job(r["job_id"]) if r.get("job_id") else None
        r["job_status"] = j["status"] if j else None
        r["job_label"] = pub.STATUS_LABEL.get(j["status"]) if j else None
    return rows


# ---------------- luồng nền ----------------
class SchedulerThread:
    def __init__(self) -> None:
        self._thread: threading.Thread | None = None
        self._wake = threading.Event()
        self.last: dict[str, Any] = {}

    def start_background(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._loop, name="scheduler", daemon=True)
        self._thread.start()

    def wake(self) -> None:
        self._wake.set()

    def _loop(self) -> None:
        while True:
            try:
                self.last = tick()
            except Exception:
                log.exception("SCHEDULER_ERROR")
            self._wake.wait(60)
            self._wake.clear()


scheduler = SchedulerThread()
