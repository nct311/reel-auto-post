"""Botcake Public API v1 - chỉ dùng lệnh có trong tài liệu OpenAPI công khai
https://developers.botcake.io/botcake.yaml (đọc 10/12/2026), không đoán endpoint khác:

  GET  /pages/{page_id}/keywords                        list_keywords  (kiểm key: 200 + success true)
  POST /pages/{page_id}/flows                           create_flow    -> 201 {flow_id, ...}
  POST /pages/{page_id}/keywords                        create_keyword -> 201 keyword (tạo ở trạng thái TẮT)
  POST /pages/{page_id}/keywords/{keyword_id}/status    set_keyword_status {"active": true}

Không dùng /keywords/create và /keywords/update (tài liệu ghi deprecated).
  GET  /pages                                          list_pages     (kiểm user token: Page có trong danh sách)

Base: https://botcake.io/api/public_api/v1. Auth: header "access-token" = key Public API của ĐÚNG Page đó.
create_flow có security [pageToken + userToken] trong tài liệu -> phải gửi THÊM header "user-access-token"
(token tài khoản Botcake là thành viên ĐÚNG Page đó - mỗi Page 1 user token riêng, dán ở Quản lý Page ngay dưới
key Botcake; thiếu thì Botcake trả user_token_required và chỉ Page đó lỗi, Page khác vẫn đẩy bình thường).
create_keyword / set_keyword_status / list_keywords chỉ cần key Page.
Lỗi trả dạng {success:false, message, error_code, ...} -> mã lỗi ghi log là error_code đó.
Key theo từng Page lưu ở config/botcake_tokens.json (theo page_id), không bao giờ log / trả về giao diện.
Không mô phỏng trình duyệt, không lưu mật khẩu Botcake.
"""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from . import config as cfg
from . import db
from .logs import log

BASE = "https://botcake.io/api/public_api/v1/pages"
USER_KEY = "_user_tokens"  # {page_id: user token} trong file bí mật botcake_tokens.json; load_keys() bỏ qua khóa "_..."
_USER_STATE_KEY = "botcake_user_token_status"
TOKENS_FILE = cfg.CONFIG_DIR / "botcake_tokens.json"
PAGE_ID_RE = re.compile(r"^\d{5,25}$")
_STATE_KEY = "botcake_key_status"


class BotcakeError(Exception):
    def __init__(self, code: str, message: str, http_status: int | None = None, body: Any = None):
        super().__init__(message)
        self.code, self.message, self.http_status, self.body = code, message, http_status, body


# ---------------- key theo Page ----------------
def load_keys() -> dict[str, str]:
    if not TOKENS_FILE.exists():
        return {}
    try:
        data = json.loads(TOKENS_FILE.read_text(encoding="utf-8")) or {}
    except ValueError:
        return {}
    return {str(k): str(v) for k, v in data.items() if not str(k).startswith("_") and v}


def _raw() -> dict[str, Any]:
    if not TOKENS_FILE.exists():
        return {}
    try:
        return json.loads(TOKENS_FILE.read_text(encoding="utf-8")) or {}
    except ValueError:
        return {}


def _save_keys(keys: dict[str, str]) -> None:
    extra = {k: v for k, v in _raw().items() if str(k).startswith("_")}  # giữ user token khi lưu key Page
    cfg.atomic_write_text(TOKENS_FILE, json.dumps({**keys, **extra}, ensure_ascii=False, indent=2))


def _user_tokens() -> dict[str, str]:
    v = _raw().get(USER_KEY)
    return {str(k): str(t) for k, t in v.items() if t} if isinstance(v, dict) else {}


def user_token_for(page_id: str) -> str:
    """User token Botcake của ĐÚNG Page này (không có token chung)."""
    return _user_tokens().get(str(page_id or ""), "")


def _save_user_token(page_id: str, token: str | None) -> None:
    data = _raw()
    data.pop("_user_access_token", None)  # bản 0.8.7-0.8.8 từng lưu 1 token chung - bỏ hẳn
    toks = _user_tokens()
    if token:
        toks[str(page_id)] = token
    else:
        toks.pop(str(page_id), None)
    if toks:
        data[USER_KEY] = toks
    else:
        data.pop(USER_KEY, None)
    cfg.atomic_write_text(TOKENS_FILE, json.dumps(data, ensure_ascii=False, indent=2))


