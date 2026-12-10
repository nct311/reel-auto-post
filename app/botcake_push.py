"""Tự đẩy câu trả lời + keyword của 1 bài lên Botcake của đúng Page (10/12/2026).

Sau khi Reel có post_id, 3 bước theo tài liệu OpenAPI (xem botcake_api.py):
  1. create_flow        -> flow_id   (201)
  2. create_keyword     -> keyword_id (201, keyword tạo ra đang tắt)
  3. set_keyword_status -> bật keyword
Tiến độ lưu từng bước vào botcake_packs (flow_id, keyword_id) để chạy lại không tạo trùng flow/keyword.
Lỗi bước nào: log BOTCAKE_PUSH_FAIL rõ Page + bước + mã lỗi, bài giữ "Chờ điền Botcake", không đánh dấu Đã điền.
"""
from __future__ import annotations

import json
import re
import unicodedata
from typing import Any

from . import botcake as bc
from . import botcake_api as api
from . import config as cfg
from . import db
from .logs import log

TEXT_MAX = 640          # tài liệu: text tối đa 640 ký tự khi có nút
NAME_MAX = 100          # tên flow
PHRASE_MAX = 100        # mỗi cụm từ khóa
BUTTON_TITLE = "Mua ngay"
MORE_NOTE = "Chị nhắn thêm để em gửi nốt link còn lại nha."


def _clean(s: str) -> str:
    """NFKC (chữ kiểu 𝐍𝐀𝐓𝐓𝐈 -> NATTI), bỏ emoji / ký hiệu, gộp khoảng trắng."""
    s = unicodedata.normalize("NFKC", s or "")
    s = "".join(ch for ch in s if unicodedata.category(ch)[0] not in ("S", "C") or ch in "\n")
    return re.sub(r"[ \t]+", " ", s).strip(" -:")


def _cut(s: str, n: int) -> str:
    if len(s) <= n:
        return s
    cut = s[:n].rsplit(" ", 1)[0]
    return cut if len(cut) >= n // 2 else s[:n]


def _sets(link: dict[str, Any]) -> list[dict[str, Any]]:
    try:
        sets = json.loads(link.get("sets_json") or "[]")
    except ValueError:
        sets = []
    out = []
    for st in sets if isinstance(sets, list) else []:
        links = [{"name": _clean(str(x.get("name") or "")), "url": str(x.get("url") or "").strip()}
                 for x in (st.get("links") or []) if str(x.get("url") or "").strip()]
        if links:
            out.append({"set_no": st.get("set_no"), "links": links})
    if not out and link.get("url"):
        out = [{"set_no": 1, "links": [{"name": "", "url": link["url"]}]}]
    return out


def build(page: dict[str, Any], code: str, link: dict[str, Any]) -> dict[str, Any]:
    """Nội dung gửi Botcake, chỉ từ link Set đã dán cho bài đó (không có link nào khác)."""
    product = _clean(link.get("product_name") or "") or "sản phẩm"
    sets = _sets(link)
    main_url = (link.get("url") or "").strip() or (sets[0]["links"][0]["url"] if sets else "")
    head = f"Dạ link {product} đây chị nhé:"
    multi = len(sets) > 1

    def lines(with_names: bool) -> list[str]:
        out = []
        for st in sets:
            if multi:
                out.append(f"Set {st['set_no']}:")
            for lk in st["links"]:
                out.append(f"- {lk['name']}: {lk['url']}" if with_names and lk["name"] else lk["url"])
        return out

    text = ""
    for with_names in (True, False):
        text = "\n".join([head, *lines(with_names)])
        if len(text) <= TEXT_MAX:
            break
    else:  # vẫn quá dài: giữ các dòng vừa đủ + nhắc xem bình luận (mỗi link vẫn nguyên 1 dòng)
        kept = [head]
        for ln in lines(False):
            if len("\n".join([*kept, ln, MORE_NOTE])) > TEXT_MAX:
                break
            kept.append(ln)
        text = "\n".join([*kept, MORE_NOTE])

    set_kw = next((lk["name"] for st in sets for lk in st["links"] if lk["name"]), "")
    phrases = []
    for ph in (product, set_kw):
        ph = _cut(ph.lower(), PHRASE_MAX)
        if ph and ph not in phrases and ph != "sản phẩm":
            phrases.append(ph)
    return {"name": _cut(f"{product} {code}", NAME_MAX), "text": text, "button_url": main_url,
            "phrases": phrases, "page_id": str(page.get("page_id") or "")}


