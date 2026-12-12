"""Tool tự trả lời bình luận của Reel vừa đăng (12/12/2026) - thay bước cấu hình tay trong Botcake.

Chỉ dùng Graph API theo tài liệu Meta, token Page:
- Đọc comment:        GET  /{post_id}/comments  (fields id, from, message, created_time, can_reply_privately)
- Rep công khai:      POST /{comment_id}/comments  message=câu mở đầu + đủ Set link (quyền pages_manage_engagement;
                      dài quá thì nhiều comment liên tiếp, mỗi comment 1 Set)
- Nhắn riêng 1 lần:   POST /{page_id}/messages  recipient={"comment_id": ...}      (quyền pages_messaging,
                      chỉ khi can_reply_privately = true, trong 7 ngày kể từ lúc comment - tài liệu Private Replies)
Theo dõi mỗi bài 7 ngày sau khi đăng, quét mỗi SCAN_SEC giây. Bỏ comment của chính Page; mỗi comment chỉ xử lý
1 lần (bảng comment_seen, khóa = comment_id). Bật / tắt theo từng Page (pages.yaml: comment_reply, mặc định tắt).
Botcake giữ nguyên phần từ khóa inbox - module này không đụng Botcake.
Token / App Secret không bao giờ ghi log.
"""
from __future__ import annotations

import json
import threading
import urllib.parse
from datetime import datetime, timedelta
from typing import Any

from . import botcake_push
from . import config as cfg
from . import db
from . import meta_client as meta
from .logs import log

WATCH_DAYS = 7
SCAN_SEC = 150                      # 2,5 phút
MSG_MAX = 2000                      # giới hạn 1 tin nhắn văn bản Messenger
PUBLIC_REPLY = botcake_push.COMMENT_REPLY
NEED = {"read": ("pages_read_engagement", "pages_read_user_content"),
        "reply": ("pages_manage_engagement",), "message": ("pages_messaging",)}
ALL_SCOPES = ("pages_read_engagement", "pages_read_user_content", "pages_manage_engagement", "pages_messaging")
WATCHING, ENDED, ERROR = "WATCHING", "ENDED", "ERROR"

_scan_lock = threading.Lock()


def _init() -> None:
    """Bảng comment_watch / comment_seen nằm trong SCHEMA của db.py (tạo khi mở DB)."""


def enabled(page: dict[str, Any] | None) -> bool:
    """Mặc định TẮT - chủ shop bật theo từng Page."""
    return bool(page) and page.get("comment_reply") is True


def _page(folder: str) -> dict[str, Any] | None:
    return next((p for p in cfg.load_pages() if p["drive_folder"] == folder), None)


def _now() -> datetime:
    return datetime.now(db.VN_TZ)


def _fmt(d: datetime) -> str:
    return d.strftime("%Y-%m-%d %H:%M:%S")


# ---------------- nội dung ----------------
def private_text(name: str, link: dict[str, Any]) -> str:
    """Tên khách, rồi đúng các Set link của bài (❤️ SET n: / 👉 tên: link) - không giá, không chữ thừa.
    Private reply chỉ được gửi 1 tin -> ghép các Set vào 1 tin, quá 2000 ký tự thì dừng ở Set/dòng cuối còn vừa."""
    lines = [name.strip()] if (name or "").strip() else []
    for card in botcake_push.message_cards(link):
        for ln in card.split("\n"):
            if len("\n".join([*lines, ln])) > MSG_MAX:
                return "\n".join(lines)
            lines.append(ln)
    return "\n".join(lines)


