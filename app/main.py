"""Reels Auto Poster - app localhost (Phase 0-6)."""
from __future__ import annotations

import atexit
import os
import re
import socket
import threading
import time
import webbrowser
from pathlib import Path
from typing import Any

import uvicorn
from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

from . import config as cfg
from . import (auth, botcake, botcake_api, botcake_push, content, db, health, library, logsend, match_service, publisher, support_server,
               links, recovery, report, scheduler, updater)
from .logs import log
from .scanner import scanner

STATIC = Path(__file__).resolve().parent / "static"

app = FastAPI(title="Reels Auto Poster", docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=STATIC), name="static")

def _code_stamp() -> float:
    """Mốc mới nhất của code app (.py). Khác lúc mở app = code đã sửa nhưng app đang chạy bản cũ."""
    return max((f.stat().st_mtime for f in Path(__file__).parent.rglob("*.py")), default=0.0)


_CODE_STAMP = _code_stamp()


def code_stale() -> bool:
    try:
        return _code_stamp() > _CODE_STAMP + 1
    except OSError:
        return False


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-store"})  # luôn lấy giao diện mới sau khi cập nhật


@app.get("/favicon.ico")
def favicon():
    return FileResponse(STATIC / "logo.svg", media_type="image/svg+xml")


def _botcake_key_count() -> dict[str, int]:
    """Botcake theo từng Page: bao nhiêu Page đang bật có key Public API (không trả key)."""
    pids = [str(p.get("page_id") or "") for p in cfg.load_pages() if p.get("enabled")]
    return {"pages": len(pids), "with_key": sum(1 for pid in pids if pid and botcake_api.key_for(pid))}


@app.get("/api/status")
def status():
    s = cfg.load_settings()
    return {"version": s["app_version"], "dry_run": bool(s["dry_run"]), "timezone": s["timezone"],
            "phase": 6, "update": _upd_brief(), "first_run_completed": db.first_run_completed(),
            "scheduler_locked": scheduler.locked_reason(), "stopped": publisher.is_stopped(), "botcake_keys": _botcake_key_count(),
            "code_stale": code_stale()}


@app.get("/api/auth/status")
def auth_status():
    return auth.status()


@app.post("/api/auth/exchange")
def auth_exchange(body: dict[str, Any] = Body(...)):
    return auth.exchange_and_import(str(body.get("user_token") or ""), str(body.get("via_id") or ""))


@app.post("/api/vias/add")
def vias_add(body: dict[str, Any] = Body(...)):
    return auth.add_via(str(body.get("name") or ""))


@app.post("/api/vias/app")
def vias_app(body: dict[str, Any] = Body(...)):
    """Lưu Meta App ID + App Secret riêng của 1 via (secret không bao giờ trả lại giao diện)."""
    return auth.set_via_app(str(body.get("id") or ""), str(body.get("app_id") or ""), str(body.get("app_secret") or ""))


@app.post("/api/vias/rename")
def vias_rename(body: dict[str, Any] = Body(...)):
    return auth.rename_via(str(body.get("id") or ""), str(body.get("name") or ""))


@app.post("/api/vias/delete")
def vias_delete(body: dict[str, Any] = Body(...)):
    return auth.delete_via(str(body.get("id") or ""))


@app.get("/api/pages")
def list_pages():
    tokens = cfg.load_tokens()
    vias = auth.load_vias()
    out = []
    for p in cfg.load_pages():
        pid = str(p.get("page_id") or "")
        out.append({**p, "has_token": bool(pid and tokens.get(pid)),  # không bao giờ trả token
                    "token_info": auth.page_token_info(p, vias),
                    "botcake_key": botcake_api.page_key_info(pid)})       # không bao giờ trả key Botcake
    return {"pages": out}


