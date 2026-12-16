"""Phase 4 - Publisher: đăng 1 Reel qua Graph API chính thức (Luồng 3, FR-13/14/15, FR-23..26, FR-28/29).

Một luồng nền duy nhất -> 1 Reel tại 1 thời điểm. Mỗi bước ghi checkpoint vào SQLite trước khi làm
bước rủi ro tiếp theo, nên tắt app / mất mạng giữa chừng không làm đăng trùng:

  NEW -> DOWNLOADED -> STARTED(video_id) -> UPLOADED -> FINISH_SENT -> FINISHED -> HISTORY_SAVED -> DONE

- Trước FINISH_SENT: Reel chưa thể lên Page -> thử lại an toàn từ đầu.
- Từ FINISH_SENT trở đi: Reel có thể đã lên -> KHÔNG đăng lại, chỉ đối chiếu video với Meta (FR-24);
  không chắc chắn thì chuyển NEEDS_CHECK (kiểm tra tay).
- Khóa chống trùng = ID file Drive của clip, kiểm tra khi tạo bài và ngay trước khi đăng (FR-14).

Lịch đăng cả ngày cho 15 Page (Scheduler, jitter giữa các Page) là Phase 5. Phase 4 tạo bài từ hàng chờ
và đăng ngay (bài test), vẫn giữ giãn cách 10-25 phút giữa 2 Reel thật.
"""
from __future__ import annotations

import random
import re
import shutil
import tempfile
import threading
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable

from . import botcake_push, browser_post, browser_tpl, cart_comment, comment_reply, video_check
from . import config as cfg
from . import caption as caption_mod
from . import db
from . import meta_client as meta
from . import rclone_client
from .logs import log

# ---- trạng thái bài (mục 8) ----
QUEUED = "QUEUED"
POSTING = "POSTING"
RETRY_WAIT = "RETRY_WAIT"
PIN_PENDING = "PIN_PENDING"        # (cũ, trước 08/12/2026) chờ ghim tay - bài mới không còn trạng thái này
# Reel + comment link đã đăng, tool đã kiểm qua Graph API: comment link là comment cấp 1 ĐẦU TIÊN của Reel.
# Graph API không có lệnh ghim (is_pinned chỉ đọc) -> đây KHÔNG phải ghim thật, chỉ là "đứng đầu, đã kiểm".
PIN_AUTO_DONE = "PIN_AUTO_DONE"
PIN_AUTO_FIRST = "AUTO_FIRST"            # pin_status: comment link là comment đầu tiên
PIN_AUTO_NOT_FIRST = "AUTO_NOT_FIRST"    # pin_status: đã có comment khác đứng trước (không cần làm gì thêm)
PIN_AUTO_UNCHECKED = "AUTO_UNCHECKED"    # pin_status: Meta chưa trả được kết quả kiểm (không cần làm gì thêm)
CART_PENDING = "CART_PENDING"      # (cũ) chờ gắn giỏ tay - từ 08/12/2026 thay bằng dòng "Link mua giảm 20%" ở caption + comment, bài mới không còn bước này
CART_DONE = "CART_DONE"
# 12/12/2026: tài liệu Meta (Reels Publishing API, Page /video_reels, Video node) không có tham số / trường gắn thẻ
# sản phẩm hay giỏ hàng cho Reel của Page - chỉ có place (vị trí) và collaborators. Không bịa endpoint; Lịch sử nói rõ.
CART_API_TEXT = ("Giỏ hàng: Reel đăng qua API nên không gắn được giỏ hàng (Graph API không có lệnh gắn sản phẩm "
                 "cho Reel của Page) - link trong caption chỉ là link bấm được.")


CART_BROWSER = "CART_BROWSER_CHOSEN"   # đăng qua trình duyệt, tool đã bấm chọn gợi ý giỏ hàng trước khi Đăng
CART_FALLBACK = "CART_FALLBACK"         # "CART_FALLBACK:<mã>" - trình duyệt không được, đã đăng qua API (không giỏ)
BANNER_FAIL = "BANNER_FAIL"             # "BANNER_FAIL:<mã>" - đã đăng qua trình duyệt nhưng CHƯA gắn được biểu ngữ
CART_TPL = "CART_TEMPLATE"              # đăng theo mẫu thao tác của Page: tool làm đủ các bước Tùy chỉnh / link / Lưu đã ghi
CART_MANUAL = "CART_MANUAL"             # "CART_MANUAL:seen|unseen" - dừng ở bước caption, chủ shop tự gắn biểu ngữ


def cart_info(job: dict[str, Any]) -> dict[str, str]:
    """Trạng thái giỏ hàng thật của bài đã đăng - không bao giờ báo đã gắn khi chưa gắn."""
    cs = str(job.get("cart_status") or "")
    if cs == CART_DONE:
        return {"state": "done", "text": "Giỏ hàng: đã gắn (xác nhận tay)."}
    name = str(cfg.load_settings().get("browser_link_name") or browser_post.LINK_NAME)
    if cs == CART_BROWSER:
        return {"state": "browser", "text": f"Biểu ngữ sản phẩm: đã gắn \"{name}\" (đăng qua trình duyệt - tool đã nhập link "
                                            "Shopee chính, thấy dấu tích xanh và bấm Lưu trước khi Đăng; ảnh từng bước trong "
                                            "logs/browser_shots). Nhãn hoa hồng do Facebook xét - mở Reel bằng tài khoản khách "
                                            "để chắc chắn."}
    if cs == CART_TPL:
        return {"state": "browser", "text": f"Biểu ngữ sản phẩm: tool làm đủ các bước theo mẫu thao tác (Tùy chỉnh, "
                                            f"link Shopee chính, tên \"{name}\", Lưu) trước khi Đăng - ảnh từng bước trong "
                                            "logs/browser_shots. Mở Reel bằng tài khoản khách để chắc chắn."}
    if cs.startswith(CART_MANUAL):
        seen = cs.endswith(":seen")
        return {"state": "manual", "text": "Biểu ngữ sản phẩm: dừng ở bước caption, bạn tự gắn trên cửa sổ Facebook (tool "
                                           "không tự bấm Tùy chỉnh / đổi tên) - " + (
                    f"tool thấy chữ \"{name}\" trên khung đăng trước khi Đăng." if seen else
                    f"tool KHÔNG thấy chữ \"{name}\" trên khung đăng trước khi Đăng, mở Reel kiểm tra biểu ngữ.")}
    if cs.startswith(BANNER_FAIL):
        code = cs.split(":", 1)[1] if ":" in cs else ""
        return {"state": "fallback", "code": code,
                "text": f"Biểu ngữ sản phẩm: CHƯA gắn được (mã {code}: {browser_post.REASON.get(code, code)}). Reel vẫn "
                        "đăng qua trình duyệt theo cài đặt Page."}
    if cs.startswith(CART_FALLBACK):
        code = cs.split(":", 1)[1] if ":" in cs else ""
        return {"state": "fallback", "code": code,
                "text": f"Biểu ngữ sản phẩm: CHƯA gắn được (mã {code}: {browser_post.REASON.get(code, code)}) - tool dừng phần "
                        "trình duyệt trước khi bấm Đăng, bài đăng qua API thay thế (không có biểu ngữ) hoặc dừng hẳn theo cài đặt Page."}
    if cart_comment.get(str(job.get("post_id") or "")).get("status") == cart_comment.POSTED:
        return {"state": "comment", "text": "Giỏ hàng: Reel đăng qua API (không có lệnh gắn giỏ) - tool đã đăng comment "
                                            "Set link của Page để Facebook quét link. Giỏ có hiện hay không chưa xác nhận "
                                            "được qua API: mở Reel bằng tài khoản khách để kiểm tra."}
    return {"state": "api_no_cart", "text": CART_API_TEXT}
POSTED = "POSTED"                  # Reel + comment link đã đăng (comment không đứng đầu / chưa kiểm được)
COMMENT_FAILED = "COMMENT_FAILED"  # Reel đã lên, comment link lỗi
FAILED = "FAILED"
NEEDS_CHECK = "NEEDS_CHECK"        # không chắc Reel đã lên hay chưa -> kiểm tra tay, không đăng lại
HELD = "HELD"                      # clip/link không còn hợp lệ lúc đăng
SKIPPED = "SKIPPED"                # clip đã đăng trước đó (SKIP_ALREADY_POSTED)
SIMULATED = "SIMULATED"            # DRY_RUN: "Đã mô phỏng"
CANCELLED = "CANCELLED"

STATUS_LABEL = {
    QUEUED: "Sẵn sàng", POSTING: "Đang đăng", RETRY_WAIT: "Chờ thử lại", PIN_PENDING: "Đã đăng",
    PIN_AUTO_DONE: "Đã đăng", POSTED: "Đã đăng", COMMENT_FAILED: "Đã đăng", FAILED: "Lỗi", NEEDS_CHECK: "Cần kiểm tra tay",
    HELD: "Bị giữ", SKIPPED: "Bỏ qua - đã đăng trước đó", SIMULATED: "Đã mô phỏng (DRY_RUN)", CANCELLED: "Đã hủy",
}
DUE_STATES = (QUEUED, RETRY_WAIT)
# Clip đang có bài ở các trạng thái này thì không tạo bài mới cho clip đó.
ACTIVE_STATES = (QUEUED, POSTING, RETRY_WAIT, PIN_AUTO_DONE, PIN_PENDING, POSTED, COMMENT_FAILED, NEEDS_CHECK)
POSTED_STATES = (PIN_AUTO_DONE, PIN_PENDING, POSTED, COMMENT_FAILED)