def _user_status() -> dict[str, dict[str, Any]]:
    try:
        return json.loads(db.get_state(_USER_STATE_KEY) or "{}")
    except ValueError:
        return {}


def _set_user_status(page_id: str, ok: bool, code: str, message: str) -> None:
    st = _user_status()
    st[page_id] = {"ok": ok, "code": code, "message": message, "checked_at": db.now_iso()}
    db.set_state(_USER_STATE_KEY, json.dumps(st, ensure_ascii=False))


def key_for(page_id: str) -> str:
    return load_keys().get(str(page_id or ""), "")


def key_status() -> dict[str, dict[str, Any]]:
    try:
        return json.loads(db.get_state(_STATE_KEY) or "{}")
    except ValueError:
        return {}


def _set_status(page_id: str, ok: bool, code: str, message: str) -> None:
    st = key_status()
    st[page_id] = {"ok": ok, "code": code, "message": message, "checked_at": db.now_iso()}
    db.set_state(_STATE_KEY, json.dumps(st, ensure_ascii=False))


def page_key_info(page_id: str) -> dict[str, Any]:
    """Cho giao diện: có key chưa + kết quả kiểm gần nhất. Không bao giờ trả key."""
    pid = str(page_id or "")
    u = _user_status().get(pid) or {}
    return {"has_key": bool(pid and key_for(pid)), **(key_status().get(pid) or {}),
            "user": {"has_token": bool(pid and user_token_for(pid)), **u}}  # không bao giờ trả token


