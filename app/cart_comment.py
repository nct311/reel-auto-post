"""Comment kích hoạt giỏ hàng (13/12/2026): ngay khi Reel có post_id, Page tự đăng 1 comment cấp 1 dưới Reel,
nội dung đúng Set link của bài (❤️ SET n: / 👉 tên: link) - để Facebook quét link trong comment của Page.

- Graph API: POST /{page_id}_{post_id}/comments, token Page (meta.post_comment, quyền pages_manage_engagement).
- Mỗi Reel chỉ 1 lần: khóa theo post_id (bảng state) + đánh dấu ĐANG GỬI trước khi gọi Meta. Khởi động lại / đăng
  lại / đối chiếu lại đều không đăng trùng. Nếu lần trước dừng giữa lúc gửi (không biết Meta đã nhận chưa) thì KHÔNG
  gửi lại, báo kiểm tra tay.
- Không phải trả lời comment khách, không nhắn riêng ai. Bộ trả lời comment bỏ qua comment này (theo comment_id).
- Giỏ hàng có hiện hay không do Facebook quyết định; Graph API không có trường đọc giỏ/thẻ sản phẩm của Reel,
  nên tool KHÔNG bao giờ báo "đã có giỏ" - chỉ báo đã đăng comment, chủ shop mở Reel bằng tài khoản khách để xem.
"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from . import config as cfg
from . import db
from . import meta_client as meta
from .logs import log

COMMENT_MAX = 8000
LABEL = "Comment link đầu tiên"
# Tài liệu Meta (Comment node, Updating): POST /{comment-id} chỉ sửa được attachment_*, is_hidden, message - KHÔNG có
# trường ghim comment. (is_pinned của Page Post là ghim BÀI, không phải comment.) -> tool không ghim, báo ghim tay.
NO_PIN = "API không ghim được comment (Graph API không có lệnh ghim comment) - cần ghim tay trên Facebook nếu muốn"
NOT_READY_TRIES, NOT_READY_WAIT = 5, 30
POSTED, SENDING, FAILED, NO_LINK, OFF = "POSTED", "SENDING", "FAILED", "NO_LINK", "OFF"


def _key(post_id: str) -> str:
    return f"cart_comment:{post_id}"


def get(post_id: str) -> dict[str, Any]:
    raw = db.get_state(_key(post_id)) if post_id else None
    try:
        return json.loads(raw) if raw else {}
    except ValueError:
        return {}


def _put(post_id: str, **st: Any) -> None:
    db.set_state(_key(post_id), json.dumps(st, ensure_ascii=False))


def own_comment_ids() -> set[str]:
    """comment_id các comment kích hoạt giỏ của Page - bộ trả lời comment bỏ qua những comment này."""
    out = set()
    for r in db._q("SELECT value FROM app_state WHERE key LIKE 'cart_comment:%'"):
        try:
            cid = str(json.loads(r["value"] or "{}").get("comment_id") or "")
        except ValueError:
            continue
        if cid:
            out.add(cid)
            out.add(cid.rsplit("_", 1)[-1])
    return out


def message(link: dict[str, Any]) -> list[str]:
    """Đúng Set link của bài: mỗi Set 1 khối, không câu mở đầu, không giá. Dài quá -> mỗi comment 1 Set."""
    from .comment_reply import set_blocks
    blocks = set_blocks(link)
    full = "\n".join(blocks)
    return [full] if len(full) <= COMMENT_MAX else blocks


def _now() -> str:
    return datetime.now(db.VN_TZ).strftime("%Y-%m-%d %H:%M:%S")


def post_after_reel(job: dict[str, Any], token: str, s: dict[str, Any], sleep: Any = None) -> dict[str, Any]:
    """Gọi ngay sau khi Reel có post_id đầy đủ {page_id}_{post_id}. Trả trạng thái đã lưu."""
    post_id = str(job.get("post_id") or "")
    if not meta.FULL_POST_ID.match(post_id):
        return {}
    old = get(post_id)
    if old.get("status") in (POSTED, SENDING):           # đã đăng / lần trước dừng giữa lúc gửi: không gửi lại
        return old
    link = db.get_link(job["page_folder"], job["code"]) or {}
    parts = message(link) if link else []
    if not parts or not any(parts):
        st = {"status": NO_LINK, "at": _now(), "message": "Bài chưa có link Set - không đăng comment kích hoạt giỏ."}
        _put(post_id, **st)
        return st
    version, timeout = s.get("graph_version", "v27.0"), int(s.get("command_timeout_sec", 120))
    sleep = sleep or (lambda sec: __import__("time").sleep(sec))
    ids: list[str] = []
    for i, part in enumerate(parts):
        for attempt in range(1, NOT_READY_TRIES + 1):
            _put(post_id, status=SENDING, at=_now(), job_id=job["id"], sent=len(ids), total=len(parts),
                 comment_id=ids[0] if ids else "")
            try:
                ids.append(meta.post_comment(post_id, token, version, part, timeout))
                break
            except meta.GraphError as e:
                if meta.object_not_ready(e) and attempt < NOT_READY_TRIES:
                    # Meta trả lỗi rõ ràng = chưa nhận comment -> gửi lại an toàn sau khi video xử lý xong
                    _put(post_id, status="WAIT", at=_now(), job_id=job["id"], sent=len(ids), total=len(parts),
                         comment_id=ids[0] if ids else "")
                    log.info("CART_COMMENT_NOT_READY job=%s try=%s/%s chờ %ss", job["id"], attempt, NOT_READY_TRIES,
                             NOT_READY_WAIT)
                    sleep(NOT_READY_WAIT)
                    continue
                code = f"{e.code}{'_' + str(e.meta_code) if e.meta_code is not None else ''}"
                st = {"status": FAILED, "at": _now(), "job_id": job["id"], "code": code, "message": e.message[:300],
                      "sent": len(ids), "total": len(parts), "comment_id": ids[0] if ids else ""}
                _put(post_id, **st)
                log.warning("CART_COMMENT_FAIL job=%s page=%s code=%s post=%s sent=%s/%s", job["id"],
                            job["page_folder"], code, post_id, len(ids), len(parts))
                return st
    st = {"status": POSTED, "at": _now(), "job_id": job["id"], "comment_id": ids[0], "ids": ids, "total": len(parts)}
    _put(post_id, **st)
    db.update_job(job["id"], comment_id=ids[0], comment_status="CART_POSTED")
    log.info("CART_COMMENT_POSTED job=%s page=%s code=%s post=%s comment=%s parts=%s", job["id"], job["page_folder"],
             job["code"], post_id, ids[0], len(parts))
    return st


def retry(job: dict[str, Any]) -> dict[str, Any]:
    """Nút Đăng lại comment kích hoạt giỏ (chỉ khi lỗi rõ ràng, chưa gửi phần nào)."""
    post_id = str(job.get("post_id") or "")
    st = get(post_id)
    if st.get("status") != FAILED or st.get("sent"):
        return {"ok": False, "message": "Chỉ đăng lại được khi lần trước lỗi và chưa gửi được phần nào."}
    db.set_state(_key(post_id), "")
    token = cfg.load_tokens().get(str(job.get("page_id") or ""))
    if not token:
        return {"ok": False, "message": "Page chưa có token."}
    r = post_after_reel(job, token, cfg.load_settings())
    return {"ok": r.get("status") == POSTED, "message": status_text(job)["text"]}


def status_text(job: dict[str, Any]) -> dict[str, Any]:
    post_id = str(job.get("post_id") or "")
    st = get(post_id)
    s = st.get("status")
    at = str(st.get("at") or "")
    when = f"{at[11:16]} {at[8:10]}/{at[5:7]}" if at else ""
    if s == POSTED:
        extra = f" ({st.get('total')} comment, mỗi comment 1 Set)" if int(st.get("total") or 1) > 1 else ""
        return {"state": "posted", "at": at,
                "text": f"{LABEL}: Đã đăng lúc {when}{extra} · {NO_PIN}. Giỏ hàng có hiện hay không do Facebook quyết "
                        "định - tool không đọc được giỏ qua API."}
    if s == FAILED:
        return {"state": "error", "code": st.get("code"), "can_retry": not st.get("sent"),
                "text": f"{LABEL}: Lỗi mã {st.get('code')} lúc {when} - {st.get('message', '')}"
                        + (f" (đã gửi {st.get('sent')}/{st.get('total')} phần)" if st.get("sent") else "")
                        + " · Chưa kích hoạt được giỏ hàng."}
    if s == SENDING:
        return {"state": "unsure", "text": f"{LABEL}: đang gửi lúc {when} thì tool dừng - chưa rõ Meta đã "
                                           "nhận chưa, tool không gửi lại để tránh trùng. Mở Reel kiểm tra."}
    if s == "WAIT":
        return {"state": "waiting", "text": f"{LABEL}: chờ Facebook xử lý xong video rồi đăng."}
    if s == NO_LINK:
        return {"state": "no_link", "text": f"{LABEL}: không đăng - bài chưa có link Set."}
    if post_id and meta.FULL_POST_ID.match(post_id):
        return {"state": "none", "text": f"{LABEL}: chưa đăng."}
    return {"state": "none", "text": ""}
