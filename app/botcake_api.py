"""Botcake Public API v1 - CHỈ 3 endpoint chủ shop đã kiểm chứng (09/12/2026), không đoán endpoint khác:

  GET  https://botcake.io/api/public_api/v1/pages/{page_id}/keywords          (kiểm key / xem keyword sẵn có)
  POST https://botcake.io/api/public_api/v1/pages/{page_id}/keywords/create   (tạo keyword)
  POST https://botcake.io/api/public_api/v1/pages/{page_id}/keywords/update   body {"keyword_id": id, "update": {...}}

Auth: header "access-token" = key Public API của ĐÚNG Page đó (tạo trong Botcake ở Cấu hình > Tích hợp > Public API).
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
             timeout: int = 30) -> dict[str, Any]:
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
    if status != 200 or (isinstance(j, dict) and j.get("success") is False):
        msg = (j.get("message") or j.get("error") or "") if isinstance(j, dict) else ""
        code = "BOTCAKE_AUTH" if status in (401, 403) else f"BOTCAKE_HTTP_{status}"
        raise BotcakeError(code, f"Botcake từ chối (HTTP {status}){': ' + str(msg)[:200] if msg else ''}.", status, j)
    return j if isinstance(j, dict) else {"data": j}


def list_keywords(page_id: str, token: str) -> dict[str, Any]:
    return _request("GET", page_id, "keywords", token)


def create_keyword(page_id: str, token: str, body: dict) -> dict[str, Any]:
    return _request("POST", page_id, "keywords/create", token, body)


def update_keyword(page_id: str, token: str, keyword_id: Any, update: dict) -> dict[str, Any]:
    return _request("POST", page_id, "keywords/update", token, {"keyword_id": keyword_id, "update": update})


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