# ---------------- bắt đầu theo dõi ----------------
def start_watch(job: dict[str, Any], s: dict[str, Any]) -> None:
    """Gọi ngay khi Reel thật có post_id. Không bao giờ ném lỗi ra ngoài."""
    try:
        post_id = str(job.get("post_id") or "")
        if s.get("dry_run") or job.get("dry_run") or not post_id or post_id.startswith("video:"):
            return
        page = _page(job["page_folder"])
        if not enabled(page):
            return
        _init()
        full = meta.full_post_id(str(page.get("page_id") or job.get("page_id") or ""), post_id, job.get("video_id"))
        now = _now()
        db._q("INSERT OR IGNORE INTO comment_watch(job_id, page_folder, code, page_id, post_id, started_at, until, status) "
              "VALUES (?,?,?,?,?,?,?,?)", (job["id"], job["page_folder"], job["code"], str(page.get("page_id") or ""),
                                         full, _fmt(now), _fmt(now + timedelta(days=WATCH_DAYS)), WATCHING))
        log.info("COMMENT_WATCH_START job=%s page=%s code=%s post=%s until=%s", job["id"], page.get("page_name"),
                 job["code"], full, _fmt(now + timedelta(days=WATCH_DAYS)))
        missing = missing_scopes(page)
        if missing:
            _set_error(job["id"], "COMMENT_PERMISSION_MISSING", _perm_text(page, missing))
    except Exception as e:  # không làm hỏng bài đã đăng
        log.warning("COMMENT_WATCH_START_ERROR job=%s %s", job.get("id"), type(e).__name__)


# ---------------- quyền token ----------------
def _app_for_page(page_id: str) -> dict[str, str]:
    from . import auth
    via = next((v for v in auth.load_vias() if str(page_id) in (v.get("page_ids") or [])), None)
    return auth.load_via_apps().get(via["id"], {}) if via else {}


def missing_scopes(page: dict[str, Any]) -> list[str] | None:
    """Quyền còn thiếu của token Page (debug_token bằng App ID/Secret của via). None = không kiểm được
    (khi đó lỗi quyền sẽ báo theo lỗi thật của Meta lúc gọi)."""
    pid = str(page.get("page_id") or "")
    tok = cfg.load_tokens().get(pid)
    app = _app_for_page(pid)
    if not tok or not app.get("app_id") or not app.get("app_secret"):
        return None
    s = cfg.load_settings()
    try:
        st, body = meta.debug_token(tok, app["app_id"], app["app_secret"], s.get("graph_version", "v27.0"),
                                    int(s.get("http_timeout_sec", 30)))
    except Exception:
        return None
    if st != 200 or "data" not in body:
        return None
    scopes = set((body["data"] or {}).get("scopes") or [])
    return [x for x in ALL_SCOPES if x not in scopes]


def _perm_text(page: dict[str, Any], missing: list[str]) -> str:
    return (f"Token Page {page.get('page_name') or page.get('drive_folder')} thiếu quyền: {', '.join(missing)}. "
            "Cấp thêm quyền này khi lấy token (Cài đặt › đổi token via) rồi đổi token lại - chưa trả lời bình luận được.")


def check_page(folder: str) -> dict[str, Any]:
    """Nút / lúc bật công tắc: báo quyền thiếu ngay (không đợi có comment)."""
    page = _page(folder)
    if not page:
        return {"ok": False, "message": "Không tìm thấy Page."}
    if not cfg.load_tokens().get(str(page.get("page_id") or "")):
        return {"ok": False, "code": "NO_TOKEN", "message": f"Page {page.get('page_name')} chưa có token."}
    missing = missing_scopes(page)
    if missing is None:
        return {"ok": True, "checked": False, "message": "Chưa kiểm được quyền token (thiếu App ID/Secret của via) - "
                                                           "nếu thiếu quyền, Lịch sử sẽ báo đúng tên quyền khi Meta từ chối."}
    if missing:
        return {"ok": False, "code": "COMMENT_PERMISSION_MISSING", "missing": missing, "message": _perm_text(page, missing)}
    return {"ok": True, "checked": True, "message": "Token Page đủ quyền đọc, rep và nhắn riêng bình luận."}


# ---------------- gọi Graph ----------------
def _ver(s: dict[str, Any]) -> str:
    return meta.graph_version_at_least(s.get("graph_version", "v27.0"))