def _page(folder: str) -> dict[str, Any] | None:
    return next((p for p in cfg.load_pages() if p.get("drive_folder") == folder), None)


def _ensure_row(folder: str, code: str) -> dict[str, Any]:
    row = db.get_pack(folder, code)
    if not row:
        db.upsert_pack_draft(folder, code, "", bc.PENDING, "", "{}", "[]")
        row = db.get_pack(folder, code) or {}
    return row


def _fail(folder: str, page: dict[str, Any], code: str, step: str, e: api.BotcakeError) -> dict[str, Any]:
    note = f"{step}: {e.code} - {e.message}"
    db.set_pack_status(folder, code, bc.PENDING, push_error=note[:500], push_at=db.now_iso())
    log.warning("BOTCAKE_PUSH_FAIL page=%s page_id=%s code=%s step=%s error_code=%s http=%s",
                page.get("page_name") or folder, page.get("page_id"), code, step, e.code, e.http_status)
    return {"ok": False, "status": bc.PENDING, "step": step, "error_code": e.code,
            "message": f"Botcake lỗi ở bước {step} (mã {e.code}) - bài vẫn Chờ điền Botcake. {e.message}"}


def push(folder: str, code: str) -> dict[str, Any]:
    """Đẩy 1 bài lên Botcake. Chạy lại an toàn: bước nào đã xong (có flow_id / keyword_id) thì bỏ qua."""
    page = _page(folder)
    if not page:
        return {"ok": False, "error_code": "PAGE_NOT_FOUND", "message": "Không tìm thấy Page."}
    pid = str(page.get("page_id") or "")
    token = api.key_for(pid)
    if not token:
        return {"ok": False, "error_code": "BOTCAKE_NO_KEY",
                "message": "Page chưa có key Botcake - dán key trong Cài đặt Page."}
    link = db.get_link(folder, code)
    if not link or not (link.get("url") or link.get("sets_json")):
        return {"ok": False, "error_code": "NO_LINK", "message": "Bài chưa có link Set - không có gì để đẩy."}
    row = _ensure_row(folder, code)
    if row.get("status") == bc.FILLED and row.get("keyword_id"):
        return {"ok": True, "status": bc.FILLED, "flow_id": row.get("flow_id"), "keyword_id": row.get("keyword_id"),
                "message": "Bài đã điền Botcake rồi."}
    c = build(page, code, link)
    if not c["phrases"] or not c["button_url"]:
        e = api.BotcakeError("NO_PHRASE_OR_LINK", "Thiếu tên sản phẩm hoặc link chính để tạo keyword.")
        return _fail(folder, page, code, "chuẩn bị", e)

    flow_id, keyword_id = row.get("flow_id") or "", row.get("keyword_id") or ""
    try:
        if not flow_id:
            flow_id = api.create_flow(pid, token, c["name"], c["text"], BUTTON_TITLE, c["button_url"])
            db.set_pack_status(folder, code, bc.PENDING, flow_id=flow_id)
            log.info("BOTCAKE_FLOW_CREATED page=%s code=%s flow_id=%s", page.get("page_name"), code, flow_id)
    except api.BotcakeError as e:
        return _fail(folder, page, code, "tạo flow", e)
    try:
        if not keyword_id:
            keyword_id = api.create_keyword(pid, token, c["phrases"], flow_id)
            db.set_pack_status(folder, code, bc.PENDING, keyword_id=keyword_id)
            log.info("BOTCAKE_KEYWORD_CREATED page=%s code=%s keyword_id=%s", page.get("page_name"), code, keyword_id)
    except api.BotcakeError as e:
        return _fail(folder, page, code, "tạo keyword", e)
    try:
        api.set_keyword_active(pid, token, keyword_id, True)
    except api.BotcakeError as e:
        return _fail(folder, page, code, "bật keyword", e)

    db.set_pack_status(folder, code, bc.FILLED, push_error=None, filled_at=db.now_iso(), push_at=db.now_iso(),
                       exported_hash=row.get("draft_hash") or "", flow_name=c["name"],
                       keyword_phrases=", ".join(c["phrases"]))
    log.info("BOTCAKE_PUSH_OK page=%s page_id=%s code=%s flow_id=%s keyword_id=%s phrases=%s",
             page.get("page_name"), pid, code, flow_id, keyword_id, len(c["phrases"]))
    return {"ok": True, "status": bc.FILLED, "flow_id": flow_id, "keyword_id": keyword_id, "phrases": c["phrases"],
            "message": f"Đã điền Botcake: flow {flow_id}, keyword {keyword_id} đang bật "
                       f"(từ khóa: {', '.join(c['phrases'])})."}