AFTER_FINISH = ("FINISH_SENT", "FINISHED")
AI_NEEDS_MANUAL = "NEEDS_MANUAL_AI_LABEL"
AI_CONFIRMED = "CONFIRMED"

TMP_DIR = cfg.ROOT / "tmp"

# Điểm thay thế được trong test (không gọi mạng thật).
_sleep: Callable[[float], None] = time.sleep
_now: Callable[[], datetime] = lambda: datetime.now(db.VN_TZ)


def _fmt(t: datetime) -> str:
    return t.strftime("%Y-%m-%d %H:%M:%S")


def _parse(s: str) -> datetime:
    return datetime.strptime(s, "%Y-%m-%d %H:%M:%S").replace(tzinfo=db.VN_TZ)


class Stopped(Exception):
    pass


# ---------------- RetryPolicy (FR-23) ----------------
def retry_delay_sec(attempt: int, s: dict[str, Any]) -> int:
    """attempt = lần thử lại thứ mấy (1..3) -> 1 / 5 / 15 phút + jitter 0-60 giây."""
    delays = list(s.get("retry_delays_min") or [1, 5, 15])
    base = delays[min(attempt, len(delays)) - 1] * 60
    return base + random.randint(0, int(s.get("retry_jitter_sec", 60)))


# ---------------- trạng thái từng Page (FR-25, FR-26) ----------------
def page_paused_until(folder: str) -> str | None:
    until = db.get_state(f"page_pause:{folder}")
    return until if until and until > _fmt(_now()) else None


def pause_page(folder: str, minutes: int, reason: str) -> str:
    until = _fmt(_now() + timedelta(minutes=minutes))
    db.set_state(f"page_pause:{folder}", until)
    log.warning("PAGE_PAUSED page=%s until=%s reason=%s", folder, until, reason)
    return until


def page_token_problem(folder: str) -> str | None:
    return db.get_state(f"page_token_bad:{folder}") or None


def set_page_token_problem(folder: str, message: str | None) -> None:
    db.set_state(f"page_token_bad:{folder}", message or "")
    if message:
        log.warning("PAGE_TOKEN_STOPPED page=%s", folder)


def is_stopped() -> bool:
    return db.get_state("publisher_stopped", "false") == "true"


def set_stopped(stopped: bool) -> None:
    db.set_state("publisher_stopped", "true" if stopped else "false")
    log.warning("EMERGENCY_STOP %s", "ON" if stopped else "OFF")
    publisher.wake()


# ---------------- tạo bài (enqueue) ----------------
def enqueue(page: dict[str, Any], row: dict[str, Any], *, run_at: datetime | None = None) -> dict[str, Any]:
    """Tạo PostJob QUEUED từ 1 dòng READY của hàng chờ (Luồng 2 bước 4). Kiểm tra trùng lần 1 (FR-14)."""
    s = cfg.load_settings()
    clip = row.get("clip") or {}
    clip_id = clip.get("id") or ""
    folder = page["drive_folder"]
    if row.get("status") != "READY" or not clip_id or not row.get("caption", {}).get("ok"):
        return {"ok": False, "code": "NOT_READY", "message": "Bài chưa sẵn sàng (thiếu clip, link hoặc caption)."}
    if db.history_exists(clip_id):
        log.info("SKIP_ALREADY_POSTED page=%s clip=%s (khi tạo bài)", folder, clip.get("name"))
        return {"ok": False, "code": "SKIP_ALREADY_POSTED", "message": "Clip này đã đăng (theo Lịch sử) - không tạo bài."}
    active = [j for j in db.jobs_for_clip(clip_id) if j["status"] in ACTIVE_STATES]
    if active:
        return {"ok": False, "code": "JOB_EXISTS",
                "message": f"Clip này đã có bài ({STATUS_LABEL.get(active[0]['status'])}) - không tạo trùng."}
    dry = bool(s["dry_run"])
    if not dry and not db.first_run_completed():
        return {"ok": False, "code": "FIRST_RUN_LOCK",
                "message": "Chưa Hoàn tất đánh dấu lần đầu - chưa được đăng thật (tránh đăng lại bài cũ)."}
    if not dry and not page.get("page_id"):
        return {"ok": False, "code": "PAGE_NO_ID", "message": "Page chưa có page_id - dán ID và token trước khi đăng thật."}
    # NFR-02: không đăng cùng 1 video lên nhiều Page trong 1 ngày (cùng tên + dung lượng).
    today = _fmt(_now())[:10]
    for j in db.list_jobs(ACTIVE_STATES):
        if (j["page_folder"] != folder and j["clip_name"] == clip.get("name")
                and int(j["clip_size"] or 0) == int(clip.get("size") or 0) and j["created_at"][:10] == today):
            return {"ok": False, "code": "SAME_VIDEO_OTHER_PAGE",
                    "message": f"Video giống hệt đã có bài trên Page '{j['page_name']}' hôm nay - không đăng 2 Page cùng ngày."}
    now = _now()
    job = {
        "id": uuid.uuid4().hex[:12], "page_folder": folder, "page_name": page.get("page_name", folder),
        "page_id": str(page.get("page_id") or ""), "code": row["code"], "session": row.get("session"),
        "clip_id": clip_id, "clip_name": clip.get("name", ""), "clip_path": clip.get("path", ""),
        "clip_size": int(clip.get("size") or 0), "txt_hash": (row.get("doc") or {}).get("link_hash"),
        "caption": row["caption"]["text"], "comment": row.get("comment") or "",
        "status": QUEUED, "step": "NEW", "run_at": _fmt(run_at or now), "attempts": 0, "dry_run": int(dry),
        "created_at": _fmt(now), "updated_at": _fmt(now),
    }
    db.insert_job(job)
    db.add_event(job["id"], QUEUED, "NEW", "Tạo bài" + (" (DRY_RUN)" if dry else ""))
    log.info("JOB_QUEUED job=%s page=%s code=%s dry_run=%s", job["id"], folder, job["code"], dry)
    publisher.wake()
    return {"ok": True, "job": job, "message": "Đã tạo bài - app sẽ xử lý ngay." if not dry
            else "Đã tạo bài ở DRY_RUN - app chỉ mô phỏng, không đăng."}


# ---------------- kiểm tra lại clip/link ngay trước khi đăng ----------------
def revalidate(job: dict[str, Any]) -> dict[str, Any]:
    """Ghép lại Page đó (lsjson Drive + link trong tool) để chắc clip còn, còn link và clip chưa đăng."""
    from . import match_service
    day, month, _ = (int(x) for x in job["code"].split("."))
    res = match_service.match_one_page(job["page_folder"], day, month)
    if res.get("error"):
        return {"ok": False, "transient": True, "code": res["error"], "message": res.get("message", "")}
    row = next((r for r in res.get("rows", []) if r["code"] == job["code"]), None)
    if not row:
        return {"ok": False, "code": "NO_CLIP", "message": "Không còn thấy clip của mã này trong .done."}
    if row["status"] != "READY":
        return {"ok": False, "code": row["status"], "message": row.get("message", "")}
    if (row.get("clip") or {}).get("id") != job["clip_id"]:
        return {"ok": False, "code": "CLIP_CHANGED", "message": "Clip của mã này đã đổi trên Drive - tạo lại bài."}
    return {"ok": True, "caption": row["caption"]["text"], "comment": row.get("comment") or "",
            "txt_hash": (row.get("doc") or {}).get("link_hash")}