def list_comments(post_id: str, token: str, s: dict[str, Any], pages: int = 5) -> list[dict[str, Any]]:
    q = urllib.parse.urlencode({"filter": "toplevel", "limit": "100", "access_token": token,
                                "fields": "id,from{id,name},message,created_time,can_reply_privately"})
    url = f"{meta.GRAPH_HOST}/{_ver(s)}/{post_id}/comments?{q}"
    out: list[dict[str, Any]] = []
    for _ in range(pages):
        r = meta._request("GET", url, timeout=int(s.get("http_timeout_sec", 30)))
        out += r.get("data") or []
        url = ((r.get("paging") or {}).get("next")) or ""
        if not url:
            break
    return out


COMMENT_MAX = 8000   # giới hạn độ dài 1 comment Facebook (để dư cho chắc)


def set_blocks(link: dict[str, Any]) -> list[str]:
    """Mỗi Set 1 khối "❤️ SET n:" + mỗi sản phẩm 1 dòng "👉 tên: link" - đúng tên + link đã nhập, không giá."""
    out = []
    for i, st in enumerate(botcake_push._sets(link), start=1):
        lines = [f"❤️ SET {st['set_no'] or i}:"]
        lines += [f"👉 {lk['name']}: {lk['url']}" if lk["name"] else f"👉 {lk['url']}" for lk in st["links"]]
        out.append("\n".join(lines))
    return out


def public_parts(link: dict[str, Any], limit: int = COMMENT_MAX) -> list[str]:
    """Rep công khai (12/12/2026): câu mở đầu + đủ Set link. Dài quá giới hạn thì chia nhiều comment liên tiếp,
    mỗi comment 1 Set (comment đầu có câu mở đầu); 1 Set vẫn quá dài thì tách theo dòng - không cắt mất link."""
    blocks = set_blocks(link)
    full = "\n".join([PUBLIC_REPLY, *blocks])
    if len(full) <= limit:
        return [full]
    parts: list[str] = []
    for i, b in enumerate(blocks):
        text = f"{PUBLIC_REPLY}\n{b}" if i == 0 else b
        if len(text) <= limit:
            parts.append(text)
            continue
        cur: list[str] = []
        for ln in text.split("\n"):
            if cur and len("\n".join([*cur, ln])) > limit:
                parts.append("\n".join(cur))
                cur = []
            cur.append(ln)
        if cur:
            parts.append("\n".join(cur))
    return parts or [PUBLIC_REPLY]


def reply_public(comment_id: str, token: str, s: dict[str, Any], text: str = PUBLIC_REPLY) -> str:
    r = meta._post_form(f"{_ver(s)}/{comment_id}/comments", {"message": text, "access_token": token},
                        int(s.get("http_timeout_sec", 30)))
    return str(r.get("id") or "")


def send_private(page_id: str, comment_id: str, text: str, token: str, s: dict[str, Any]) -> str:
    body = json.dumps({"recipient": {"comment_id": comment_id}, "message": {"text": text}},
                      ensure_ascii=False).encode("utf-8")
    url = f"{meta.GRAPH_HOST}/{_ver(s)}/{page_id}/messages?{urllib.parse.urlencode({'access_token': token})}"
    r = meta._request("POST", url, data=body, headers={"Content-Type": "application/json"},
                      timeout=int(s.get("http_timeout_sec", 30)))
    return str(r.get("message_id") or "")


def _is_perm(e: meta.GraphError) -> bool:
    return e.code == "META_PERMISSION" or e.meta_code in (10, 200, 230, 283) or (
        isinstance(e.meta_code, int) and 200 <= e.meta_code < 300)


def _err_code(e: meta.GraphError) -> str:
    return f"{e.code}{'_' + str(e.meta_code) if e.meta_code is not None else ''}"


# ---------------- quét ----------------
def _set_error(job_id: str, code: str, msg: str) -> None:
    db._q("UPDATE comment_watch SET error_code=?, error=?, error_at=? WHERE job_id=?", (code, msg[:500], _fmt(_now()), job_id))


def _clear_error(job_id: str) -> None:
    db._q("UPDATE comment_watch SET error_code=NULL, error=NULL, error_at=NULL WHERE job_id=?", (job_id,))


