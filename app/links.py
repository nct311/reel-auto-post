"""Form Nhập link: chủ shop dán nguyên đoạn Set cho từng Page + mã ngày/buổi, tool làm hết phần còn lại.

    Set 1:
    Áo mẫu trái: https://s.shopee.vn/...
    Áo mẫu phải: https://s.shopee.vn/...
    Set 2:
    Áo chấm bi: https://s.shopee.vn/...

save(): tách Set (linkdoc.parse_block) -> link chính = link đầu Set 1 -> tự lấy tên thật của link chính
cho caption -> lưu SQLite (post_links.sets_json) -> sinh caption (dưới 150 ký tự + 6 hashtag) + comment
(dòng link chính rồi Set 1, Set 2... đủ tên + link) -> báo Scheduler kiểm tra lại buổi đó ngay.
Không có file trung gian, không đẩy gì lên Drive, không nhập tay caption / hashtag.
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any

from . import caption as cap_mod
from . import config as cfg
from . import db, linkdoc, shopee
from . import publisher as pub
from .logs import log

CODE_RE = re.compile(r"^(\d{1,2})\.(\d{1,2})\.([12])$")
WAIT, READY_LABEL = "Chờ link", "Sẵn sàng đăng"
NO_CLIP = "Page này chưa có video cho ngày/buổi đã chọn, không lưu được link"


def no_clip_message(page_folder: str, code: str) -> str:
    return (f"{NO_CLIP} (mã {code}). Vừa thêm clip lên Drive thì chờ khoảng 1 phút - tool tự quét Drive và mở khóa.")


def _page(folder: str) -> dict[str, Any] | None:
    return next((p for p in cfg.load_pages() if p["drive_folder"] == folder), None)


def _auto(page: dict[str, Any], code: str, doc) -> Any:
    folder = page["drive_folder"]
    day_key = code.rsplit(".", 1)[0]
    stored = db.get_caption(folder, code)
    return cap_mod.build_caption(doc, category=page.get("category"), categories=cfg.load_categories(),
                                 seed=f"{folder}|{code}", used_openings=db.openings_for_day(day_key, folder, code),
                                 prefer_opening=stored["opening"] if stored and stored["txt_hash"] == doc.link_hash
                                 else None)


def preview(page: dict[str, Any], code: str, row: dict[str, Any]) -> dict[str, Any]:
    """Caption + comment đúng như sẽ đăng (cùng hàm, cùng seed với lúc đăng)."""
    doc = linkdoc.from_stored(row, code=code)
    auto = _auto(page, code, doc)
    manual = row.get("manual_caption") or ""
    c = cap_mod.manual_caption(manual, doc) if manual else auto
    return {"caption": c.text, "caption_ok": c.ok, "caption_len": c.length, "caption_note": c.message,
            "caption_main": cap_mod.main_part(c.text), "caption_auto_main": cap_mod.main_part(auto.text),
            "caption_manual": bool(manual), "caption_max": cap_mod.MANUAL_MAX,
            "hashtags": [w for w in c.text.split() if w.startswith("#")], "comment": cap_mod.build_comment(doc),
            "sets": linkdoc.stored_sets(row), "text": linkdoc.to_text(linkdoc.stored_sets(row)),
            "link_count": doc.link_count, "set_count": len(doc.sets)}


def _parse(page_folder: str, code: str, text: str) -> dict[str, Any]:
    page = _page(page_folder)
    if not page:
        return {"ok": False, "message": "Không có Page này trong bảng Page."}
    if not CODE_RE.match(code or ""):
        return {"ok": False, "message": "Mã phải dạng ngày.tháng.buổi, vd 9.12.1 (sáng) hoặc 9.12.2 (tối)."}
    if not db.has_clip(page_folder, code):   # không lưu link không gắn với video nào (12/12/2026)
        log.info("LINK_NO_CLIP page=%s code=%s", page_folder, code)
        return {"ok": False, "no_clip": True, "message": no_clip_message(page_folder, code)}
    sets, errors, warnings = linkdoc.parse_block(text, is_shopee=shopee.is_shopee)
    if errors:
        return {"ok": False, "message": "Chưa lưu: " + " ".join(errors), "errors": errors, "warnings": warnings}
    main = linkdoc.main_link(sets)
    full, note = shopee.product_name(main["url"])
    if full:
        name = shopee.short_name(full)
    else:
        name = shopee.short_name(main["name"]) if main["name"] else ""
        note = f"{note} - caption dùng tên đã dán" if name else note
    long_url, long_note = shopee.long_link(main["url"])   # caption dùng link dài (11/12/2026)
    if shopee.is_short(main["url"]) and not long_url:
        warnings = [*warnings, f"Chưa đổi được link rút gọn sang link dài ({long_note}) - lúc đăng tool sẽ thử lại."]
    return {"ok": True, "page": page, "sets": sets, "warnings": warnings, "main": main, "full": full or "",
            "name": name, "note": note, "caption_url": long_url or ""}


def draft(page_folder: str, code: str, text: str) -> dict[str, Any]:
    """Xem trước caption tự sinh khi vừa dán link (CHƯA lưu gì) để chủ shop sửa trong ô caption."""
    p = _parse(page_folder, code, text)
    if not p["ok"]:
        return p
    row = {"url": p["main"]["url"], "product_name": p["name"], "sets_json": json.dumps(p["sets"], ensure_ascii=False),
           "caption_url": p["caption_url"]}
    doc = linkdoc.from_stored(row, code=code)
    auto = _auto(p["page"], code, doc)
    return {"ok": auto.ok, "message": auto.message, "caption_main": cap_mod.main_part(auto.text),
            "caption_len": auto.length, "caption_max": cap_mod.MANUAL_MAX, "product_name": p["name"],
            "link_line": cap_mod.link_line(p["caption_url"] or p["main"]["url"]), "warnings": p["warnings"]}


def save(page_folder: str, code: str, text: str, caption: str | None = None) -> dict[str, Any]:
    """caption = caption chính chủ shop đã sửa trong ô (None = không gửi -> dùng caption tool tự sinh)."""
    if caption is not None and caption.strip():
        err = cap_mod.check_manual(caption)
        if err:
            return {"ok": False, "message": "Chưa lưu: " + err}
    return _save(page_folder, code, text, caption)


def _save(page_folder: str, code: str, text: str, caption: str | None) -> dict[str, Any]:
    page = _page(page_folder)
    if not page:
        return {"ok": False, "message": "Không có Page này trong bảng Page."}
    if not CODE_RE.match(code or ""):
        return {"ok": False, "message": "Mã phải dạng ngày.tháng.buổi, vd 9.12.1 (sáng) hoặc 9.12.2 (tối)."}
    if not db.has_clip(page_folder, code):   # không lưu link không gắn với video nào (12/12/2026)
        log.info("LINK_NO_CLIP page=%s code=%s", page_folder, code)
        return {"ok": False, "no_clip": True, "message": no_clip_message(page_folder, code)}
    sets, errors, warnings = linkdoc.parse_block(text, is_shopee=shopee.is_shopee)
    if errors:
        return {"ok": False, "message": "Chưa lưu: " + " ".join(errors), "errors": errors, "warnings": warnings}
    main = linkdoc.main_link(sets)
    full, note = shopee.product_name(main["url"])       # tên thật của link chính cho caption
    if full:
        name = shopee.short_name(full)
    else:
        name = shopee.short_name(main["name"]) if main["name"] else ""
        note = f"{note} - caption dùng tên đã dán" if name else note
    sets_json = json.dumps(sets, ensure_ascii=False)
    caption_url, long_note = shopee.long_link(main["url"])   # Facebook không đọc được s.shopee.vn trong caption
    caption_url = caption_url or ""
    if shopee.is_short(main["url"]) and not caption_url:
        warnings = [*warnings, f"Chưa đổi được link rút gọn sang link dài ({long_note}) - lúc đăng tool sẽ thử lại."]
    log.info("LINK_LONG page=%s code=%s %s", page_folder, code, long_note)
    manual = cap_mod.main_part(caption or "")
    if manual:   # trùng y caption tự sinh thì coi như không sửa (để tool tự sinh tiếp như cũ)
        auto = _auto(page, code, linkdoc.from_stored({"url": main["url"], "product_name": name,
                                                      "sets_json": sets_json, "caption_url": caption_url}, code=code))
        if manual == cap_mod.main_part(auto.text):
            manual = ""
    db.set_link(page_folder, code, main["url"], name, full or "", note, sets_json, manual, caption_url)
    n = sum(len(x["links"]) for x in sets)
    log.info("LINK_SAVED page=%s code=%s sets=%s links=%s name=%r (%s)", page_folder, code, len(sets), n, name[:40], note)
    from . import scheduler
    scheduler.link_saved(page_folder, code)
    row = db.get_link(page_folder, code)
    out = {"ok": True, "page_folder": page_folder, "code": code, "url": main["url"], "product_name": name,
           "full_name": full or "", "name_note": note, "status": READY_LABEL, "warnings": warnings,
           **preview(page, code, row)}
    if manual:
        log.info("CAPTION_MANUAL page=%s code=%s len=%s", page_folder, code, len(manual))
    out["message"] = (f"Đã lưu {code} - {page.get('page_name', page_folder)}: {len(sets)} Set, {n} link. "
                      + (f"Tên sản phẩm chính: {name}." if name else f"Chưa lấy được tên sản phẩm ({note}) - caption dùng tên chung.")
                      + " Bài sẽ tự đăng theo lịch.")
    return out


def remove(page_folder: str, code: str) -> dict[str, Any]:
    if not db.get_link(page_folder, code):
        return {"ok": False, "message": "Mã này chưa có link."}
    db.delete_link(page_folder, code)
    log.info("LINK_DELETED page=%s code=%s", page_folder, code)
    return {"ok": True, "message": f"Đã xóa link {code}. Bài về trạng thái Chờ link."}


DELETABLE = ("QUEUED", "RETRY_WAIT", "HELD", "FAILED", "NEEDS_CHECK", "SIMULATED")


def _post_jobs(page_folder: str, code: str) -> list[dict[str, Any]]:
    return [j for j in db.list_jobs() if j["page_folder"] == page_folder and j["code"] == code
            and j["status"] != "CANCELLED"]


def delete_block(page_folder: str, code: str) -> str:
    """Lý do KHÔNG xóa được bài khỏi Hàng chờ (rỗng = xóa được)."""
    from . import publisher as pub
    for j in _post_jobs(page_folder, code):
        if j["status"] == pub.POSTING:
            return "Bài đang đăng - chờ đăng xong rồi xóa trong Lịch sử."
        if j["status"] in pub.POSTED_STATES or db.history_exists(j["clip_id"]):
            return "Bài đã đăng lên Facebook - xóa dòng trong Lịch sử (chỉ xóa hiển thị, không xóa Reel)."
        if j["step"] in pub.AFTER_FINISH + ("BROWSER_SUBMITTED",):
            return "Bài đã gửi lệnh đăng, Reel có thể đã lên - kiểm tra Page trước, không xóa ở Hàng chờ."
    return ""


def delete_post(page_folder: str, code: str) -> dict[str, Any]:
    """Xóa bài đẩy nhầm (12/12/2026): hủy bài trong Hàng chờ + lịch hẹn, xóa link Set + caption đã lưu.
    Clip trên Drive giữ nguyên (không gọi rclone) -> clip quay về Chờ link. Bài đã đăng / đang đăng: không xóa ở đây."""
    from . import publisher as pub
    page = next((p for p in cfg.load_pages() if p["drive_folder"] == page_folder), None)
    name = (page or {}).get("page_name", page_folder)
    why = delete_block(page_folder, code)
    if why:
        return {"ok": False, "message": why}
    jobs = [j for j in _post_jobs(page_folder, code) if j["status"] in DELETABLE]
    lk = db.get_link(page_folder, code)
    if not jobs and not lk:
        return {"ok": False, "message": f"{code} - {name} chưa có bài / link để xóa."}
    for j in jobs:
        pub._set(j, pub.CANCELLED, error_code="DELETED_BY_USER",
                 msg="Chủ shop xóa bài khỏi Hàng chờ Đăng - hủy lịch đăng, xóa link Set + caption (clip trên Drive giữ nguyên)")
    if lk:
        db.delete_link(page_folder, code)
    ids = [j["id"] for j in jobs]
    try:
        d, m, sess = (int(x) for x in code.split("."))
    except ValueError:
        d = m = sess = 0
    for r in db._q("SELECT day, page_folder, session, job_id FROM day_plan WHERE page_folder=? AND session=?",
                   (page_folder, sess)):
        if r["job_id"] in ids or r["day"].endswith(f"-{m:02d}-{d:02d}"):
            db._q("UPDATE day_plan SET job_id=NULL, status='WAIT_LINK', checked_at=?, note=? "
                  "WHERE day=? AND page_folder=? AND session=?",
                  (db.now_iso(), "Đã xóa bài - chờ dán link lại.", r["day"], page_folder, sess))
    log.info("POST_DELETED page=%s code=%s jobs=%s link=%s (clip Drive giữ nguyên)", page_folder, code, ids, bool(lk))
    return {"ok": True, "message": f"Đã xóa bài {code} - {name}: hủy lịch đăng, xóa link Set và caption. "
                                   "Clip trên Drive giữ nguyên, quay về Chờ link."}


def list_for_day(day: str) -> dict[str, Any]:
    """Mọi Page đang bật x buổi của Page cho ngày đó: Chờ link / Sẵn sàng đăng (+ caption xem trước)."""
    d = datetime.strptime(day, "%Y-%m-%d")
    pages = [p for p in cfg.load_pages() if p.get("enabled", True)]
    codes = [f"{d.day}.{d.month}.{s}" for s in (1, 2)]
    saved = db.links_for_codes(codes)
    plan = {(r["page_folder"], r["session"]): r for r in db.plan_for_day(day)}
    by_code: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for j in db.list_jobs():
        if j["code"] in codes:
            by_code.setdefault((j["page_folder"], j["code"]), []).append(j)
    from . import scheduler
    if not plan:   # ngày chưa lập lịch: hiện giờ dự kiến (không lưu) - đã gồm giờ hẹn riêng
        preview_plan = {(r["page_folder"], r["session"]): r for r in scheduler.compute_plan(d.replace(tzinfo=db.VN_TZ))}
    else:
        preview_plan = {}
    rows = []
    for p in pages:
        for s in [x for x in (p.get("slots") or [1, 2]) if x in (1, 2)]:
            code = f"{d.day}.{d.month}.{s}"
            lk = saved.get((p["drive_folder"], code))
            pr = plan.get((p["drive_folder"], s)) or {}
            job = db.get_job(pr["job_id"]) if pr.get("job_id") else None
            if not job:   # bài tạo bằng Đăng ngay / Tạo bài tay khi chưa có lịch ngày đó
                job = next((j for j in by_code.get((p["drive_folder"], code), [])
                            if j["status"] in pub.ACTIVE_STATES + (pub.SIMULATED,)), None)
            at = pr.get("planned_at") or (preview_plan.get((p["drive_folder"], s)) or {}).get("planned_at") or ""
            if job:   # đã tạo bài: hiện đúng trạng thái bài, không còn là "Chờ link"
                status, done = pub.STATUS_LABEL.get(job["status"], job["status"]), True
                if job["status"] == pub.QUEUED:   # đã tới giờ -> Đang đăng; chưa tới -> Đã hẹn giờ
                    status = "Đang đăng" if job["run_at"] <= pub._fmt(pub._now()) else f"Đã hẹn {job['run_at'][11:16]}"
            elif pr.get("status") == "ALREADY_POSTED":
                status, done = "Đã đăng", True
            else:
                status, done = (READY_LABEL if lk else WAIT), False
            row = {"page_folder": p["drive_folder"], "page_name": p.get("page_name", p["drive_folder"]),
                   "session": s, "code": code, "planned_at": at[11:16], "planned_full": at,
                   "custom_time": "Giờ hẹn riêng" in (pr.get("note") or "") or bool(
                       (preview_plan.get((p["drive_folder"], s)) or {}).get("note", "").endswith("Giờ hẹn riêng.")),
                   "job_status": job["status"] if job else "",
                   "plan_status": pr.get("status") or "", "url": lk["url"] if lk else "",
                   "caption_url": (lk.get("caption_url") or "") if lk else "",
                   "product_name": lk["product_name"] if lk else "", "name_note": lk["name_note"] if lk else "",
                   "status": status, "done": done, "has_clip": db.has_clip(p["drive_folder"], code)}
            if lk:
                row.update(preview(p, code, lk))
            js = row["job_status"]
            open_job = js in (pub.QUEUED, pub.RETRY_WAIT)
            row["can_reschedule"] = (not job or open_job) and pr.get("status") != "ALREADY_POSTED"
            row["can_post_now"] = bool(lk) and bool(row.get("caption_ok")) and row["can_reschedule"]
            row["can_delete"] = (bool(lk) or (bool(job) and js in DELETABLE)) and not delete_block(p["drive_folder"], code)
            rows.append(row)
    return {"day": day, "rows": rows, "waiting": sum(1 for r in rows if r["status"] == WAIT),
            "ready": sum(1 for r in rows if r["status"] == READY_LABEL)}