# ---------------- Publisher ----------------
class Publisher:
    def __init__(self) -> None:
        self._wake = threading.Event()
        self._thread: threading.Thread | None = None
        self.current: str | None = None

    def wake(self) -> None:
        self._wake.set()

    def start_background(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        # Khôi phục job dở dang do recovery.startup() làm trước khi gọi hàm này (Luồng 7).
        self._thread = threading.Thread(target=self._loop, name="publisher", daemon=True)
        self._thread.start()

    def _loop(self) -> None:
        while True:
            try:
                self.run_due_once()
            except Exception:  # không để luồng nền chết
                log.exception("PUBLISHER_LOOP_ERROR")
            self._wake.wait(5)
            self._wake.clear()

    def run_due_once(self) -> str | None:
        """Lấy đúng 1 bài đến giờ sớm nhất và xử lý. Trả về id bài đã xử lý."""
        if is_stopped() or db.get_state("recovery_in_progress") == "true":
            return None
        watchdog_stuck_jobs()
        now = _fmt(_now())
        due = [j for j in db.list_jobs(DUE_STATES) if j["run_at"] <= now]
        if not due:
            return None
        job = due[0]
        self.current = job["id"]
        try:
            publish(job)
        except Exception as e:
            log.exception("JOB_INTERNAL_ERROR job=%s", job["id"])
            _set(job, FAILED, error_code="INTERNAL_ERROR",
                 error_message=f"Lỗi trong app: {type(e).__name__}. Bấm Gửi Log để báo Antigravity.")
        finally:
            self.current = None
            _cleanup(job["id"])
        return job["id"]


publisher = Publisher()


def _set(job: dict[str, Any], status: str, step: str | None = None, msg: str = "", **fields: Any) -> dict[str, Any]:
    if step:
        fields["step"] = step
    new = db.update_job_with_event(job["id"], status, msg or fields.get("error_message") or "", **fields)
    job.update(new)
    if status in (FAILED, NEEDS_CHECK):  # lỗi đăng nghiêm trọng: chỉ tự gửi log khi chủ shop bật (mặc định TẮT)
        from . import logsend
        logsend.maybe_auto_send(f"bài {job.get('page_name')} {job.get('code')}: {status} {fields.get('error_code') or ''}")
    return job


def _cleanup(job_id: str) -> None:
    d = TMP_DIR / f"job_{job_id}"
    if d.exists():
        shutil.rmtree(d, ignore_errors=True)


def _snapshot(reason: str) -> None:
    try:
        from . import backup
        backup.snapshot(reason)
    except Exception:
        log.exception("SNAPSHOT_ERROR")


def _check_stop(job: dict[str, Any]) -> None:
    if is_stopped():
        raise Stopped()


def _token_for(page_id: str) -> str:
    return cfg.load_tokens().get(str(page_id), "")


def _fail(job: dict[str, Any], kind: str, code: str, message: str, s: dict[str, Any]) -> None:
    """Áp chính sách lỗi: tạm thời -> thử lại có giới hạn; 190 -> dừng Page; 429 -> tạm dừng Page."""
    folder = job["page_folder"]
    if job["step"] == "FINISH_SENT" and kind in (meta.TOKEN, meta.PERMANENT):
        # Meta đã trả lời TỪ CHỐI bước finish (có phản hồi lỗi rõ ràng) -> Reel chắc chắn chưa lên.
        db.update_job(job["id"], step="FINISH_REJECTED")
        job["step"] = "FINISH_REJECTED"
        if "is_ai_generated" in message:
            message += " Nếu Meta không nhận tham số nhãn AI: tắt 'Gửi nhãn AI' trong Cài đặt rồi Thử lại."
    uncertain = job["step"] in AFTER_FINISH
    if kind == meta.TOKEN:
        set_page_token_problem(folder, f"Page {job['page_name']}: {message}")
        _set(job, FAILED, error_code=code, error_message=message)
        log.warning("JOB_FAILED job=%s code=%s (không thử lại)", job["id"], code)
        return
    if kind == meta.RATE_LIMIT:
        until = pause_page(folder, int(s.get("rate_limit_pause_min", 60)), code)
        _set(job, RETRY_WAIT, run_at=until, error_code=code,
             error_message=f"{message} Xét đăng lại lúc {until[11:16]}.")
        return
    if kind == meta.TRANSIENT:
        attempts = int(job["attempts"]) + 1
        if attempts <= int(s.get("retry_max_attempts", 3)):
            delay = retry_delay_sec(attempts, s)
            run_at = _fmt(_now() + timedelta(seconds=delay))
            _set(job, RETRY_WAIT, attempts=attempts, run_at=run_at, error_code=code,
                 error_message=f"{message} Thử lại lần {attempts} lúc {run_at[11:19]}.")
            log.warning("JOB_RETRY job=%s attempt=%s in=%ss code=%s", job["id"], attempts, delay, code)
            return
        final = NEEDS_CHECK if uncertain else FAILED
        _set(job, final, attempts=attempts, error_code=code,
             error_message=f"{message} Đã thử lại {attempts - 1} lần không được."
             + (" Không chắc Reel đã lên Page hay chưa - mở Page kiểm tra rồi bấm nút tương ứng." if uncertain
                else " Kiểm tra mạng / Drive rồi bấm Thử lại."))
        log.warning("JOB_%s job=%s code=%s", final, job["id"], code)
        return
    _set(job, NEEDS_CHECK if uncertain else FAILED, error_code=code, error_message=message)
    log.warning("JOB_FAILED job=%s code=%s", job["id"], code)


def publish(job: dict[str, Any]) -> dict[str, Any]:
    """Luồng 3 - đăng 1 Reel. Luôn kết thúc ở 1 trạng thái rõ ràng, không có vòng lặp nóng."""
    s = cfg.load_settings()
    folder = job["page_folder"]
    page = next((p for p in cfg.load_pages() if p["drive_folder"] == folder), None)
    log.info("JOB_START job=%s page=%s code=%s step=%s attempt=%s", job["id"], folder, job["code"],
             job["step"], job["attempts"])

    # Bài đã qua bước finish: chỉ đối chiếu / đăng comment, tuyệt đối không đăng lại (FR-24).
    if job["step"] in AFTER_FINISH:
        return _reconcile_and_continue(job, s)
    if job["step"] == "BROWSER_SUBMITTED":   # đã bấm Đăng trên trình duyệt nhưng chưa xác nhận: KHÔNG đăng lại
        return _set(job, NEEDS_CHECK, error_code=browser_post.UNCONFIRMED,
                    error_message="Đã bấm Đăng qua trình duyệt nhưng tool chưa xác nhận được Reel. Mở Page kiểm tra rồi "
                                  "bấm 'Đã có trên Page' hoặc 'Chưa có - đăng lại' (tool không tự đăng lại để tránh 2 Reel).")
    if job["step"] == "HISTORY_SAVED":
        job = _finalize_posted(job)  # bài cũ dừng ở bước comment: chốt Đã đăng
        tok = _token_for(job.get("page_id") or "")
        if tok and not (bool(s["dry_run"]) or bool(job["dry_run"])):
            cart_comment.post_after_reel(job, tok, s, sleep=_sleep)   # chỉ 1 lần / Reel (khóa theo post_id)
        botcake_push.auto_after_post(job, s)
        return job

    # ---- 1. kiểm tra trước đăng ----
    if page is None or not page.get("enabled", True):
        return _set(job, HELD, error_code="PAGE_DISABLED", error_message="Page đã tắt hoặc đã xóa khỏi bảng.")
    if db.history_exists(job["clip_id"]):  # kiểm tra trùng lần 2 (FR-14)
        log.info("SKIP_ALREADY_POSTED job=%s clip=%s", job["id"], job["clip_name"])
        return _set(job, SKIPPED, error_code="SKIP_ALREADY_POSTED",
                    error_message="Clip đã đăng trước đó (theo Lịch sử) - không đăng lại.")
    v = revalidate(job)
    if not v["ok"]:
        if v.get("transient"):
            _fail(job, meta.TRANSIENT, v["code"], f"Không đọc được Drive: {v['message']}", s)
            return job
        return _set(job, HELD, error_code=v["code"],
                    error_message=f"Lúc đăng, bài không còn hợp lệ: {v['message']}")
    if v["txt_hash"] != job["txt_hash"] or v["caption"] != job["caption"]:
        db.update_job(job["id"], caption=v["caption"], comment=v["comment"], txt_hash=v["txt_hash"])
        db.add_event(job["id"], job["status"], job["step"],
                     "Link đã đổi - cập nhật caption/comment theo link mới" if v["txt_hash"] != job["txt_hash"]
                     else "Cập nhật caption theo mẫu mới (dòng cuối: Link mua giảm 20%)")
        job.update(caption=v["caption"], comment=v["comment"], txt_hash=v["txt_hash"])

    page_id = str(page.get("page_id") or "")
    dry = bool(s["dry_run"]) or bool(job["dry_run"])
    if dry:
        note = "" if page_id and _token_for(page_id) else " Lưu ý: Page chưa có ID/token - đăng thật sẽ bị giữ."
        log.info("DRY_RUN_SIMULATED job=%s page=%s code=%s caption_len=%s", job["id"], folder, job["code"],
                 len(job["caption"]))
        return _set(job, SIMULATED, step="DONE",
                    msg=f"Đã mô phỏng: đủ điều kiện đăng, không gọi Meta, không tải clip.{note}")

    # ---- chỉ đăng thật từ đây ----
    if not db.first_run_completed():
        return _set(job, HELD, error_code="FIRST_RUN_LOCK",
                    error_message="Chưa Hoàn tất đánh dấu lần đầu - lịch đăng đang khóa.")
    if not page_id or page_id != job["page_id"] and job["page_id"]:
        return _set(job, HELD, error_code="PAGE_NO_ID", error_message="Page chưa có page_id hoặc page_id đã đổi.")
    token = _token_for(page_id)
    if not token:
        return _set(job, HELD, error_code="TOKEN_MISSING", error_message="Page chưa có token - dán token trong Cài đặt Page.")
    if page_token_problem(folder):
        return _set(job, FAILED, error_code="TOKEN_INVALID_190", error_message=page_token_problem(folder) or "")
    until = page_paused_until(folder)
    if until:
        return _set(job, RETRY_WAIT, run_at=until, msg=f"Page đang tạm dừng vì Meta giới hạn tốc độ tới {until[11:16]}.")
    gap = db.get_state("next_real_post_at")
    if gap and gap > _fmt(_now()):  # NFR-02: giãn cách 10-25 phút giữa 2 Reel thật
        return _set(job, RETRY_WAIT, run_at=gap, msg=f"Giãn cách giữa 2 Reel - đăng lúc {gap[11:16]}.")
    from . import health
    block = health.posting_block_reason()
    if block:  # Drive / ổ đĩa < 2 GB / SQLite lỗi: dừng đăng thật, không tính là 1 lần thử
        return _set(job, QUEUED, run_at=_fmt(_now() + timedelta(minutes=5)),
                    msg=f"Tạm chưa đăng - đèn sức khỏe đỏ: {block}")
    timeout = int(s.get("command_timeout_sec", 120))
    version = s.get("graph_version", "v27.0")

    # TokenGuard (FR-25): đọc thử thông tin Page trước khi đăng.
    tk = meta.check_page_token(page_id, token, version, timeout)
    if not tk["ok"]:
        from . import auth
        vname = auth.mark_via_problem(page_id, tk.get("reason", ""), tk["message"])
        if vname:  # lỗi của cả via -> mọi Page của via này dừng, via khác vẫn đăng
            tk = {**tk, "message": f"Via {vname}: {tk['message']}"}
        kind = {"TOKEN_INVALID_190": meta.TOKEN, "TOKEN_WRONG_PAGE": meta.TOKEN, "META_RATE_LIMIT": meta.RATE_LIMIT,
                "META_NETWORK_ERROR": meta.TRANSIENT}.get(tk["code"], meta.PERMANENT)
        _fail(job, kind, tk["code"], tk["message"], s)
        return job
    set_page_token_problem(folder, None)

    work = TMP_DIR / f"job_{job['id']}"
    _snapshot("before_job")
    try:
        _check_stop(job)
        _set(job, POSTING, step="NEW", msg="Bắt đầu đăng", error_code=None, error_message=None)
        # ---- 2. tải tạm đúng 1 clip ----
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir(parents=True)
        src = f"{s['drive_remote']}:{s['drive_path']}/{folder}/{job['clip_path']}"
        dl_timeout = timeout + int(job["clip_size"] or 0) // (256 * 1024)
        rclone_client.copy_file(src, str(work), dl_timeout)
        files = [f for f in work.iterdir() if f.is_file()]
        if len(files) != 1 or (job["clip_size"] and files[0].stat().st_size != int(job["clip_size"])):
            raise rclone_client.RcloneError("CLIP_DOWNLOAD_BAD", "Tải clip không đủ dung lượng.")
        clip_file = str(files[0])
        # File hỏng / không có hình -> báo lỗi ngay, KHÔNG gửi lên Meta (tránh Reel / Tin đen trên Page)
        try:
            vinfo = video_check.inspect(clip_file)
        except video_check.VideoInvalid as e:
            log.warning("VIDEO_INVALID job=%s page=%s code=%s %s", job["id"], job["page_folder"], job["code"], e.code)
            _fail(job, meta.PERMANENT, e.code, f"Không đăng: {e.message} Kiểm tra / thay clip trên Drive rồi bấm Đăng lại.", s)
            return job
        _set(job, POSTING, step="DOWNLOADED", msg=f"Đã tải tạm clip ({files[0].stat().st_size // 1024} KB, "
                                                   f"{vinfo['width']}x{vinfo['height']}, {vinfo['duration']} giây)")

        # ---- 2b. Page bật "đăng qua trình duyệt để có giỏ hàng" ----
        if browser_post.enabled(page):
            _check_stop(job)
            done = _browser_try(job, page, clip_file, job["caption"], s, token, version, timeout)
            if done is not None:
                return done
        # ---- 3. start - upload - finish ----
        _check_stop(job)
        st = meta.reels_start(page_id, token, version, timeout)
        _set(job, POSTING, step="STARTED", video_id=st["video_id"], msg=f"start xong - video_id {st['video_id']}")
        _check_stop(job)
        up_timeout = timeout + int(job["clip_size"] or 0) // (128 * 1024)
        meta.reels_upload(st["video_id"], token, version, clip_file, up_timeout, st.get("upload_url", ""))
        _set(job, POSTING, step="UPLOADED", msg="upload xong")
        _check_stop(job)
        # Checkpoint TRƯỚC khi gọi finish: từ đây Reel có thể đã lên Page.
        _set(job, POSTING, step="FINISH_SENT", msg="Gửi finish (đăng Reel)")
        # 16/12/2026 (chủ shop chốt): caption CÓ link Shopee chính - dòng "Link mua giảm 20%: <link chính>" ngay sau
        # caption chính, trước hashtag. Comment đầu tiên vẫn đủ Set link như cũ.
        cap = caption_mod.post_caption(job["caption"], _main_link(job))
        meta.reels_finish(page_id, st["video_id"], token, version, cap, timeout,
                          ai_label=bool(s.get("ai_label_param", True)))
        _set(job, POSTING, step="FINISHED", msg="finish xong - Meta nhận đăng")
    except Stopped:
        _set(job, QUEUED, step="NEW", video_id=None, run_at=_fmt(_now()), msg="Dừng khẩn cấp - bài trả về hàng chờ")
        return job
    except rclone_client.RcloneError as e:
        kind = meta.PERMANENT if e.code in ("RCLONE_NOT_INSTALLED", "RCLONE_CMD_BLOCKED") else meta.TRANSIENT
        _fail(job, kind, e.code, e.message, s)
        return job
    except meta.GraphError as e:
        _fail(job, e.kind, e.code, e.message, s)
        return job
    finally:
        shutil.rmtree(work, ignore_errors=True)  # không giữ clip trên máy (NFR-04)

    return _after_finish(job, s, token)


def _find_new_reel(page_id: str, token: str, version: str, timeout: int, before: set[str] | None,
                   s: dict[str, Any]) -> str | None:
    """Reel vừa đăng qua trình duyệt = id mới xuất hiện trong GET /{page-id}/video_reels (chỉ đọc)."""
    if before is None:
        return None
    for _ in range(int(s.get("browser_find_reel_times", 20))):
        try:
            new = [x for x in meta.page_reel_ids(page_id, token, version, timeout, limit=25) if x not in before]
            if new:
                return new[0]
        except meta.GraphError:
            pass
        _sleep(int(s.get("browser_find_reel_sec", 15)))
    return None


def _main_link(job: dict[str, Any], lk: dict[str, Any] | None = None) -> str:
    """Link chính trên caption (16/12/2026, chủ shop chốt lần 2): link ĐẦY ĐỦ shopee.vn/product/...?<tham số tiếp thị>
    của link đầu tiên Set 1 - KHÔNG dùng link rút gọn s.shopee.vn.
    - Link đầu Set 1 đã là link dài: giữ nguyên đúng như lúc nhập.
    - Link đầu Set 1 là s.shopee.vn: dùng link dài tool đã đổi lúc nhập (caption_url), chưa có thì đổi bằng cách đi theo
      chuyển hướng của chính link đó (shopee.long_link). Không đổi được thì dùng link đã dán + ghi Lịch sử."""
    from . import linkdoc, shopee
    lk = lk if lk is not None else (db.get_link(job["page_folder"], job["code"]) or {})
    link = ""
    try:
        sets = sorted(linkdoc.stored_sets(lk), key=lambda x: int(x.get("set_no") or 0)) if lk.get("url") else []
        first = next((x for x in sets if x.get("links")), None)
        link = str(first["links"][0]["url"]).strip() if first else ""
    except Exception:
        link = ""
    link = link or str(lk.get("url") or "").strip()
    if not link or not shopee.is_short(link):
        return link
    if lk.get("caption_url") and shopee.is_short(str(lk.get("url") or "")) and \
            str(lk.get("url") or "").strip().rstrip("/") == link.rstrip("/"):
        return str(lk["caption_url"])                # link dài đã đổi lúc nhập link (cùng link đầu Set 1)
    long_url, note = shopee.long_link(link)
    if long_url:
        return long_url
    if job.get("id"):
        db.add_event(job["id"], job.get("status") or POSTING, job.get("step") or "",
                     f"Link đầu tiên của Set 1 là link rút gọn và tool chưa đổi được sang link đầy đủ shopee.vn/product/... "
                     f"({note}) - caption tạm dùng link đã dán.")
    return link


def _browser_try(job: dict[str, Any], page: dict[str, Any], clip_file: str, cap: str, s: dict[str, Any],
                 token: str, version: str, timeout: int) -> dict[str, Any] | None:
    """None = chưa bấm Đăng trên trình duyệt -> đăng tiếp qua API (Lịch sử ghi rõ không có giỏ + lý do).
    Đã bấm Đăng -> không bao giờ đăng lại qua API."""
    page_id = str(page.get("page_id") or "")
    # Đăng qua trình duyệt (13/12/2026): caption CÓ link Shopee chính (link dài) ở dòng 2 để Facebook hiện dòng
    # "liên kết tiếp thị -> Tùy chỉnh"; đăng qua API thì caption không có link.
    # 16/12/2026 (chủ shop chốt): caption chỉ 1 link Shopee duy nhất = link chính ("Link mua giảm 20%: <link chính>"
    # ngay sau caption chính). Đủ Set link chỉ ở comment đầu tiên + Botcake, KHÔNG ở caption. Facebook nhận diện
    # đúng link chính này -> dòng tùy chỉnh -> Tùy chỉnh -> URL = link chính -> "Link giảm 20%" -> Lưu -> Đăng.
    main_link = _main_link(job)
    cap = caption_mod.post_caption(cap, main_link)
    on_fail = "stop" if page.get("browser_banner_fail") == "stop" else "post"
    mode = "template" if page.get("browser_mode") == "template" else "auto"
    tpl = browser_tpl.get(job["page_folder"]) if mode == "template" else None
    stop_cap = bool(page.get("browser_stop_caption", mode == "template"))
    # 16/12/2026: chưa có mẫu riêng -> dùng MẪU CHUNG tự lưu từ lần chạy thành công đầu tiên (dùng cho mọi Page:
    # chỉ chung thứ tự bước; video / caption / link / via / hồ sơ trình duyệt / token vẫn của đúng Page này)
    shared = None if tpl else browser_tpl.shared_usable()
    # Lần chạy đầu tiên (chưa có mẫu dùng được): dừng ở bước caption cho chủ shop tự gắn biểu ngữ, tool ghi lại các
    # bước đó; thành công -> thành mẫu chung. Từ lần sau: làm theo mẫu, KHÔNG dừng (trừ khi Page bật "dừng").
    first = not tpl and not shared
    if mode != "template":
        stop_cap = True if first else bool(page.get("browser_stop_caption", False))
    if shared:
        tpl = shared
        how = (f"theo mẫu chung ({len(tpl['steps'])} bước, tự lưu từ lần chạy thành công đầu tiên trên Page "
               f"{tpl.get('page', '')} lúc {tpl.get('saved_at', '')[:16]})"
               + (" - dừng ở bước caption chờ bạn thao tác tiếp" if stop_cap else ""))
    elif tpl:
        how = (f"theo mẫu thao tác của Page ({len(tpl['steps'])} bước, lưu lúc {tpl.get('saved_at', '')[:16]})"
               + (" - dừng ở bước caption chờ bạn thao tác tiếp" if stop_cap else ""))
    else:
        old = browser_tpl.shared()
        how = ("lần chạy đầu tiên" + (" (Page chọn đăng theo mẫu nhưng chưa có mẫu thao tác)" if mode == "template" else "")
               + (f" (mẫu chung cũ hỏng ở {old['broken'].get('at', '')[:120]})" if old and old.get("broken")
                  else " (chưa có mẫu chung)")
               + " - lần chạy thành công này sẽ thành mẫu chung cho mọi Page"
               + (" - dừng ở bước caption chờ bạn thao tác tiếp" if stop_cap else ""))
    _set(job, POSTING, step="BROWSER", msg=f"Đăng qua trình duyệt {how}")
    try:
        before: set[str] | None = set(meta.page_reel_ids(page_id, token, version, timeout, limit=25))
    except meta.GraphError:
        before = None

    def submitted() -> None:
        _set(job, POSTING, step="BROWSER_SUBMITTED", msg="Đã bấm Đăng trên Facebook (trình duyệt) - chờ xác nhận")

    def waiting() -> None:
        _set(job, POSTING, step="BROWSER_WAIT_USER",
             msg=f"{browser_post.WAIT_MSG}: tool đã tải clip và dán caption có link Shopee chính, đưa cửa sổ Facebook ra "
                 "trước. Tự bấm Tùy chỉnh, nhập link chính, đổi tên, Lưu rồi bấm Tiếp trong tool (hoặc Hủy).")

    r = browser_post.post_reel(job, page, clip_file, cap, s, on_submit=submitted, main_link=main_link,
                               link_name=str(s.get("browser_link_name") or browser_post.LINK_NAME), on_banner_fail=on_fail,
                               tpl=tpl, stop_caption=stop_cap, on_wait=waiting, record_first=first)
    broke = ""
    if shared and not r["submitted"] and r["code"] == browser_post.TPL_STEP:
        # mẫu chung không chạy được (Facebook đổi giao diện): ghi bước hỏng, chỉ dừng bài của Page này;
        # lần chạy thành công tiếp theo (tool tự tìm nút) thay mẫu cũ
        browser_tpl.mark_broken(r["message"], str(page.get("page_name") or job["page_folder"]))
        broke = (f"Mẫu chung (từ Page {shared.get('page', '')}) hỏng: {r['message']}. Đã đánh dấu mẫu hỏng - lần chạy "
                 "thành công tiếp theo sẽ thành mẫu mới")
        db.add_event(job["id"], POSTING, "BROWSER", broke)
        log.warning("BROWSER_SHARED_TPL_BROKEN job=%s page=%s %s", job["id"], job["page_folder"], r["message"][:120])
    # Lần chạy đầu (chưa có mẫu): mẫu chỉ lưu SAU KHI bài đăng thành công và có post_id (xem cuối hàm)
    learned = r.get("learned") if (r["ok"] and r.get("learned") and browser_tpl.learned_ok(r["learned"])) else None

    def no_template(why: str) -> None:
        if first:
            db.add_event(job["id"], POSTING, "BROWSER", f"Chưa lưu mẫu chung: {why}")
            log.info("BROWSER_SHARED_TPL_NOT_SAVED job=%s page=%s %s", job["id"], job["page_folder"], why[:100])
    if not r["submitted"]:
        no_template("bài chưa đăng thành công qua trình duyệt")
    if not r["submitted"] and r["code"] == browser_post.AI_MISSING:
        # không thấy / không bật được công tắc "Thêm nhãn AI": KHÔNG đăng bài này (cả qua API), không báo đã bật
        log.warning("BROWSER_AI_LABEL_MISSING job=%s page=%s", job["id"], job["page_folder"])
        why = r["message"] + (f". Ảnh chụp lúc dừng: {r['shot']}" if r.get("shot") else "")
        return _set(job, HELD, error_code=r["code"],
                    error_message=f"Không thấy công tắc nhãn AI: {why}. Tool KHÔNG đăng bài này (cả qua API) và chưa "
                                  "bật nhãn AI. Kiểm tra màn hình Chia sẻ trên Facebook rồi bấm Đăng lại.")
    if not r["submitted"] and r["code"] in (browser_post.USER_CANCEL, browser_post.WAIT_TIMEOUT):
        log.warning("BROWSER_WAIT_USER_STOP job=%s page=%s code=%s", job["id"], job["page_folder"], r["code"])
        return _set(job, HELD, error_code=r["code"],
                    error_message=f"Dừng ở bước caption chờ bạn thao tác tiếp: {r['message']}. Bài này KHÔNG đăng "
                                  "(cả qua API). Bấm Đăng lại để làm lại.")
    if not r["submitted"]:
        # Dừng phần trình duyệt TRƯỚC khi bấm Đăng (không thấy Tùy chỉnh / link không tích xanh / chưa đăng nhập /
        # Facebook bắt kiểm tra tài khoản ...): theo cài đặt Page -> đăng qua API thay thế (mặc định) hoặc dừng hẳn.
        code = r.get("banner_code") or r["code"]
        if code == browser_post.BANNER_STOP:
            code = r["code"]
        cs = f"{CART_FALLBACK}:{code}"
        db.update_job(job["id"], cart_status=cs)
        job["cart_status"] = cs
        why = r.get("banner_message") or r["message"]
        if r.get("shot"):
            why += f". Ảnh chụp khung đăng lúc dừng: {r['shot']}"
        head = ("Không đăng qua trình duyệt vì via chưa đăng nhập / đã đăng xuất Facebook"
                if r["code"] in (browser_post.NOT_LOGGED_IN, browser_post.CHECKPOINT) else
                ("Mẫu chung hỏng - chưa gắn được biểu ngữ sản phẩm" if broke else "Chưa gắn được biểu ngữ sản phẩm"))
        if on_fail == "stop":
            log.warning("BROWSER_STOP_PAGE job=%s page=%s code=%s", job["id"], job["page_folder"], r["code"])
            return _set(job, HELD, error_code=browser_post.BANNER_STOP if r.get("banner_code") else r["code"],
                        error_message=f"{head}: {why}. Page đặt \"dừng hẳn\" khi lỗi đăng qua "
                                      "trình duyệt nên tool KHÔNG đăng bài này (cả qua API). Xử lý xong rồi bấm Đăng lại, "
                                      "hoặc đổi cài đặt Page.")
        db.add_event(job["id"], POSTING, "BROWSER", f"{head}: {why} - dừng phần trình duyệt, "
                                                    "đăng qua API thay thế (không có biểu ngữ sản phẩm)")
        log.warning("BROWSER_FALLBACK_API job=%s page=%s code=%s", job["id"], job["page_folder"], r["code"])
        return None
    if r.get("manual"):
        cs = f"{CART_MANUAL}:{'seen' if r.get('manual_seen') else 'unseen'}"
        db.add_event(job["id"], POSTING, "BROWSER", r["message"] if r.get("user_posted") else
                     "Bạn bấm Tiếp trong tool - tool bấm Tiếp và Đăng (biểu ngữ do bạn tự gắn)"
                     + (", đã bật nhãn AI" if r.get("ai_label") else ""))
    elif r["banner"]:
        cs = CART_TPL if r.get("mode") == "template" else CART_BROWSER
        if shared:
            db.add_event(job["id"], POSTING, "BROWSER", "Đăng theo mẫu chung xong, đã gắn biểu ngữ sản phẩm")
    else:
        cs = f"{BANNER_FAIL}:{r.get('banner_code') or 'UNKNOWN'}"
    vid = _find_new_reel(page_id, token, version, timeout, before, s)
    db.update_job(job["id"], cart_status=cs)
    job["cart_status"] = cs
    if not vid:
        no_template("bài chưa đăng thành công (chưa thấy Reel mới / chưa có post_id)")
        return _set(job, NEEDS_CHECK, error_code=r["code"] if not r["ok"] else "BROWSER_REEL_NOT_FOUND",
                    error_message="Đã bấm Đăng qua trình duyệt nhưng chưa thấy Reel mới của Page qua API"
                                  + (f" ({r['message']})" if not r["ok"] else "")
                                  + ". Mở Page kiểm tra rồi bấm 'Đã có trên Page' hoặc 'Chưa có - đăng lại' "
                                    "(tool không tự đăng lại để tránh 2 Reel).")
    _set(job, POSTING, step="FINISHED", video_id=vid, msg=f"Đăng qua trình duyệt xong - Reel {vid}")
    job["video_id"] = vid
    res = _after_finish(job, s, token)
    if first:
        post_id = (db.get_job(job["id"]) or {}).get("post_id") or (res or {}).get("post_id")
        if not post_id:
            no_template("bài chưa đăng thành công (tool chưa nhận được post_id)")
        elif not learned:
            no_template("không ghi được đủ các bước Tùy chỉnh / URL / Tên liên kết / Lưu bạn đã làm trên cửa sổ Facebook"
                        if r.get("manual") else "lần chạy này không đủ các bước để làm mẫu")
        elif browser_tpl.shared_usable():
            pass
        else:
            t = browser_tpl.save_shared(learned, str(page.get("page_name") or job["page_folder"]),
                                        str((browser_post.via_for_page(page) or {}).get("id") or ""))
            db.add_event(job["id"], POSTING, "BROWSER",
                         f"Đã lưu lần chạy thành công này làm mẫu chung ({len(learned)} bước, Page "
                         f"{t['page']}, lúc {t['saved_at'][:16]}) - các lần đăng sau của mọi Page làm theo đúng thứ tự này")
            log.info("BROWSER_SHARED_TPL_SAVED job=%s page=%s steps=%d post=%s", job["id"], job["page_folder"],
                     len(learned), post_id)
    return res


def _long_link_caption(job: dict[str, Any], cap: str) -> str:
    """Bài lưu link trước 11/12/2026 (hoặc lúc lưu chưa đổi được): đổi link rút gọn ở dòng link sang link dài.
    Không đổi được thì giữ nguyên link cũ + ghi log, không chặn việc đăng."""
    from . import shopee
    for ln in cap.split("\n"):
        if ln.startswith(caption_mod.LINK_LABEL + ":"):
            old = ln.split(":", 1)[1].strip()
            if not shopee.is_short(old):
                return cap
            new, note = shopee.long_link(old)
            if new:
                log.info("CAPTION_LONG_LINK job=%s page=%s code=%s %s", job["id"], job["page_folder"], job["code"], note)
                return caption_mod.replace_link(cap, old, new)
            log.warning("CAPTION_SHORT_LINK_KEPT job=%s page=%s code=%s %s", job["id"], job["page_folder"], job["code"], note)
            return cap
    return cap


def _after_finish(job: dict[str, Any], s: dict[str, Any], token: str) -> dict[str, Any]:
    """Lấy post_id, ghi PostHistory ngay (khóa chống trùng), kiểm tra đúng là Reel công khai, rồi đẩy Botcake."""
    version, timeout = s.get("graph_version", "v27.0"), int(s.get("command_timeout_sec", 120))
    post_id = None
    for _ in range(int(s.get("post_id_poll_times", 6))):
        try:
            info = meta.video_status(job["video_id"], token, version, timeout)
            post_id = info.get("post_id")
            if post_id:
                break
        except meta.GraphError:
            pass
        _sleep(int(s.get("post_id_poll_sec", 10)))
    # Lưu ID đầy đủ {page_id}_{post_id} (Meta trả post_id trần) - đúng ID để đăng comment.
    ref = meta.full_post_id(job["page_id"], post_id) if post_id else f"video:{job['video_id']}"
    job.update(db.record_posted_with_job(
        job, ref, f"Reel đã lên - {'post_id ' + ref if post_id else 'Meta chưa trả post_id, lưu theo video_id'}",
        ai_label_status=AI_NEEDS_MANUAL, pin_status=None))
    # Giãn cách tối thiểu giữa 2 Reel thật (kể cả bài tạo tay); giờ kế hoạch của Scheduler đã có jitter 10-25 phút.
    db.set_state("next_real_post_at", _fmt(_now() + timedelta(minutes=int(s.get("jitter_min", 10)))))
    log.info("REEL_POSTED job=%s page=%s code=%s post=%s", job["id"], job["page_folder"], job["code"], ref)
    job = _finalize_posted(job)
    if post_id:   # 13/12/2026: Page tự đăng 1 comment Set link ngay khi có post_id để Facebook quét link -> giỏ hàng
        cart_comment.post_after_reel(job, token, s, sleep=_sleep)
    # có post_id -> tự đẩy Botcake NGAY (trước bước kiểm Reel 1-2 phút) để Lịch sử không treo "Chưa đẩy Botcake"
    botcake_push.auto_after_post(job, s)
    comment_reply.start_watch(job, s)   # tool tự rep + nhắn riêng comment 7 ngày (Page bật công tắc)
    _verify_reel(job, s, token, info if post_id else None)
    return job


def _verify_reel(job: dict[str, Any], s: dict[str, Any], token: str, info: dict[str, Any] | None) -> None:
    """Đăng xong: xác nhận đúng là Reel (permalink /reel/ + có trong GET /{page-id}/video_reels) và báo nếu
    Facebook tự chia sẻ sang Tin. Chỉ ĐỌC Graph API, không sửa/xóa gì. Lỗi kiểm tra không làm hỏng bài đã đăng."""
    version, timeout = s.get("graph_version", "v27.0"), int(s.get("command_timeout_sec", 120))
    vid, pid = str(job.get("video_id") or ""), str(job.get("page_id") or "")
    if not vid or not pid:
        return
    try:
        # Reel vừa lên thường còn "processing" vài chục giây, chưa có trong danh sách Reels -> chờ rồi kiểm lại,
        # tránh báo nhầm "không có trong tab Reels" (lỗi thật 11/12: bài 11.12.1 kiểm quá sớm).
        tries = max(1, int(s.get("reel_verify_tries", 8)))
        for i in range(tries):
            if i or not info or not info.get("permalink_url") or "privacy" not in info:
                info = meta.video_status(vid, token, version, timeout)
            permalink = str((info or {}).get("permalink_url") or "")
            in_reels = vid in meta.page_reel_ids(pid, token, version, timeout)
            privacy = str(((info or {}).get("privacy") or {}).get("value") or "")
            published = (info or {}).get("published") is True
            vstatus = str(((info or {}).get("status") or {}).get("video_status") or "")
            public = privacy == "EVERYONE" and published
            is_reel = "/reel/" in permalink and in_reels and public and vstatus != "error"
            if is_reel or vstatus == "error" or i == tries - 1:
                break
            _sleep(float(s.get("reel_verify_sec", 15)))
        story_note = ""
        try:
            now = time.time()
            recent = [x for x in meta.page_stories(pid, token, version, timeout)
                      if str(x.get("creation_time") or "").isdigit() and now - int(x["creation_time"]) < 600]
            if recent:
                story_note = (f" · Facebook tự chia sẻ sang Tin ({len(recent)} Tin trong 10 phút qua) - app không đăng Tin;"
                              " tắt 'chia sẻ thước phim lên tin' trong cài đặt Reels của Page nếu không muốn")
        except meta.GraphError:
            pass
        url = f"https://www.facebook.com{permalink}" if permalink.startswith("/") else permalink
        if is_reel:
            note = f"REEL_OK {url} · có trong tab Reels của Page · công khai (EVERYONE), đã xuất bản{story_note}"
            log.info("REEL_VERIFIED job=%s page=%s code=%s permalink=%s in_page_reels=True story=%s",
                     job["id"], job["page_folder"], job["code"], permalink, bool(story_note))
        else:
            note = (f"REEL_NOT_VERIFIED permalink={permalink or '-'} · có trong tab Reels: {'có' if in_reels else 'KHÔNG'}"
                    f" · quyền xem: {privacy or '?'} · đã xuất bản: {'có' if published else 'KHÔNG'}"
                    f" · trạng thái video: {vstatus or '?'}{story_note}")
            log.warning("REEL_NOT_VERIFIED job=%s page=%s code=%s permalink=%s in_page_reels=%s privacy=%s published=%s "
                        "video_status=%s", job["id"], job["page_folder"], job["code"], permalink, in_reels, privacy,
                        published, vstatus)
        if story_note:
            log.warning("REEL_ALSO_STORY job=%s page=%s code=%s - Facebook tự tạo Tin sau khi đăng Reel",
                        job["id"], job["page_folder"], job["code"])
        job.update(db.update_job(job["id"], reel_check=note[:500]))
    except meta.GraphError as e:
        job.update(db.update_job(job["id"], reel_check=f"REEL_CHECK_ERROR {e.code}"))
        log.warning("REEL_CHECK_ERROR job=%s %s", job["id"], e.code)


def _finalize_posted(job: dict[str, Any]) -> dict[str, Any]:
    """Reel đã lên: chốt Đã đăng. Từ 10/12/2026 KHÔNG đăng comment / ghim link nữa -
    link Set của bài chỉ đưa vào Botcake (flow + keyword), khách nhắn inbox thì Botcake trả link."""
    _set(job, POSTED, step="DONE", comment_status="OFF", error_code=None, error_message=None,
         msg="Reel đã đăng")
    _snapshot("after_job")
    return job


def _reconcile_and_continue(job: dict[str, Any], s: dict[str, Any]) -> dict[str, Any]:
    """FR-24: lần trước đã gửi finish nhưng chưa chắc kết quả -> hỏi Meta về video_id, không đăng lại."""
    token = _token_for(job["page_id"])
    if not job.get("video_id") or not token:
        return _set(job, NEEDS_CHECK, error_code="RECONCILE_NO_DATA",
                    error_message="Không đủ dữ liệu để đối chiếu với Meta. Mở Page kiểm tra Reel rồi bấm nút tương ứng.")
    try:
        info = meta.video_status(job["video_id"], token, s.get("graph_version", "v27.0"),
                                 int(s.get("command_timeout_sec", 120)))
    except meta.GraphError as e:
        _fail(job, e.kind if e.kind != meta.PERMANENT else meta.TRANSIENT, e.code,
              f"Chưa đối chiếu được với Meta: {e.message}", s)
        return job
    st = info.get("status") or {}
    vs = str(st.get("video_status") or "").lower()
    phase = str((st.get("publishing_phase") or {}).get("status") or "").lower()
    log.info("RECONCILE job=%s video_status=%s publishing=%s post_id=%s", job["id"], vs, phase, bool(info.get("post_id")))
    if info.get("post_id") or phase in ("complete", "in_progress"):
        db.add_event(job["id"], job["status"], job["step"], "Đối chiếu Meta: Reel đã lên - không đăng lại")
        return _after_finish(job, s, token)
    if vs == "error" or phase == "error":
        return _set(job, QUEUED, step="NEW", video_id=None, run_at=_fmt(_now()),
                    msg="Đối chiếu Meta: video lần trước bị lỗi, chưa lên Page - đăng lại từ đầu")
    return _set(job, NEEDS_CHECK, error_code="RECONCILE_UNSURE",
                error_message=f"Meta báo video '{vs or '?'}' / đăng '{phase or '?'}' - chưa chắc Reel đã lên. "
                              "Mở Page kiểm tra rồi bấm 'Đã có trên Page' hoặc 'Chưa có - đăng lại'.")


# ---------------- khôi phục / chống treo (FR-28, FR-29) ----------------
def recover_on_start() -> int:
    """Job đang POSTING khi app tắt: đưa về hàng chờ; bước sau finish sẽ đối chiếu Meta, không đăng lại."""
    n = 0
    for j in db.list_jobs((POSTING,)):
        _set(j, RETRY_WAIT, run_at=_fmt(_now()), msg="Mở lại app - bài dở dang được xử lý tiếp"
             + (" (đối chiếu Meta trước, không đăng lại)" if j["step"] in AFTER_FINISH else ""))
        n += 1
    if n:
        log.warning("JOBS_RECOVERED %s", n)
    return n


def watchdog_stuck_jobs() -> None:
    s = cfg.load_settings()
    limit = _fmt(_now() - timedelta(minutes=int(s.get("posting_stuck_min", 15))))
    for j in db.list_jobs((POSTING,)):
        if j["id"] != publisher.current and j["updated_at"] < limit:
            log.warning("TASK_TIMEOUT job=%s kẹt POSTING quá hạn", j["id"])
            _set(j, RETRY_WAIT, run_at=_fmt(_now()), msg="Kẹt ở Đang đăng quá 15 phút - xử lý lại (đối chiếu trước)")


# ---------------- thao tác tay của chủ shop ----------------
def job_action(job_id: str, action: str) -> dict[str, Any]:
    job = db.get_job(job_id)
    if not job:
        return {"ok": False, "message": "Không tìm thấy bài."}
    st = job["status"]
    now = _fmt(_now())
    if action == "cancel" and st in (QUEUED, RETRY_WAIT, FAILED, HELD, NEEDS_CHECK) and job["step"] not in AFTER_FINISH:
        _set(job, CANCELLED, msg="Chủ shop hủy bài")
    elif action == "retry" and st in (FAILED, HELD) and job["step"] not in AFTER_FINISH:
        if db.history_exists(job["clip_id"]):
            return {"ok": False, "message": "Clip đã đăng - không thử lại."}
        set_page_token_problem(job["page_folder"], None)
        _set(job, QUEUED, step="NEW", attempts=0, video_id=None, run_at=now, error_code=None, error_message=None,
             msg="Chủ shop bấm Thử lại")
    elif action == "checked_not_posted" and st == NEEDS_CHECK:
        _set(job, QUEUED, step="NEW", attempts=0, video_id=None, run_at=now, error_code=None, error_message=None,
             msg="Chủ shop đã kiểm tra Page: Reel CHƯA có - đăng lại")
    elif action == "checked_posted" and st == NEEDS_CHECK:
        if job.get("post_id"):
            ref = job["post_id"]
        elif job.get("video_id"):
            ref = f"video:{job['video_id']}"
        else:
            ref = "manual-check"
        db.record_posted(job, ref)
        _set(job, POSTED, step="DONE", post_id=ref, comment_status="OFF", ai_label_status=AI_NEEDS_MANUAL,
             pin_status=None, error_code=None, error_message=None,
             msg="Chủ shop đã kiểm tra Page: Reel ĐÃ có - ghi Lịch sử, không đăng lại")
        botcake_push.auto_after_post(db.get_job(job_id), cfg.load_settings())
    elif action == "ai_confirm" and st in POSTED_STATES:
        db.update_job(job_id, ai_label_status=AI_CONFIRMED)
        db.add_event(job_id, st, job["step"], "Chủ shop xác nhận thấy nhãn AI trên Reel")
    else:
        return {"ok": False, "message": f"Không làm được '{action}' khi bài đang ở trạng thái {STATUS_LABEL.get(st, st)}."}
    log.info("JOB_ACTION job=%s action=%s", job_id, action)
    publisher.wake()
    return {"ok": True, "job": db.get_job(job_id)}


# ---------------- màn Lịch sử: Xóa dòng / Đăng lại ----------------
# Bài đang chờ / đang đăng không xóa được (tránh mất dấu bài đang chạy).
DELETE_BLOCKED = (QUEUED, POSTING, RETRY_WAIT)
# Nút Đăng lại chỉ có ở 3 trạng thái này.
REPOST_STATES = (CANCELLED, FAILED)


def delete_job(job_id: str) -> dict[str, Any]:
    """Xóa 1 dòng khỏi Lịch sử (post_jobs + job_events). CHỈ xóa hiển thị trong app:
    không gọi Meta, Reel trên Facebook giữ nguyên; bảng chống trùng (history) GIỮ NGUYÊN
    nên clip đã đăng vẫn không bao giờ bị đăng lại."""
    job = db.get_job(job_id)
    if not job:
        return {"ok": False, "message": "Không tìm thấy dòng này (có thể đã xóa)."}
    if job["status"] in DELETE_BLOCKED:
        return {"ok": False, "message": f"Bài đang ở trạng thái {STATUS_LABEL.get(job['status'])} - không xóa. "
                                        "Chờ đăng xong hoặc Hủy bài ở Hàng chờ Đăng trước."}
    db._q("DELETE FROM job_events WHERE job_id=?", (job_id,))
    db._q("DELETE FROM post_jobs WHERE id=?", (job_id,))
    db._q("UPDATE day_plan SET job_id=NULL WHERE job_id=?", (job_id,))  # giữ trạng thái kế hoạch, chỉ bỏ liên kết
    log.info("JOB_DELETED job=%s page=%s code=%s status=%s (chỉ xóa trong app, không xóa Reel)",
             job_id, job["page_folder"], job["code"], job["status"])
    return {"ok": True, "message": "Đã xóa dòng khỏi Lịch sử (Reel trên Facebook không bị xóa)."}


def repost_job(job_id: str) -> dict[str, Any]:
    """Đăng lại từ màn Lịch sử.
    - Đã hủy / Lỗi: tạo BÀI MỚI từ đúng clip trên Drive + link hiện tại của mã đó, đăng lại từ đầu qua luồng thường.
    (Không còn bước comment: bài đã đăng thì không có nút Đăng lại.)"""
    job = db.get_job(job_id)
    if not job:
        return {"ok": False, "message": "Không tìm thấy bài."}
    st = job["status"]
    if st not in REPOST_STATES:
        return {"ok": False, "message": f"Không đăng lại bài ở trạng thái {STATUS_LABEL.get(st, st)}."}
    if job["step"] in AFTER_FINISH:
        return {"ok": False, "message": "Bài lỗi sau khi đã gửi lệnh đăng - Reel có thể đã lên. "
                                        "Kiểm tra Page trước, không đăng lại để tránh trùng."}
    if db.history_exists(job["clip_id"]):
        return {"ok": False, "message": "Clip này đã đăng thành công (theo Lịch sử) - không đăng trùng."}
    page = next((p for p in cfg.load_pages() if p["drive_folder"] == job["page_folder"]), None)
    if not page:
        return {"ok": False, "message": "Page của bài này không còn trong danh sách Page."}
    from . import match_service
    try:
        day, month, _ = (int(x) for x in job["code"].split("."))
    except ValueError:
        return {"ok": False, "message": f"Mã bài {job['code']} sai dạng - không đăng lại được."}
    res = match_service.match_one_page(job["page_folder"], day, month)
    if res.get("error"):
        return {"ok": False, "message": f"Chưa đọc được Drive: {res.get('message', '')} - thử lại sau."}
    row = next((r for r in res.get("rows", []) if r["code"] == job["code"]), None)
    if not row:
        return {"ok": False, "message": "Không còn thấy clip của mã này trong .done - không đăng lại."}
    if row["status"] != "READY":
        return {"ok": False, "message": f"Mã này chưa sẵn sàng ({row['status']}): {row.get('message', '')}"}
    if (row.get("clip") or {}).get("id") != job["clip_id"]:
        return {"ok": False, "message": "Clip của mã này đã đổi trên Drive - tạo bài mới ở Hàng chờ Đăng."}
    r = enqueue(page, row)
    if not r["ok"]:
        return r
    new_id = r["job"]["id"]
    db.add_event(job_id, st, job["step"], f"Chủ shop bấm Đăng lại - tạo bài mới {new_id}")
    db.add_event(new_id, QUEUED, "NEW", f"Đăng lại từ bài {job_id} ({STATUS_LABEL.get(st)})")
    log.info("JOB_REPOST old=%s new=%s page=%s code=%s", job_id, new_id, job["page_folder"], job["code"])
    return {"ok": True, "mode": "new_job", "job": r["job"],
            "message": f"Đã tạo bài mới để đăng lại {job['code']} - {page.get('page_name', '')}."}


def reel_url(job: dict[str, Any]) -> str:
    """Link Reel đã kiểm (REEL_OK <url> / permalink=...) - không có thì link theo post_id."""
    rc = str(job.get("reel_check") or "")
    m = re.search(r"https?://\S+", rc) or re.search(r"permalink=(/\S+)", rc)
    if m:
        u = m.group(1) if m.re.groups else m.group(0)
        return ("https://www.facebook.com" + u) if u.startswith("/") else u
    pid = str(job.get("post_id") or "")
    return f"https://www.facebook.com/{pid}" if pid and not pid.startswith("video:") else ""


# Bước đăng -> chữ hiện cho chủ shop (11/12/2026: luồng "Đang đăng" ở đầu trang)
STEP_TEXT = {
    "NEW": "Đang tải clip từ Drive về máy",
    "DOWNLOADED": "Đã kiểm tra video · đang mở phiên tải lên Facebook",
    "STARTED": "Đang tải clip lên Facebook",
    "UPLOADED": "Tải lên xong · đang gửi lệnh đăng Reel",
    "FINISH_SENT": "Đang gửi lệnh đăng Reel",
    "FINISHED": "Facebook đang xử lý video · chờ post_id",
    "BROWSER": "Đang đăng qua trình duyệt (tải clip, dán caption, chờ gợi ý giỏ hàng)",
    "BROWSER_SUBMITTED": "Đã bấm Đăng trên Facebook · đang tìm Reel mới",
}
LIVE_KEEP_MIN = 15   # luồng đã xong / lỗi còn hiện ở đầu trang 15 phút
FINAL_FAIL = (FAILED, NEEDS_CHECK, HELD)


def _stage(j: dict[str, Any], now: str) -> tuple[str, str]:
    """(kind, text): kind = wait | run | ok | fail."""
    st, step = j["status"], j.get("step") or "NEW"
    if st == POSTING:
        return "run", STEP_TEXT.get(step, "Đang đăng")
    if st == QUEUED:
        if j["id"] != publisher.current and j["run_at"] <= now:
            return "wait", "Chờ tới lượt - app đăng lần lượt từng clip"
        return "wait", f"Chờ đăng lúc {j['run_at'][11:16]}"
    if st == RETRY_WAIT:
        why = j.get("error_message") or ""
        last = next((e["message"] for e in reversed(j.get("events") or []) if e.get("message")), "")
        return "wait", f"Chờ đăng lúc {j['run_at'][11:16]} · {why or last}".rstrip(" ·")
    if st in POSTED_STATES:
        if not j.get("reel_check"):
            return "ok", f"Đã đăng xong · post_id {j.get('post_id') or '-'} · đang kiểm tra Reel công khai"
        rc = str(j["reel_check"])
        if rc.startswith("REEL_OK"):
            return "ok", f"Đã đăng xong · post_id {j.get('post_id') or '-'} · Reel công khai, có trong tab Reels"
        return "ok", f"Đã đăng · post_id {j.get('post_id') or '-'} · chưa xác nhận được Reel: {rc[:160]}"
    if st == SIMULATED:
        return "ok", "Đã mô phỏng (DRY_RUN) - không đăng thật"
    if st == SKIPPED:
        return "ok", "Bỏ qua - clip đã đăng trước đó"
    return "fail", f"Lỗi{(' ' + j['error_code']) if j.get('error_code') else ''}: {j.get('error_message') or STATUS_LABEL.get(st, st)}"


def posted_at(j: dict[str, Any]) -> str:
    """Giờ Reel lên Page = lần đầu bài vào trạng thái Đã đăng (theo sự kiện của bài)."""
    return next((e["at"] for e in (j.get("events") or []) if e.get("status") in POSTED_STATES), "")


def live_streams(jobs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Mọi luồng đang đăng (đang chạy, đến giờ chờ lượt, chờ thử lại / giãn cách) + luồng vừa xong / lỗi
    trong LIVE_KEEP_MIN phút. Mỗi luồng 1 dòng: clip, Page, mã bài, bước hiện tại."""
    now_t = _now()
    now, keep = _fmt(now_t), _fmt(now_t - timedelta(minutes=LIVE_KEEP_MIN))
    out = []
    for j in jobs:
        st = j["status"]
        ran = any(e.get("status") == POSTING for e in j.get("events") or [])
        if st == POSTING or st == RETRY_WAIT or (st == QUEUED and j["run_at"] <= now):
            pass
        elif j["updated_at"] >= keep and (st in FINAL_FAIL or (ran and st in (*POSTED_STATES, SIMULATED, SKIPPED))):
            pass
        else:
            continue
        kind, text = _stage(j, now)
        started = next((e["at"] for e in (j.get("events") or []) if e.get("status") == POSTING), "")
        out.append({
            "id": j["id"], "page_name": j["page_name"], "page_folder": j["page_folder"], "code": j["code"],
            "clip": Path(str(j.get("clip_path") or "")).name, "status": st, "label": STATUS_LABEL.get(st, st),
            "kind": kind, "text": text, "step": j.get("step"), "started_at": started,
            "posted_at": posted_at(j),
            "post_id": j.get("post_id") or "", "reel_url": reel_url(j) if kind == "ok" else "",
        })
    order = {"run": 0, "wait": 1, "fail": 2, "ok": 3}
    out.sort(key=lambda r: (order[r["kind"]], r["started_at"] or "9", r["code"]))
    return out


def view() -> dict[str, Any]:
    jobs = db.list_jobs(limit=300)
    for j in jobs:
        j["label"] = STATUS_LABEL.get(j["status"], j["status"])
        j["events"] = db.job_events(j["id"])
        if j["status"] in POSTED_STATES:
            j["botcake"] = botcake_push.status_for(j["page_folder"], j["code"])
            j["comment_reply"] = comment_reply.status_for_job(j)
            j["cart"] = cart_info(j)
            j["cart_comment"] = cart_comment.status_text(j)
            j["reel_url"] = reel_url(j)
            j["posted_at"] = posted_at(j)
    pages = cfg.load_pages()
    return {
        "live": live_streams(jobs),
        "jobs": jobs,
        "stopped": is_stopped(),
        "current": publisher.current,
        "dry_run": bool(cfg.load_settings()["dry_run"]),
        "next_real_post_at": db.get_state("next_real_post_at"),
        "paused_pages": {p["drive_folder"]: page_paused_until(p["drive_folder"]) for p in pages
                         if page_paused_until(p["drive_folder"])},
        "token_problems": {p["drive_folder"]: page_token_problem(p["drive_folder"]) for p in pages
                           if page_token_problem(p["drive_folder"])},
        "ai_unconfirmed": [j for j in jobs if j["status"] in POSTED_STATES and j.get("ai_label_status") != AI_CONFIRMED],
    }
