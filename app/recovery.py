"""RecoveryManager - Luồng 7, khôi phục sau tắt đột ngột / mất điện (FR-29, FR-33, NFR-11).

Khởi động: đọc cờ cleanShutdown của lần trước.
- Sạch: chỉ xử lý job còn dở (nếu có), không hiện banner.
- Không sạch: khóa lịch (recovery_in_progress) -> kiểm tra toàn vẹn SQLite (hỏng thì lùi về snapshot tốt gần nhất)
  -> phân loại từng job -> đối chiếu Meta cho job đã gửi finish mà chưa có post_id -> báo 3 con số
  (giữ nguyên / làm tiếp / cần kiểm tra tay) + log POWER_LOSS_RECOVERED -> mở khóa.
Không bao giờ xóa job, PostHistory hay journal trong lúc khôi phục.
"""
from __future__ import annotations

import json
import shutil
import sqlite3
from typing import Any

from . import backup
from . import config as cfg
from . import db
from . import publisher as pub
from .logs import log


def mark_started() -> bool:
    """Trả về True nếu lần chạy trước tắt không sạch. Đặt cleanShutdown=false cho lần chạy này."""
    prev = db.get_state("clean_shutdown")
    unclean = prev == "false"
    db.set_state("clean_shutdown", "false")
    db.set_state("heartbeat", db.now_iso())
    return unclean


def mark_clean_shutdown() -> None:
    try:
        db.set_state("clean_shutdown", "true")
        log.info("APP_STOP clean_shutdown=true")
    except Exception:
        pass


def verify_integrity() -> dict[str, Any]:
    try:
        r = db._q("PRAGMA integrity_check")[0][0]
        if r == "ok":
            return {"ok": True}
        problem = str(r)
    except sqlite3.DatabaseError as e:
        problem = str(e)
    good = backup.last_good_snapshot()
    if not good:
        log.error("DB_CORRUPT_NO_SNAPSHOT %s", problem)
        return {"ok": False, "message": f"SQLite hỏng ({problem}) và không có snapshot tốt."}
    backup.restore_path_raw(good)
    db._initialized = False
    log.warning("DB_RESTORED_FROM_SNAPSHOT %s (%s)", good.name, problem)
    return {"ok": True, "restored_from": good.name, "problem": problem}


def recover_all(unclean: bool) -> dict[str, Any]:
    report: dict[str, Any] = {"unclean": unclean, "kept": 0, "resumed": 0, "manual": 0, "restored_from": None,
                              "at": db.now_iso(), "details": []}
    if unclean:
        db.set_state("recovery_in_progress", "true")
        log.warning("POWER_LOSS_DETECTED last_heartbeat=%s", db.get_state("heartbeat"))
        integ = verify_integrity()
        report["restored_from"] = integ.get("restored_from")
        if not integ["ok"]:
            report["error"] = integ["message"]
    # file tạm của lần chạy trước (gồm .part / .partial của rclone) không bao giờ được đem đi đăng
    tmp = pub.TMP_DIR
    if tmp.exists():
        for p in tmp.iterdir():
            shutil.rmtree(p, ignore_errors=True) if p.is_dir() else p.unlink(missing_ok=True)

    for j in db.list_jobs((pub.QUEUED, pub.RETRY_WAIT, pub.POSTING)):
        last = db.last_job_event(j["id"])
        if last and last["step"] and last["step"] != j["step"]:
            report["details"].append(f"{j['id']}: journal {last['step']} khác bảng {j['step']}")
        if j["status"] != pub.POSTING and j["step"] not in pub.AFTER_FINISH and j["step"] != "HISTORY_SAVED":
            report["kept"] += 1
            continue
        if j["step"] in pub.AFTER_FINISH:
            # Đối chiếu Meta ngay (FR-24): đã lên -> ghi post_id + comment; không chắc -> Cần kiểm tra tay.
            pub._set(j, pub.RETRY_WAIT, run_at=pub._fmt(pub._now()), msg="Khôi phục: đối chiếu với Meta trước khi làm tiếp")
            try:
                pub.publish(j)
            except Exception as e:
                log.exception("RECOVERY_RECONCILE_ERROR job=%s", j["id"])
                pub._set(j, pub.NEEDS_CHECK, error_code="RECONCILE_ERROR",
                         error_message=f"Không đối chiếu được ({type(e).__name__}) - mở Page kiểm tra tay.")
            j = db.get_job(j["id"]) or j
            if j["status"] == pub.NEEDS_CHECK:
                report["manual"] += 1
            else:
                report["resumed"] += 1
            report["details"].append(f"{j['page_name']} {j['code']}: {pub.STATUS_LABEL.get(j['status'])}")
            continue
        step = j["step"]
        pub._set(j, pub.RETRY_WAIT, run_at=pub._fmt(pub._now()),
                 msg=f"Khôi phục: làm tiếp từ bước {step}"
                     + (" (đăng lại comment, không đăng lại Reel)" if step == "HISTORY_SAVED" else " (tải lại clip, chưa lên Page)"))
        report["resumed"] += 1
    report["manual"] += len([j for j in db.list_jobs((pub.NEEDS_CHECK,))
                             if j["updated_at"] < report["at"]])  # job cần kiểm tra tay còn từ trước

    from . import scheduler
    if db.first_run_completed():
        report["overdue"] = scheduler.reschedule_overdue_jobs()
    if unclean:
        if report["kept"] or report["resumed"] or report["manual"] or report["restored_from"] or report.get("error"):
            db.set_state("recovery_report", json.dumps(report, ensure_ascii=False))  # chỉ hiện banner khi có việc để báo
        db.journal("recovery", report["at"], "DONE", f"kept={report['kept']} resumed={report['resumed']} manual={report['manual']}")
        log.warning("POWER_LOSS_RECOVERED kept=%s resumed=%s manual=%s restored_from=%s",
                    report["kept"], report["resumed"], report["manual"], report["restored_from"])
        db.set_state("recovery_in_progress", "false")
    elif report["resumed"] or report["manual"]:
        log.info("JOBS_RECOVERED resumed=%s manual=%s", report["resumed"], report["manual"])
    return report


def banner() -> dict[str, Any] | None:
    raw = db.get_state("recovery_report")
    if not raw:
        return None
    r = json.loads(raw)
    return None if r.get("dismissed") else r


def dismiss_banner() -> None:
    raw = db.get_state("recovery_report")
    if raw:
        r = json.loads(raw)
        r["dismissed"] = True
        db.set_state("recovery_report", json.dumps(r, ensure_ascii=False))


def startup() -> dict[str, Any]:
    """Gọi 1 lần khi mở app, TRƯỚC khi chạy Scheduler / Publisher."""
    try:
        unclean = mark_started()
    except sqlite3.DatabaseError as e:  # DB hỏng tới mức không mở được
        log.error("DB_OPEN_FAILED %s", e)
        good = backup.last_good_snapshot()
        if not good:
            raise
        backup.restore_path_raw(good)
        db._initialized = False
        unclean = mark_started()
        db.set_state("recovery_restored_raw", good.name)
    return recover_all(unclean)