@app.post("/api/pages/update")
def update_page(body: dict[str, Any] = Body(...)):
    folder = body.get("drive_folder")
    pages = cfg.load_pages()
    page = next((p for p in pages if p["drive_folder"] == folder), None)
    if not page:
        raise HTTPException(404, "Không tìm thấy Page.")
    if "page_id" in body:
        pid = str(body["page_id"] or "").strip()
        if pid and not pid.isdigit():
            raise HTTPException(400, "page_id chỉ gồm chữ số.")
        page["page_id"] = pid
    for key in ("enabled", "botcake_enabled", "botcake_auto", "comment_reply", "browser_cart"):
        if key in body:
            page[key] = bool(body[key])
    if "browser_mode" in body:          # "auto" (tool tự tìm nút) | "template" (theo mẫu thao tác của Page)
        page["browser_mode"] = "template" if body["browser_mode"] == "template" else "auto"
    if "browser_stop_caption" in body:  # dừng ở bước caption để chủ shop tự gắn biểu ngữ
        page["browser_stop_caption"] = bool(body["browser_stop_caption"])
    if "browser_banner_fail" in body:   # khi chưa gắn được biểu ngữ sản phẩm: "post" (mặc định) | "stop"
        page["browser_banner_fail"] = "stop" if body["browser_banner_fail"] == "stop" else "post"
    if "slots" in body:
        slots = sorted({int(x) for x in body["slots"] if int(x) in (1, 2)})
        page["slots"] = slots
    cfg.save_pages(pages)
    if str(body.get("token") or "").strip():
        raise HTTPException(400, "Không dán token Page trực tiếp nữa (token Explorer chỉ sống 1-2 giờ). "
                                 "Dùng mục Cài đặt > Token Page dài hạn để tool tự đổi và kiểm chứng.")
    log.info("PAGE_UPDATED %s", folder)
    return {"ok": True}


# ---------------- Phase 1: quét Drive, Page, Đã/Chưa đăng ----------------
@app.get("/api/overview")
def overview():
    pages = cfg.load_pages()
    enabled = [p for p in pages if p.get("enabled", True)]
    view_counts = library.clip_view()["counts"]
    first_done = db.first_run_completed()
    return {
        "pages_total": len(pages), "pages_enabled": len(enabled),
        "pages_with_id": len([p for p in enabled if p.get("page_id")]),
        "pages_without_id": len([p for p in enabled if not p.get("page_id")]),
        "reels_planned_today": sum(len(p.get("slots") or []) for p in enabled),
        "clips_unposted": view_counts["unposted"], "clips_posted": view_counts["posted"],
        "first_run_completed": first_done,
        "history_empty": db.history_count() == 0,
        "scheduler_locked": not first_done,
        "scan": scanner.state,
        "deleted": cfg.load_deleted_pages(),
        "page_scans": db.page_scans(),
    }


@app.post("/api/scan")
def scan(body: dict[str, Any] = Body(default={})):
    if not scanner.request(full=bool(body.get("full"))):
        raise HTTPException(409, "Đang quét Drive, vui lòng chờ lượt quét hiện tại xong.")
    return {"ok": True}


@app.get("/api/scan/status")
def scan_status():
    return scanner.state


@app.get("/api/clips")
def clips():
    return library.clip_view()


@app.post("/api/posted/mark")
def posted_mark(body: dict[str, Any] = Body(...)):
    ids = [str(x) for x in (body.get("ids") or [])]
    if not ids:
        raise HTTPException(400, "Chưa chọn clip nào.")
    return library.mark_posted(ids)


@app.post("/api/posted/unmark")
def posted_unmark(body: dict[str, Any] = Body(...)):
    ids = [str(x) for x in (body.get("ids") or [])]
    r = library.unmark_many(ids) if ids else library.unmark_posted(str(body.get("id", "")))
    if not r["ok"]:
        raise HTTPException(400, r["message"])
    return r


@app.post("/api/first-run/complete")
def first_run_complete():
    # Hoàn tất trước khi quét Drive xong = tool chưa kịp tick sẵn các folder đến ngày cắt -> chặn.
    st = scanner.state
    if st.get("running"):
        raise HTTPException(409, "Đang quét Drive - tool đang tick sẵn các folder đến ngày cắt. Chờ quét xong rồi bấm "
                                 "Đánh dấu đã đăng và Hoàn tất.")
    if st.get("ok") is None:
        raise HTTPException(409, "Chưa quét Drive xong lần nào - chờ lượt quét đầu tiên xong rồi mới Hoàn tất.")
    return library.complete_first_run()


@app.post("/api/pages/save-all")
def pages_save_all(body: dict[str, Any] = Body(...)):
    return {"ok": True, "saved": library.save_page_configs(list(body.get("pages") or []))}


@app.post("/api/pages/delete")
def pages_delete(body: dict[str, Any] = Body(...)):
    gone = library.delete_pages([str(x) for x in (body.get("folders") or [])])
    return {"ok": True, "deleted": gone}


@app.post("/api/pages/restore")
def pages_restore(body: dict[str, Any] = Body(...)):
    if not library.restore_page(str(body.get("folder", ""))):
        raise HTTPException(404, "Page không nằm trong danh sách đã xóa.")
    return {"ok": True}


# ---------------- ghép clip (Drive) + link (nhập trong tool) ----------------
@app.get("/api/match/context")
def match_context():
    t = match_service.today_vn()
    pages = [{"drive_folder": p["drive_folder"], "page_name": p["page_name"], "enabled": p.get("enabled", True)}
             for p in cfg.load_pages()]
    return {"today": t.strftime("%Y-%m-%d"), "pages": pages}


