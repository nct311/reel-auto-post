"""Botcake Public API v1 - chỉ dùng lệnh có trong tài liệu OpenAPI công khai
https://developers.botcake.io/botcake.yaml (đọc 10/12/2026), không đoán endpoint khác:

  GET  /pages/{page_id}/keywords                        list_keywords  (kiểm key: 200 + success true)
  POST /pages/{page_id}/flows                           create_flow    -> 201 {flow_id, ...}
  POST /pages/{page_id}/keywords                        create_keyword -> 201 keyword (tạo ở trạng thái TẮT)
  POST /pages/{page_id}/keywords/{keyword_id}/status    set_keyword_status {"active": true}

Không dùng /keywords/create và /keywords/update (tài liệu ghi deprecated).
Base: https://botcake.io/api/public_api/v1. Auth: header "access-token" = key Public API của ĐÚNG Page đó.
Lỗi trả dạng {success:false, message, error_code, ...} -> mã lỗi ghi log là error_code đó.
Key theo từng Page lưu ở config/botcake_tokens.json (theo page_id), không bao giờ log / trả về giao diện.
Không mô phỏng trình duyệt, không lưu mật khẩu Botcake.
"""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from typing import Any

from . import config as cfg
from . import db
from .logs import log

BASE = "https://botcake.io/api/public_api/v1/pages"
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


def _save_keys(keys: dict[str, str]) -> None:
    cfg.atomic_write_text(TOKENS_FILE, json.dumps(keys, ensure_ascii=False, indent=2))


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
    return {"has_key": bool(pid and key_for(pid)), **(key_status().get(pid) or {})}


# ---------------- HTTP ----------------
def _request(method: str, page_id: str, path: str, token: str, body: dict | None = None,
             timeout: int = 30, expect: tuple[int, ...] = (200,)) -> dict[str, Any]:
    if not PAGE_ID_RE.match(str(page_id or "")):
        raise BotcakeError("BOTCAKE_BAD_PAGE_ID", f"page_id '{page_id}' không hợp lệ.")
    if not token:
        raise BotcakeError("BOTCAKE_NO_KEY", "Page chưa có key Botcake Public API.")
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    req = urllib.request.Request(f"{BASE}/{page_id}/{path}", data=data, method=method, headers={
        "access-token": token, "Accept": "application/json", "User-Agent": "ReelsAutoPoster",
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


def create_flow(page_id: str, token: str, name: str, text: str, button_title: str, button_url: str) -> str:
    """create_flow: 1 block, 1 thẻ text + nút url. Không gửi send_method. Chỉ 201 mới là thành công."""
    body = {"name": name, "blocks": [{"cards": [{"type": "text", "text": text, "buttons": [
        {"type": "url", "title": button_title, "url": button_url}]}]}]}
    j = _request("POST", page_id, "flows", token, body, expect=(201,))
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


def delete_key(page_id: str) -> dict[str, Any]:
    keys = load_keys()
    if keys.pop(str(page_id), None) is None:
        return {"ok": False, "message": "Page này chưa có key Botcake."}
    _save_keys(keys)
    st = key_status(); st.pop(str(page_id), None); db.set_state(_STATE_KEY, json.dumps(st, ensure_ascii=False))
    return {"ok": True, "message": "Đã xóa key Botcake của Page."}