def scan_one(w: dict[str, Any], page: dict[str, Any], token: str, s: dict[str, Any]) -> dict[str, int]:
    jid, pid, name = w["job_id"], w["page_id"], page.get("page_name") or w["page_folder"]
    db._q("UPDATE comment_watch SET last_scan=? WHERE job_id=?", (_fmt(_now()), jid))
    try:
        comments = list_comments(w["post_id"], token, s)
    except meta.GraphError as e:
        msg = (_perm_text(page, list(NEED["read"])) if _is_perm(e) else e.message)
        _set_error(jid, "COMMENT_READ_" + _err_code(e), msg)
        log.warning("COMMENT_READ_FAIL page=%s post=%s code=%s", name, w["post_id"], _err_code(e))
        return {"new": 0, "replied": 0, "messaged": 0}
    link = db.get_link(w["page_folder"], w["code"]) or {}
    got = {"new": 0, "replied": 0, "messaged": 0}
    problem: tuple[str, str] | None = None
    for c in comments:
        cid = str(c.get("id") or "")
        frm = c.get("from") or {}
        if not cid or str(frm.get("id") or "") == str(pid):      # bỏ comment của chính Page
            continue
        with _scan_lock:   # giữ chỗ trước khi gọi Meta -> không bao giờ trả lời trùng 1 comment
            if db._q("SELECT 1 FROM comment_seen WHERE comment_id=?", (cid,)):
                continue
            db._q("INSERT INTO comment_seen(comment_id, job_id, from_id, from_name, created_time, seen_at) "
                  "VALUES (?,?,?,?,?,?)", (cid, jid, str(frm.get("id") or ""), str(frm.get("name") or ""),
                                           str(c.get("created_time") or ""), _fmt(_now())))
        got["new"] += 1
        parts = public_parts(link)
        sent = 0
        try:
            for part in parts:   # rep liên tiếp dưới đúng comment của khách, theo thứ tự Set
                rid = reply_public(cid, token, s, part)
                if sent == 0:
                    db._q("UPDATE comment_seen SET reply_id=? WHERE comment_id=?", (rid or "ok", cid))
                    db._q("UPDATE comment_watch SET replied=replied+1 WHERE job_id=?", (jid,))
                    got["replied"] += 1
                sent += 1
            if len(parts) > 1:
                log.info("COMMENT_REPLY_SPLIT page=%s comment=%s parts=%s", name, cid, len(parts))
        except meta.GraphError as e:
            db._q("UPDATE comment_seen SET reply_error=? WHERE comment_id=?",
                  (_err_code(e) + (f" (gửi được {sent}/{len(parts)} phần)" if sent else ""), cid))
            problem = ("COMMENT_REPLY_" + _err_code(e),
                       _perm_text(page, list(NEED["reply"])) if _is_perm(e) else e.message)
            log.warning("COMMENT_REPLY_FAIL page=%s comment=%s code=%s", name, cid, _err_code(e))
        if c.get("can_reply_privately") is not True:
            db._q("UPDATE comment_seen SET message_error=? WHERE comment_id=?", ("CANNOT_REPLY_PRIVATELY", cid))
            log.info("COMMENT_PRIVATE_SKIP page=%s comment=%s can_reply_privately=%s", name, cid, c.get("can_reply_privately"))
            continue
        try:
            mid = send_private(pid, cid, private_text(str(frm.get("name") or ""), link), token, s)
            db._q("UPDATE comment_seen SET messaged_at=? WHERE comment_id=?", (_fmt(_now()), cid))
            db._q("UPDATE comment_watch SET messaged=messaged+1 WHERE job_id=?", (jid,))
            got["messaged"] += 1
            log.info("COMMENT_PRIVATE_SENT page=%s comment=%s message=%s", name, cid, mid)
        except meta.GraphError as e:
            db._q("UPDATE comment_seen SET message_error=? WHERE comment_id=?", (_err_code(e), cid))
            problem = ("COMMENT_MESSAGE_" + _err_code(e),
                       _perm_text(page, list(NEED["message"])) if _is_perm(e) else e.message)
            log.warning("COMMENT_PRIVATE_FAIL page=%s comment=%s code=%s", name, cid, _err_code(e))
    old = str((db._q("SELECT error_code FROM comment_watch WHERE job_id=?", (jid,)) or [{"error_code": ""}])[0]
              ["error_code"] or "")
    if problem:
        _set_error(jid, *problem)
    elif old and (got["new"] or old.startswith("COMMENT_READ_")):
        _clear_error(jid)   # đọc lại được / rep + nhắn riêng ổn -> bỏ lỗi cũ (lỗi thiếu quyền chỉ bỏ khi làm được thật)
    if got["new"]:
        log.info("COMMENT_SCAN page=%s post=%s new=%s replied=%s messaged=%s", name, w["post_id"], got["new"],
                 got["replied"], got["messaged"])
    return got