@app.post("/api/match")
def match(body: dict[str, Any] = Body(...)):
    try:
        y, m, d = (int(x) for x in str(body.get("date", "")).split("-"))
    except ValueError:
        raise HTTPException(400, "Ngày không hợp lệ.")
    return match_service.match_one_page(str(body.get("drive_folder", "")), d, m)


# ---------------- Nhập link Shopee (thay file txt trên Drive) ----------------
@app.get("/api/links")
def links_list(day: str = ""):
    day = day or match_service.today_vn().strftime("%Y-%m-%d")
    try:
        return links.list_for_day(day)
    except ValueError:
        raise HTTPException(400, "Ngày không hợp lệ.")


@app.post("/api/links")
def links_save(body: dict[str, Any] = Body(...)):
    cap = body.get("caption")
    r = links.save(str(body.get("page_folder", "")), str(body.get("code", "")).strip(),
                   str(body.get("text") or body.get("url") or ""), None if cap is None else str(cap))
    if not r["ok"]:
        raise HTTPException(400, r["message"])
    return r


@app.post("/api/links/draft")
def links_draft(body: dict[str, Any] = Body(...)):
    r = links.draft(str(body.get("page_folder", "")), str(body.get("code", "")).strip(), str(body.get("text") or ""))
    if not r.get("caption_main") and not r["ok"]:
        raise HTTPException(400, r["message"])
    return r


@app.post("/api/links/delete")
def links_delete(body: dict[str, Any] = Body(...)):
    r = links.delete_post(str(body.get("page_folder", "")), str(body.get("code", "")))   # hủy bài + lịch + link
    if not r["ok"]:
        raise HTTPException(400, r["message"])
    return r


# ---------------- Phase 3: gói Botcake ----------------
def _pc(body: dict[str, Any]) -> tuple[str, str]:
    return str(body.get("page", "")), str(body.get("code", ""))


# ---- server hỗ trợ trong app: nhận log + phát bản cập nhật (chỉ từ chính máy này) ----
def _local_only(request: Request) -> None:
    if (request.client.host if request.client else "") not in ("127.0.0.1", "::1", "localhost", "testclient"):
        raise HTTPException(403, "Chỉ nhận từ máy này.")


@app.post("/support/logs")
async def support_logs(request: Request):
    _local_only(request)
    if request.headers.get(support_server.CHECK_HEADER) == "1":   # kiểm chứng URL lúc khởi động: không lưu gì
        return {"receipt": "CHECK-OK"}
    code, body = support_server.save_log(await request.body(), {k.lower(): v for k, v in request.headers.items()})
    if code != 200:
        raise HTTPException(code, body["error"])
    log.info("SUPPORT_LOG_RECEIVED %s", body["receipt"])
    return body


@app.get("/support/releases/{name}")
def support_release(name: str, request: Request):
    _local_only(request)
    f = support_server.release_file(name)
    if not f:
        raise HTTPException(404, "Chưa có bản phát hành." if name == "manifest.json" else "Không có file này.")
    return FileResponse(f, media_type="application/json" if f.suffix == ".json" else "application/zip",
                        headers={"Cache-Control": "no-store"})


# ---- key Botcake Public API theo từng Page (header access-token) ----
def _page_id_of(folder: str) -> str:
    p = next((x for x in cfg.load_pages() if x["drive_folder"] == folder), None)
    if not p:
        raise HTTPException(404, "Không có Page này.")
    return str(p.get("page_id") or "")


@app.post("/api/botcake/key")
def botcake_key_save(body: dict[str, Any] = Body(...)):
    r = botcake_api.save_key(_page_id_of(str(body.get("page_folder", ""))), str(body.get("token") or ""))
    if not r["ok"]:
        raise HTTPException(400, r["message"])
    return r


@app.post("/api/botcake/key/check")
def botcake_key_check(body: dict[str, Any] = Body(...)):
    pid = _page_id_of(str(body.get("page_folder", "")))
    if not botcake_api.key_for(pid):
        raise HTTPException(400, "Page chưa có key Botcake.")
    return botcake_api.check_key(pid)


@app.post("/api/botcake/key/delete")
def botcake_key_delete(body: dict[str, Any] = Body(...)):
    r = botcake_api.delete_key(_page_id_of(str(body.get("page_folder", ""))))
    if not r["ok"]:
        raise HTTPException(400, r["message"])
    return r