def auto_enabled(page: dict[str, Any]) -> bool:
    """Tự đẩy Botcake mặc định BẬT (11/12/2026); chỉ tắt khi chủ shop bỏ tick 'Tự đẩy' hoặc tắt Botcake của Page."""
    return page.get("botcake_enabled", True) is not False and page.get("botcake_auto", True) is not False


def auto_after_post(job: dict[str, Any], s: dict[str, Any]) -> None:
    """Gọi ngay sau khi Reel thật có post_id: tạo flow + keyword + bật keyword, không cần bấm tay.
    Kết quả (thành công / lỗi + mã) luôn ghi vào botcake_packs để Lịch sử hiện ra. Không bao giờ ném lỗi ra ngoài."""
    try:
        post_id = str(job.get("post_id") or "")
        if s.get("dry_run") or job.get("dry_run") or not post_id or post_id.startswith("video:"):
            return
        page = _page(job["page_folder"]) or {}
        if not auto_enabled(page):
            return
        r = push(job["page_folder"], job["code"])
        if not r["ok"] and r.get("error_code") in ("BOTCAKE_NO_KEY", "NO_LINK", "PAGE_NOT_FOUND"):
            _ensure_row(job["page_folder"], job["code"])   # lỗi trước khi gọi API: vẫn ghi lại để Lịch sử báo rõ
            db.set_pack_status(job["page_folder"], job["code"], bc.PENDING, push_at=db.now_iso(),
                               push_error=f"{r['error_code']} - {r['message']}"[:500])
            log.warning("BOTCAKE_PUSH_FAIL page=%s page_id=%s code=%s step=chuẩn bị error_code=%s http=-",
                        page.get("page_name") or job["page_folder"], page.get("page_id"), job["code"], r["error_code"])
        log.info("BOTCAKE_AUTO job=%s page=%s code=%s ok=%s %s", job.get("id"), page.get("page_name"),
                 job["code"], r["ok"], r.get("error_code") or "")
    except Exception as e:  # Botcake lỗi không được làm hỏng bài đã đăng
        log.warning("BOTCAKE_AUTO_ERROR job=%s %s", job.get("id"), type(e).__name__)


def status_for(folder: str, code: str) -> dict[str, Any]:
    row = db.get_pack(folder, code) or {}
    st = row.get("status") or bc.PENDING
    err = row.get("push_error") or ""
    out = {"status": st, "label": bc.STATUS_LABEL.get(st, st), "error": err,
           "flow_id": row.get("flow_id") or "", "keyword_id": row.get("keyword_id") or "",
           "flow_name": row.get("flow_name") or "", "phrases": row.get("keyword_phrases") or "",
           "push_at": row.get("push_at") or ""}
    # dòng thông báo cho Lịch sử: không bao giờ im lặng
    if st == bc.FILLED:
        out["result"], out["text"] = "ok", (f"Đã đẩy Botcake thành công · flow \"{out['flow_name'] or out['flow_id']}\""
                                            f" · keyword \"{out['phrases'] or out['keyword_id']}\" đang bật")
    elif err:
        m = re.search(r"([A-Z][A-Z0-9_]{3,})", err)
        out["result"], out["text"] = "fail", f"Đẩy Botcake lỗi · mã {m.group(1) if m else '?'} · {err}"
    else:
        out["result"], out["text"] = "none", "Chưa đẩy Botcake"
    return out