def tick() -> int:
    """Gọi mỗi phút từ luồng nền. Trả số bài đã quét."""
    from . import publisher as pub
    if pub.is_stopped():
        return 0
    _init()
    s = cfg.load_settings()
    if s.get("dry_run"):
        return 0
    now = _now()
    toks = cfg.load_tokens()
    n = 0
    for w in [dict(r) for r in db._q("SELECT * FROM comment_watch WHERE status=?", (WATCHING,))]:
        if w["until"] <= _fmt(now):
            db._q("UPDATE comment_watch SET status=? WHERE job_id=?", (ENDED, w["job_id"]))
            log.info("COMMENT_WATCH_END job=%s replied=%s messaged=%s", w["job_id"], w["replied"], w["messaged"])
            continue
        if w["last_scan"] and w["last_scan"] > _fmt(now - timedelta(seconds=SCAN_SEC)):
            continue
        page = _page(w["page_folder"])
        if not enabled(page):          # tắt công tắc: ngừng quét (bật lại thì quét tiếp)
            continue
        token = toks.get(w["page_id"])
        if not token:
            _set_error(w["job_id"], "NO_TOKEN", f"Page {page.get('page_name')} chưa có token.")
            continue
        try:
            scan_one(w, page, token, s)
            n += 1
        except Exception as e:
            log.warning("COMMENT_SCAN_ERROR job=%s %s", w["job_id"], type(e).__name__)
    return n


class Watcher:
    def __init__(self) -> None:
        self._thread: threading.Thread | None = None

    def start_background(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._loop, name="comment-reply", daemon=True)
        self._thread.start()

    def _loop(self) -> None:
        import time
        while True:
            try:
                tick()
            except Exception:
                log.exception("COMMENT_REPLY_LOOP_ERROR")
            time.sleep(60)


watcher = Watcher()


# ---------------- trạng thái cho Lịch sử ----------------
def status_for_job(job: dict[str, Any]) -> dict[str, Any] | None:
    _init()
    rows = db._q("SELECT * FROM comment_watch WHERE job_id=?", (job.get("id"),))
    page = _page(job.get("page_folder", "")) or {}
    if not rows:
        if not enabled(page):
            return {"state": "off", "text": "Trả lời bình luận: đang tắt cho Page này (bật trong Bảng Page)"}
        return None
    w = dict(rows[0])
    counts = f"Đã rep {w['replied']} comment, đã nhắn riêng {w['messaged']} khách"
    if w.get("error_code"):
        return {"state": "error", "code": w["error_code"], "replied": w["replied"], "messaged": w["messaged"],
                "text": f"Trả lời bình luận: Lỗi mã {w['error_code']} · {w.get('error') or ''} · {counts}"}
    if w["status"] == ENDED:
        return {"state": "ended", "replied": w["replied"], "messaged": w["messaged"],
                "text": f"Trả lời bình luận: đã hết 7 ngày theo dõi · {counts}"}
    if not enabled(page):
        return {"state": "paused", "replied": w["replied"], "messaged": w["messaged"],
                "text": f"Trả lời bình luận: tạm dừng (công tắc Page đang tắt) · {counts}"}
    until = w["until"]
    return {"state": "watching", "replied": w["replied"], "messaged": w["messaged"],
            "text": f"Trả lời bình luận: Đang theo dõi đến {until[8:10]}/{until[5:7]} {until[11:16]} · {counts}"}