@app.post("/api/botcake/user-token")
def botcake_user_token_save(body: dict[str, Any] = Body(...)):
    r = botcake_api.save_user_token(_page_id_of(str(body.get("page_folder", ""))), str(body.get("token") or ""))
    if not r["ok"]:
        raise HTTPException(400, r["message"])
    return r


@app.post("/api/botcake/user-token/check")
def botcake_user_token_check(body: dict[str, Any] = Body(...)):
    pid = _page_id_of(str(body.get("page_folder", "")))
    if not botcake_api.user_token_for(pid):
        raise HTTPException(400, "Page chưa có User token Botcake.")
    return botcake_api.check_user_token(pid)


@app.post("/api/botcake/user-token/delete")
def botcake_user_token_delete(body: dict[str, Any] = Body(...)):
    r = botcake_api.delete_user_token(_page_id_of(str(body.get("page_folder", ""))))
    if not r["ok"]:
        raise HTTPException(400, r["message"])
    return r


@app.post("/api/botcake/export")
def botcake_export(body: dict[str, Any] = Body(...)):
    r = content.export_pack(*_pc(body))
    if not r["ok"]:
        raise HTTPException(400, r["message"])
    return r


@app.post("/api/botcake/manual")
def botcake_manual(body: dict[str, Any] = Body(...)):
    r = content.mark_manual(*_pc(body))
    if not r["ok"]:
        raise HTTPException(400, r["message"])
    return r


@app.post("/api/botcake/push")
def botcake_push_one(body: dict[str, Any] = Body(...)):
    """Đẩy tay 1 bài ĐÃ ĐĂNG THẬT lên Botcake (tạo flow + keyword + bật). Lỗi -> 400 kèm mã lỗi."""
    folder, code = _pc(body)
    if not db.posted_job_for(folder, code):
        raise HTTPException(400, "Chỉ đẩy Botcake cho bài đã đăng thật (có post_id).")
    if botcake_push.is_running(folder, code):
        raise HTTPException(409, "Bài này đang tự đẩy Botcake - chờ vài giây, không cần bấm.")
    r = botcake_push.push(folder, code)
    if not r["ok"]:
        raise HTTPException(400, r["message"])
    return r


def _browser_via(body_or_q: dict[str, Any]) -> dict[str, Any]:
    from . import browser_post
    page = next((p for p in cfg.load_pages() if p["drive_folder"] == str(body_or_q.get("page", ""))), None)
    if not page:
        raise HTTPException(404, "Không tìm thấy Page.")
    via = browser_post.via_for_page(page)
    if not via:
        raise HTTPException(400, "Page chưa thuộc via nào - đổi token qua via trong Cài đặt trước.")
    return via


@app.post("/api/browser/login")
def browser_login(body: dict[str, Any] = Body(...)):
    """Mở Facebook bằng hồ sơ trình duyệt riêng của via - chủ shop tự đăng nhập (tool không gõ / lưu mật khẩu)."""
    from . import browser_post
    via = _browser_via(body)
    return {**browser_post.open_login(via["id"]), "via": via["name"]}


@app.post("/api/browser/login/done")
def browser_login_done(body: dict[str, Any] = Body(...)):
    """Chủ shop bấm "Đã đăng nhập xong": lưu phiên vào hồ sơ của via rồi đóng cửa sổ."""
    from . import browser_post
    via = _browser_via(body)
    return {**browser_post.finish_login(via["id"]), "via": via["name"]}


@app.post("/api/browser/cookie")
def browser_cookie(body: dict[str, Any] = Body(...)):
    """Đăng nhập Facebook cho via bằng cookie chủ shop dán vào: nạp vào hồ sơ trình duyệt riêng của via rồi kiểm tra.
    Cookie không lưu ở đâu khác, không ghi log, không trả lại."""
    from . import browser_post
    via = _browser_via(body)
    page = next(p for p in cfg.load_pages() if p["drive_folder"] == str(body.get("page", "")))
    r = browser_post.login_cookie(via["id"], page, str(body.get("cookie") or ""))
    return {"ok": r["ok"], "code": r["code"], "message": r["message"], "via": via["name"]}


@app.get("/api/browser/status")
def browser_status(page: str = ""):
    from . import browser_post
    via = _browser_via({"page": page})
    return {**browser_post.login_status(via["id"]), "via": via["name"]}


@app.post("/api/browser/check")
def browser_check(body: dict[str, Any] = Body(...)):
    """Kiểm lại phiên đăng nhập Facebook của via. online=false: chỉ đọc cookie trong hồ sơ (lúc mở Cài đặt Page);
    online=true (nút Kiểm tra lại): mở facebook.com bằng hồ sơ của via, chỉ đọc trang."""
    from . import browser_post
    via = _browser_via(body)
    return {**browser_post.check_session(via["id"], online=bool(body.get("online"))), "via": via["name"]}