# ---------------- HTTP ----------------
def _request(method: str, page_id: str, path: str, token: str, body: dict | None = None,
             timeout: int = 30, expect: tuple[int, ...] = (200,), user: str | None = None,
             url: str | None = None) -> dict[str, Any]:
    if url is None:
        if not PAGE_ID_RE.match(str(page_id or "")):
            raise BotcakeError("BOTCAKE_BAD_PAGE_ID", f"page_id '{page_id}' không hợp lệ.")
        if not token:
            raise BotcakeError("BOTCAKE_NO_KEY", "Page chưa có key Botcake Public API.")
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url or f"{BASE}/{page_id}/{path}", data=data, method=method, headers={
        **({"access-token": token} if token else {}), **({"user-access-token": user} if user else {}),
        "Accept": "application/json", "User-Agent": "ReelsAutoPoster",
        **({"Content-Type": "application/json"} if data is not None else {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            status, raw = r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        status, raw = e.code, e.read().decode("utf-8", "replace")
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise BotcakeError("BOTCAKE_NETWORK", f"Không kết nối được Botcake: {type(e).__name__}") from None
    try:
        j = json.loads(raw) if raw.strip() else {}
    except ValueError:
        raise BotcakeError("BOTCAKE_BAD_RESPONSE", f"Botcake trả HTTP {status}, không phải JSON.", status) from None
    if status not in expect or (isinstance(j, dict) and j.get("success") is False):
        msg = (j.get("message") or j.get("error") or "") if isinstance(j, dict) else ""
        api_code = str(j.get("error_code") or "") if isinstance(j, dict) else ""
        code = api_code or ("BOTCAKE_AUTH" if status in (401, 403) else f"BOTCAKE_HTTP_{status}")
        raise BotcakeError(code, f"Botcake từ chối (HTTP {status}){': ' + str(msg)[:200] if msg else ''}.", status, j)
    return j if isinstance(j, dict) else {"data": j}


def list_keywords(page_id: str, token: str) -> dict[str, Any]:
    return _request("GET", page_id, "keywords", token)


def _data(j: dict[str, Any]) -> dict[str, Any]:
    d = j.get("data")
    return d if isinstance(d, dict) else {}


def create_flow(page_id: str, token: str, name: str, text: str | list[str], button_title: str = "",
                button_url: str = "") -> str:
    """create_flow: 1 block, 1-10 thẻ text (tài liệu: tối đa 10 thẻ), nút url chỉ khi truyền vào.
    Không gửi send_method. Chỉ 201 mới là thành công.
    Tài liệu: security pageToken + userToken -> gửi cả key Page và user-access-token."""
    texts = [text] if isinstance(text, str) else list(text)
    if not 1 <= len(texts) <= 10:
        raise BotcakeError("flow_invalid", f"Flow cần 1-10 thẻ text (đang có {len(texts)}).")
    user = user_token_for(page_id)
    if not user:
        raise BotcakeError("user_token_required", "Page này chưa có User token Botcake - vào Quản lý Page › Page này, "
                                                  "dán User token (tài khoản Botcake là thành viên Page) rồi bấm Đẩy Botcake lại.")
    cards: list[dict[str, Any]] = [{"type": "text", "text": t} for t in texts]
    if button_url:
        cards[-1]["buttons"] = [{"type": "url", "title": button_title, "url": button_url}]
    body = {"name": name, "blocks": [{"cards": cards}]}
    j = _request("POST", page_id, "flows", token, body, expect=(201,), user=user)
    fid = _data(j).get("flow_id")
    if fid in (None, ""):
        raise BotcakeError("BOTCAKE_NO_FLOW_ID", "Botcake trả 201 nhưng không có flow_id.", 201, j)
    return str(fid)


def create_keyword(page_id: str, token: str, phrases: list[str], flow_id: str) -> str:
    """create_keyword (lệnh mới POST /keywords): keyword tạo ra đang TẮT. Chỉ 201 mới là thành công."""
    body = {"match_type": "contains", "phrases": phrases, "flow_id": int(flow_id), "audience": "customer",
            "repeat": "always"}
    j = _request("POST", page_id, "keywords", token, body, expect=(201,))
    d = _data(j)
    if isinstance(d.get("keyword"), dict):
        d = d["keyword"]
    kid = d.get("id", d.get("keyword_id"))
    if kid in (None, ""):
        raise BotcakeError("BOTCAKE_NO_KEYWORD_ID", "Botcake trả 201 nhưng không có id keyword.", 201, j)
    return str(kid)


def set_keyword_active(page_id: str, token: str, keyword_id: str, active: bool = True) -> dict[str, Any]:
    """set_keyword_status: bật keyword (chưa bật thì keyword không trả lời khách)."""
    j = _request("POST", page_id, f"keywords/{keyword_id}/status", token, {"active": bool(active)})
    d = _data(j)
    if "active" in d and bool(d["active"]) != bool(active):
        raise BotcakeError("BOTCAKE_NOT_ACTIVE", "Botcake trả thành công nhưng keyword vẫn chưa bật.", 200, j)
    return d


# ---------------- kiểm key ----------------
def check_key(page_id: str, token: str | None = None) -> dict[str, Any]:
    """GET keywords: 200 + success true -> key đúng Page đó."""
    pid = str(page_id or "")
    token = token if token is not None else key_for(pid)
    try:
        j = list_keywords(pid, token)
    except BotcakeError as e:
        log.warning("BOTCAKE_KEY_FAIL page_id=%s code=%s %s", pid, e.code, e.message)
        if pid:
            _set_status(pid, False, e.code, e.message)
        return {"ok": False, "code": e.code, "message": e.message}
    if j.get("success") is not True:
        msg = "Botcake trả 200 nhưng không có success=true - chưa coi là key đúng."
        _set_status(pid, False, "BOTCAKE_NO_SUCCESS", msg)
        return {"ok": False, "code": "BOTCAKE_NO_SUCCESS", "message": msg}
    kws = j.get("keywords") if isinstance(j.get("keywords"), list) else j.get("data")
    n = len(kws) if isinstance(kws, list) else None
    msg = "Key đúng Page" + (f" - đang có {n} keyword." if n is not None else ".")
    _set_status(pid, True, "BOTCAKE_KEY_OK", msg)
    log.info("BOTCAKE_KEY_OK page_id=%s keywords=%s", pid, n)
    return {"ok": True, "code": "BOTCAKE_KEY_OK", "message": msg, "keyword_count": n}


def save_key(page_id: str, token: str) -> dict[str, Any]:
    """Lưu key Botcake cho 1 Page SAU KHI kiểm đúng (key sai thì không lưu)."""
    pid, token = str(page_id or "").strip(), (token or "").strip()
    if not PAGE_ID_RE.match(pid):
        return {"ok": False, "code": "BOTCAKE_BAD_PAGE_ID", "message": "Page chưa có page_id - điền page_id trước."}
    if not token or len(token) < 8 or any(c.isspace() for c in token):
        return {"ok": False, "code": "BOTCAKE_BAD_KEY", "message": "Key Botcake trống hoặc sai dạng."}
    r = check_key(pid, token)
    if not r["ok"]:
        return {**r, "message": "Chưa lưu: " + r["message"]}
    keys = load_keys()
    keys[pid] = token
    _save_keys(keys)
    return {**r, "message": "Đã lưu key Botcake. " + r["message"]}


# ---------------- user token (cho create_flow) ----------------
def list_pages(user: str) -> list[dict[str, Any]]:
    """GET /pages (list_pages, security userToken): các Page Botcake mà user này thao tác được."""
    out, cursor = [], None
    for _ in range(20):
        q = "?limit=100" + (f"&cursor={urllib.parse.quote(cursor)}" if cursor else "")
        j = _request("GET", "", "", "", user=user, url=BASE + q)
        d = j.get("data")
        out += [x for x in (d if isinstance(d, list) else []) if isinstance(x, dict)]
        cursor = (j.get("meta") or {}).get("next_cursor") if isinstance(j.get("meta"), dict) else None
        if not cursor:
            break
    return out


def check_user_token(page_id: str, token: str | None = None) -> dict[str, Any]:
    """GET /pages bằng user token: đúng khi Page này có trong danh sách Page mà tài khoản đó thao tác được."""
    pid = str(page_id or "")
    token = (token if token is not None else user_token_for(pid)).strip()
    if not token:
        return {"ok": False, "code": "user_token_required", "message": "Page này chưa có User token Botcake."}
    try:
        pages = list_pages(token)
    except BotcakeError as e:
        log.warning("BOTCAKE_USER_TOKEN_FAIL page_id=%s code=%s %s", pid, e.code, e.message)
        _set_user_status(pid, False, e.code, e.message)
        return {"ok": False, "code": e.code, "message": e.message}
    if pid not in {str(p.get("page_id")) for p in pages}:
        msg = f"User token đúng nhưng tài khoản này không phải thành viên Page {pid} trên Botcake."
        log.warning("BOTCAKE_USER_TOKEN_NOT_MEMBER page_id=%s pages=%s", pid, len(pages))
        _set_user_status(pid, False, "page_permission_denied", msg)
        return {"ok": False, "code": "page_permission_denied", "message": msg}
    msg = "User token đúng - là thành viên Page này trên Botcake."
    log.info("BOTCAKE_USER_TOKEN_OK page_id=%s", pid)
    _set_user_status(pid, True, "BOTCAKE_USER_TOKEN_OK", msg)
    return {"ok": True, "code": "BOTCAKE_USER_TOKEN_OK", "message": msg}


def save_user_token(page_id: str, token: str) -> dict[str, Any]:
    """Lưu User token cho 1 Page SAU KHI kiểm đúng là thành viên Page đó (sai thì không lưu)."""
    pid, token = str(page_id or "").strip(), (token or "").strip()
    if not PAGE_ID_RE.match(pid):
        return {"ok": False, "code": "BOTCAKE_BAD_PAGE_ID", "message": "Page chưa có page_id - điền page_id trước."}
    if not token or len(token) < 8 or any(c.isspace() for c in token):
        return {"ok": False, "code": "BOTCAKE_BAD_KEY", "message": "User token trống hoặc sai dạng."}
    r = check_user_token(pid, token)
    if not r["ok"]:
        return {**r, "message": "Chưa lưu: " + r["message"]}
    _save_user_token(pid, token)
    return {**r, "message": "Đã lưu User token Botcake cho Page. " + r["message"]}


def delete_user_token(page_id: str) -> dict[str, Any]:
    pid = str(page_id or "")
    if not user_token_for(pid):
        return {"ok": False, "message": "Page này chưa có User token Botcake."}
    _save_user_token(pid, None)
    st = _user_status(); st.pop(pid, None); db.set_state(_USER_STATE_KEY, json.dumps(st, ensure_ascii=False))
    return {"ok": True, "message": "Đã xóa User token Botcake của Page."}


def delete_key(page_id: str) -> dict[str, Any]:
    keys = load_keys()
    if keys.pop(str(page_id), None) is None:
        return {"ok": False, "message": "Page này chưa có key Botcake."}
    _save_keys(keys)
    st = key_status(); st.pop(str(page_id), None); db.set_state(_STATE_KEY, json.dumps(st, ensure_ascii=False))
    return {"ok": True, "message": "Đã xóa key Botcake của Page."}