def _page_of(folder: str) -> dict[str, Any]:
    page = next((p for p in cfg.load_pages() if p["drive_folder"] == folder), None)
    if not page:
        raise HTTPException(404, "Không tìm thấy Page.")
    return page


@app.get("/api/browser/template")
def browser_template(page: str = ""):
    from . import browser_tpl
    _page_of(page)
    return browser_tpl.record_status(page)


@app.post("/api/browser/template/record")
def browser_template_record(body: dict[str, Any] = Body(...)):
    """Mở khung đăng Reel của Page bằng hồ sơ của via, chủ shop tự thao tác mẫu 1 lần, tool ghi lại các bước."""
    from . import browser_tpl
    page = _page_of(str(body.get("page") or ""))
    via = _browser_via(body)
    return browser_tpl.start_record(page["drive_folder"], page, via["id"])


@app.post("/api/browser/template/save")
def browser_template_save(body: dict[str, Any] = Body(...)):
    """Lưu mẫu thao tác và đóng cửa sổ. Page chuyển sang đăng theo mẫu, bật Dừng ở bước caption (mặc định)."""
    from . import browser_tpl
    folder = str(body.get("page") or "")
    _page_of(folder)
    r = browser_tpl.stop_record(folder, save_it=True)
    if r.get("ok") and r.get("template", {}).get("has"):
        pages = cfg.load_pages()
        for p in pages:
            if p["drive_folder"] == folder:
                p["browser_mode"] = "template"
                p.setdefault("browser_stop_caption", True)
        cfg.save_pages(pages)
    return r


@app.post("/api/browser/template/cancel")
def browser_template_cancel(body: dict[str, Any] = Body(...)):
    from . import browser_tpl
    return browser_tpl.stop_record(str(body.get("page") or ""), save_it=False)


@app.post("/api/browser/template/delete")
def browser_template_delete(body: dict[str, Any] = Body(...)):
    from . import browser_tpl
    folder = str(body.get("page") or "")
    _page_of(folder)
    if body.get("shared"):
        browser_tpl.delete(browser_tpl.SHARED)
        log.info("BROWSER_SHARED_TPL_DELETED")
    else:
        browser_tpl.delete(folder)
        log.info("BROWSER_TPL_DELETED page=%s", folder)
    return {"ok": True, **browser_tpl.record_status(folder)}


@app.get("/api/browser/waiting")
def browser_waiting():
    """Bài đang dừng ở bước caption chờ chủ shop thao tác tiếp trên cửa sổ Facebook."""
    from . import browser_post
    return {"items": browser_post.waiting_list()}


@app.post("/api/browser/waiting")
def browser_waiting_answer(body: dict[str, Any] = Body(...)):
    """Tiếp: tool bấm Tiếp + Đăng. Hủy: dừng bài đó (không đăng, kể cả qua API)."""
    from . import browser_post
    action = "next" if body.get("action") == "next" else "cancel"
    return browser_post.answer_wait(str(body.get("job") or ""), action)


@app.post("/api/browser/logout")
def browser_logout(body: dict[str, Any] = Body(...)):
    """Đăng xuất via khỏi hồ sơ trình duyệt của tool (xóa cookie Facebook trong hồ sơ trên máy này)."""
    from . import browser_post
    via = _browser_via(body)
    return {**browser_post.logout(via["id"]), "via": via["name"]}


@app.post("/api/cart-comment/retry")
def cart_comment_retry(body: dict[str, Any] = Body(...)):
    from . import cart_comment
    job = db.get_job(str(body.get("id", "")))
    if not job:
        raise HTTPException(404, "Không tìm thấy bài.")
    r = cart_comment.retry(job)
    if not r["ok"]:
        raise HTTPException(400, r["message"])
    return r


@app.post("/api/comment-reply/check")
def comment_reply_check(body: dict[str, Any] = Body(...)):
    """Kiểm tra token Page có đủ quyền đọc / rep / nhắn riêng bình luận (không trả token)."""
    from . import comment_reply
    return comment_reply.check_page(str(body.get("page", "")))


@app.get("/api/botcake/file")
def botcake_file(page: str, code: str):
    row = db.get_pack(page, code)
    if not row or not row.get("file_path") or not Path(row["file_path"]).exists():
        raise HTTPException(404, "Chưa có file gói - bấm Tạo gói Botcake.")
    p = Path(row["file_path"]).resolve()
    if botcake.EXPORT_DIR.resolve() not in p.parents:
        raise HTTPException(400, "Đường dẫn file không hợp lệ.")
    return FileResponse(p, filename=p.name,
                        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


# ---------------- Phase 4: đăng Reel (Publisher) ----------------
@app.post("/api/jobs/enqueue")
def jobs_enqueue(body: dict[str, Any] = Body(...)):
    folder, code = _pc(body)
    page = next((p for p in cfg.load_pages() if p["drive_folder"] == folder), None)
    row = match_service.LAST_READY.get((folder, code))
    if not page or not row:
        raise HTTPException(400, "Không thấy bài sẵn sàng này - bấm Ghép clip - link lại rồi thử.")
    r = publisher.enqueue(page, row)
    if not r["ok"]:
        raise HTTPException(400, r["message"])
    return r


@app.get("/api/jobs")
def jobs_list():
    return publisher.view()


@app.post("/api/jobs/action")
def jobs_action(body: dict[str, Any] = Body(...)):
    r = publisher.job_action(str(body.get("id", "")), str(body.get("action", "")))
    if not r["ok"]:
        raise HTTPException(400, r["message"])
    return r


@app.post("/api/history/delete")
def history_delete(body: dict[str, Any] = Body(...)):
    r = publisher.delete_job(str(body.get("id", "")))
    if not r["ok"]:
        raise HTTPException(400, r["message"])
    return r


@app.post("/api/history/delete-filtered")
def history_delete_filtered(body: dict[str, Any] = Body(...)):
    return report.delete_filtered(day_from=str(body.get("day_from", "")), day_to=str(body.get("day_to", "")),
                                  page=str(body.get("page", "")), status=str(body.get("status", "")),
                                  posted=bool(body.get("posted", True)), unposted=bool(body.get("unposted", True)))


@app.post("/api/history/repost")
def history_repost(body: dict[str, Any] = Body(...)):
    r = publisher.repost_job(str(body.get("id", "")))
    if not r["ok"]:
        raise HTTPException(400, r["message"])
    return r


@app.post("/api/publisher/stop")
def publisher_stop(body: dict[str, Any] = Body(...)):
    publisher.set_stopped(bool(body.get("stopped")))
    return {"ok": True, "stopped": publisher.is_stopped()}


@app.post("/api/app/quit")
def app_quit(body: dict[str, Any] = Body(default={})):
    """Cửa sổ desktop đóng / bấm Thoát ở khay: tắt server sạch sẽ (lần mở sau không coi là tắt đột ngột).
    Đang có bài đang đăng thì hỏi lại trước (force=true mới tắt); bài dở sẽ được khôi phục khi mở lại."""
    n = int(db._q("SELECT COUNT(*) AS n FROM post_jobs WHERE status='POSTING'")[0]["n"])
    if n and not body.get("force"):
        raise HTTPException(409, f"Đang có {n} bài đang đăng.")
    log.info("APP_QUIT từ cửa sổ desktop posting=%s", n)

    def _go() -> None:
        time.sleep(0.4)
        try:
            recovery.mark_clean_shutdown()
        finally:
            os._exit(0)
    threading.Thread(target=_go, name="app-quit", daemon=True).start()
    return {"ok": True}


@app.post("/api/dry-run")
def set_dry_run(body: dict[str, Any] = Body(...)):
    """Chỉ chủ shop tắt được DRY_RUN: phải gõ đúng câu xác nhận (mục 8)."""
    enabled = bool(body.get("enabled"))
    if not enabled and str(body.get("confirm", "")).strip().upper() != "DANG THAT":
        raise HTTPException(400, "Gõ đúng DANG THAT để tắt DRY_RUN.")
    cfg.update_settings({"dry_run": enabled})
    log.warning("DRY_RUN_%s", "ON" if enabled else "OFF")
    return {"ok": True, "dry_run": enabled}


# ---------------- Phase 5: lịch ngày, sức khỏe, báo cáo, sao lưu, khôi phục ----------------
def _upd_brief() -> dict[str, Any]:
    i = updater.cached_info() or {}
    return {"has_update": bool(i.get("has_update")), "latest": i.get("latest"), "banner": updater.banner()}


# ---------------- Phase 6: Gửi Log + Cập nhật (mục 13) ----------------
@app.post("/api/logsend")
def logsend_post(body: dict[str, Any] = Body(default={})):
    r = logsend.send(build_new=not body.get("retry"))
    if r.get("busy"):
        raise HTTPException(409, r["message"])
    return r


@app.get("/api/logsend")
def logsend_get():
    return {"last": logsend.last(), "url_set": bool(str(cfg.load_settings().get("log_upload_url") or "").strip()),
            "auto": bool(cfg.load_settings().get("auto_send_log_on_error"))}


@app.get("/api/logsend/download")
def logsend_download():
    p = logsend.pack_path()
    if not p:
        b = logsend.build_pack("tải về máy")
        if not b["ok"]:
            raise HTTPException(500, b["message"])
        p = logsend.pack_path(b["file"])
    return FileResponse(p, media_type="application/zip", filename=p.name)


@app.get("/huong-dan-cai-dat")
def install_guide():
    f = cfg.ROOT / "HUONG_DAN_CAI_DAT.md"
    return Response(f.read_text(encoding="utf-8") if f.exists() else "Chưa có file hướng dẫn.",
                    media_type="text/plain; charset=utf-8")


@app.get("/api/update")
def update_get():
    return updater.status()


@app.post("/api/update/check")
def update_check():
    return updater.check()


@app.post("/api/update/install")
def update_install():
    r = updater.install()
    if r.get("ok"):
        updater.restart_soon()
    return r


@app.post("/api/restart")
def restart_app():
    """Mở lại app để nạp code mới. Không mở lại khi đang có bài đăng dở."""
    n = db._q("SELECT COUNT(*) AS n FROM post_jobs WHERE status='POSTING'")[0]["n"]
    if n:
        raise HTTPException(409, f"Đang có {n} bài đang đăng, chờ đăng xong rồi bấm lại.")
    log.info("APP_RESTART reason=code_stale")
    updater.restart_soon()
    return {"ok": True}


@app.post("/api/update/dismiss")
def update_dismiss():
    updater.dismiss_banner()
    return {"ok": True}


@app.get("/api/plan")
def plan_get(day: str = ""):
    day = day or match_service.today_vn().strftime("%Y-%m-%d")
    return {"day": day, "locked": scheduler.locked_reason(), "rows": scheduler.plan_view(day)}


@app.post("/api/scheduler/run")
def scheduler_run():
    scheduler.scheduler.wake()
    return {"ok": True, "locked": scheduler.locked_reason()}


@app.get("/api/report")
def report_get(day: str = ""):
    return report.daily(day or match_service.today_vn().strftime("%Y-%m-%d"))


@app.post("/api/schedule/time")
def schedule_time(body: dict[str, Any] = Body(...)):
    from datetime import datetime as _dt
    try:
        when = _dt.strptime(str(body.get("at") or "").replace("T", " ")[:16], "%Y-%m-%d %H:%M")
    except ValueError:
        raise HTTPException(400, "Giờ hẹn phải dạng ngày + giờ, vd 2026-12-09 15:30.")
    r = scheduler.set_time(str(body.get("page_folder") or ""), str(body.get("code") or ""), when)
    if not r["ok"]:
        raise HTTPException(400, r["message"])
    return r


@app.post("/api/schedule/post-now")
def schedule_post_now(body: dict[str, Any] = Body(...)):
    r = scheduler.post_now(str(body.get("page_folder") or ""), str(body.get("code") or ""))
    if not r["ok"]:
        raise HTTPException(400, r["message"])
    return r


@app.post("/api/plan/retry")
def plan_retry(body: dict[str, Any] = Body(...)):
    r = scheduler.retry_slot(str(body.get("day") or ""), str(body.get("page_folder") or ""), int(body.get("session") or 0))
    if not r["ok"]:
        raise HTTPException(400, r["message"])
    threading.Thread(target=scheduler.tick, daemon=True).start()
    return r


@app.get("/api/history/stamp")
def history_stamp(day: str = ""):
    return {"stamp": report.stamp(day or match_service.today_vn().strftime("%Y-%m-%d"))}


@app.get("/api/history")
def history_get(day_from: str = "", day_to: str = "", page: str = "", status: str = "", posted: int = 1,
                unposted: int = 1, page_no: int = 1):
    return report.history(day_from=day_from, day_to=day_to, page=page, status=status, posted=bool(posted),
                          unposted=bool(unposted), page_no=page_no)


@app.get("/api/posted")
def posted_get(day: str = "", page: str = ""):
    return report.posted(day=day, page=page)


@app.get("/api/recovery")
def recovery_get():
    return {"banner": recovery.banner()}


@app.post("/api/recovery/dismiss")
def recovery_dismiss():
    recovery.dismiss_banner()
    return {"ok": True}


EDITABLE_SETTINGS = {"graph_version", "drive_remote", "drive_path", "scan_interval_min",
                     "ai_label_param",
                     "time_windows", "auto_send_log_on_error"}


@app.get("/api/settings")
def get_settings():
    s = cfg.load_settings()
    return {k: s.get(k) for k in sorted(EDITABLE_SETTINGS | {"dry_run", "skip_folders", "botcake_mode"})}


@app.post("/api/settings")
def post_settings(body: dict[str, Any] = Body(...)):
    changes = {k: v for k, v in body.items() if k in EDITABLE_SETTINGS}
    if "scan_interval_min" in changes:
        v = int(changes["scan_interval_min"])
        if not 2 <= v <= 5:
            raise HTTPException(400, "Chu kỳ quét phải từ 2 đến 5 phút.")
        changes["scan_interval_min"] = v
    if "time_windows" in changes:
        tw = changes["time_windows"] or {}
        for k in ("morning", "evening"):
            if not re.fullmatch(r"\d{1,2}:\d\d-\d{1,2}:\d\d", str(tw.get(k, ""))):
                raise HTTPException(400, "Khung giờ phải dạng 07:30-10:00.")
        changes["time_windows"] = {"morning": tw["morning"], "evening": tw["evening"]}
    if "auto_send_log_on_error" in changes:
        changes["auto_send_log_on_error"] = bool(changes["auto_send_log_on_error"])
    if "ai_label_param" in changes:
        changes["ai_label_param"] = bool(changes["ai_label_param"])
    cfg.update_settings(changes)
    log.info("SETTINGS_UPDATED keys=%s", sorted(changes))
    return {"ok": True}


@app.on_event("shutdown")
def _on_shutdown():
    recovery.mark_clean_shutdown()


def _port_in_use(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def _install_crash_hooks() -> None:
    """Lỗi nghiêm trọng (sập luồng nền) -> ghi log; chỉ tự gửi log nếu chủ shop bật ô tự gửi (mặc định TẮT)."""
    import sys

    def _thread_hook(a):
        log.critical("THREAD_CRASH %s: %s", getattr(a.thread, "name", "?"), a.exc_value)
        logsend.maybe_auto_send(f"luồng {getattr(a.thread, 'name', '?')} bị sập")

    def _hook(et, ev, tb):
        log.critical("APP_CRASH %s: %s", et.__name__, ev)
        logsend.maybe_auto_send("app bị sập")
        sys.__excepthook__(et, ev, tb)
    threading.excepthook = _thread_hook
    sys.excepthook = _hook


def run() -> None:
    port = int(cfg.load_settings()["port"])
    url = f"http://127.0.0.1:{port}"
    if _port_in_use(port):
        # Chạy 1 bản duy nhất (mục 15.2)
        print("App đang chạy - mở giao diện của bản đang chạy.")
        if not os.environ.get("RAP_NO_BROWSER"):  # chạy trong cửa sổ desktop: không mở tab trình duyệt
            webbrowser.open(url)
        return
    log.info("APP_START v%s %s boot=%s", updater.VERSION, url, bool(os.environ.get("RAP_BOOT")))
    _install_crash_hooks()
    try:
        support_server.verify_when_up(port)   # kiểm chứng lại mỗi lần mở: GET manifest 200 + hợp lệ / POST log 200 + biên nhận;
                                              # không đạt -> để trống (chỉ ghi config khi kết quả khác trước)
    except Exception as e:  # noqa: BLE001 - không chặn app mở
        log.warning("SUPPORT_URLS_FAIL %s", type(e).__name__)
    rep_ = recovery.startup()  # Luồng 7: khôi phục TRƯỚC khi lịch / đăng chạy (xóa luôn file tạm cũ)
    atexit.register(recovery.mark_clean_shutdown)
    if not db.first_run_completed():
        log.info("FIRST_RUN_MODE scheduler_locked=true history=%s", db.history_count())
    library.auto_mark_cutoff()  # dùng ngay dữ liệu quét lần trước; lượt quét mới sẽ bổ sung
    log.info("RECOVERY_DONE unclean=%s kept=%s resumed=%s manual=%s", rep_["unclean"], rep_["kept"],
             rep_["resumed"], rep_["manual"])
    health.monitor.start_background()  # nhịp tim 1 phút, sức khỏe + sao lưu + dọn dẹp 5 phút
    scanner.start_background()  # quét khi mở app + mỗi scan_interval_min phút
    publisher.publisher.start_background()  # 1 luồng đăng duy nhất
    scheduler.scheduler.start_background()  # lịch ngày: lập kế hoạch, ghép, tạo bài đúng giờ
    from . import comment_reply
    comment_reply.watcher.start_background()  # tự rep + nhắn riêng comment Reel 7 ngày (Page bật công tắc)
    updater.confirm_started()  # bản mới vừa cài đã chạy được -> báo "Đã cập nhật lên vX"
    updater.check_on_start()  # chỉ hỏi server có bản mới không, không tự cài
    if not os.environ.get("RAP_NO_BROWSER"):
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    run()
