"""Auth - token Page dài hạn theo từng VIA (tài khoản Facebook quản trị Page).

Ghi đè cách lấy token trong brief. Token lấy thẳng từ Graph API Explorer là token NGẮN HẠN (1-2 giờ).
Mỗi via đổi token riêng, chạy phía server:
  1. Short-lived user token -> long-lived user token (~60 ngày): GET /oauth/access_token?grant_type=fb_exchange_token
     bằng Meta App ID + App Secret CỦA CHÍNH VIA ĐÓ (09/12/2026: mỗi via 1 app riêng, lưu ở config/via_apps.json,
     không còn App ID chung trong Cài đặt).
  2. debug_token User token: phải đủ 4 quyền pages_show_list, pages_manage_posts, pages_read_engagement,
     pages_manage_engagement.
  3. Long-lived user token -> GET /me/accounts -> Page token từng Page (không có ngày hết hạn).
  4. Kiểm chứng từng Page token: debug_token expires_at = 0, đúng App, đúng Page; tasks có CREATE_CONTENT.
Chỉ token đạt hết mới lưu vào PAGE_TOKENS_JSON (config/page_tokens.json) theo page_id. Đổi token của 1 via
không xóa / không ghi đè Page của via khác đang chạy tốt.
Danh sách via (không chứa token) lưu trong SQLite (app_state 'vias'). Token / App Secret không ghi log, không trả về giao diện.
"""
from __future__ import annotations

import json
import re
import threading
import time
import urllib.error
import uuid
from datetime import datetime
from typing import Any

from . import config as cfg
from . import db
from . import meta_client as meta
from .logs import log

_lock = threading.Lock()
VIA_APPS_FILE = cfg.CONFIG_DIR / "via_apps.json"   # {via_id: {"app_id", "app_secret"}} - secret không log, không trả giao diện
DATA_ACCESS_WARN_DAYS = 14
REQUIRED_SCOPES = ("pages_show_list", "pages_manage_posts", "pages_read_engagement", "pages_manage_engagement")
# Lý do token chết do chính via (không phải riêng 1 Page) -> dừng mọi Page của via đó, via khác vẫn chạy.
VIA_LEVEL_REASONS = {"TOKEN_PASSWORD_CHANGED", "TOKEN_APP_REMOVED", "TOKEN_DATA_ACCESS_EXPIRED"}


# ---------------- lưu trữ ----------------
def _meta_key(pid: str) -> str:
    return f"token_meta:{pid}"


def token_meta(pid: str) -> dict[str, Any] | None:
    raw = db.get_state(_meta_key(str(pid)))
    return json.loads(raw) if raw else None


def load_vias() -> list[dict[str, Any]]:
    raw = db.get_state("vias")
    if raw:
        return list(json.loads(raw) or [])
    # Nâng cấp từ bản 1 via: token đã có -> gom vào "Via 1" (chủ shop đổi tên được)
    toks = cfg.load_tokens()
    if not toks:
        return []
    via = {"id": "v1", "name": "Via 1", "created_at": db.now_iso(), "page_ids": sorted(toks),
           "last_exchange_at": None, "user_expires_at": None, "data_access_expires_at": None,
           "problem": "", "last_result": None}
    for pid in toks:
        m = token_meta(pid)
        if m and m.get("data_access_expires_at"):
            via["data_access_expires_at"] = m["data_access_expires_at"]
    save_vias([via])
    return [via]


def save_vias(vias: list[dict[str, Any]]) -> None:
    """Danh sách via (tên, page_id, ngày hết hạn - không có token) lưu trong SQLite app_state."""
    db.set_state("vias", json.dumps(vias, ensure_ascii=False))


def via_of_page(pid: str, vias: list[dict[str, Any]] | None = None) -> dict[str, Any] | None:
    pid = str(pid or "")
    if not pid:
        return None
    return next((v for v in (vias if vias is not None else load_vias()) if pid in v.get("page_ids", [])), None)


def _norm(name: str) -> str:
    return re.sub(r"\s+", " ", str(name or "")).strip().casefold()


def _err(status: int, body: dict[str, Any]) -> dict[str, Any]:
    return body.get("error") or {"message": f"HTTP {status}"}


def _date(ts: int | None) -> str | None:
    return datetime.fromtimestamp(int(ts), db.VN_TZ).strftime("%d/%m/%Y") if ts else None


def _secret_path() -> str:
    """Đường dẫn ĐẦY ĐỦ (bản cài đặt nằm ở %LOCALAPPDATA%, dễ nhầm với thư mục cũ trong Downloads)."""
    return str(cfg.APP_SECRET_FILE.resolve())


# ---------------- App ID + App Secret theo từng via ----------------
def _read_apps() -> dict[str, dict[str, str]]:
    if not VIA_APPS_FILE.exists():
        return {}
    try:
        data = json.loads(VIA_APPS_FILE.read_text(encoding="utf-8")) or {}
    except (OSError, ValueError):
        return {}
    return {str(k): {"app_id": str((v or {}).get("app_id") or ""), "app_secret": str((v or {}).get("app_secret") or "")}
            for k, v in data.items() if isinstance(v, dict)}


def _write_apps(apps: dict[str, dict[str, str]]) -> None:
    cfg.atomic_write_text(VIA_APPS_FILE, json.dumps(apps, ensure_ascii=False, indent=2))


def load_via_apps() -> dict[str, dict[str, str]]:
    """Nâng cấp: via đã có từ trước (đang dùng App ID chung + file config/meta_app_secret.txt) được chép sẵn
    đúng App ID/Secret đó để không bị ngừng; via thêm sau phải tự nhập App ID/Secret riêng.
    Chốt 10/12/2026: BỎ file App Secret chung - chép xong thì xóa file, từ đó chỉ dùng secret theo từng via."""
    apps = _read_apps()
    shared_file = cfg.APP_SECRET_FILE.exists()
    if not db.get_state("via_apps_migrated") or shared_file:
        gid = str(cfg.load_settings().get("meta_app_id") or "").strip()
        gsec = cfg.load_app_secret()
        changed = False
        if gid and gsec:
            for v in load_vias():
                if not apps.get(v["id"], {}).get("app_id"):
                    apps[v["id"]] = {"app_id": gid, "app_secret": gsec}
                    changed = True
        if changed:
            _write_apps(apps)
        if shared_file:
            try:
                cfg.APP_SECRET_FILE.unlink()
                log.info("SHARED_APP_SECRET_FILE_REMOVED (đã chuyển sang secret theo từng via)")
            except OSError as e:
                log.warning("SHARED_APP_SECRET_FILE_REMOVE_FAIL %s", type(e).__name__)
        db.set_state("via_apps_migrated", db.now_iso())
        log.info("VIA_APPS_MIGRATED vias=%s", len(apps) if changed else 0)
    return apps


def via_app(via_id: str) -> tuple[str, str]:
    a = load_via_apps().get(str(via_id)) or {}
    return a.get("app_id", "").strip(), a.get("app_secret", "").strip()


def all_app_secrets() -> list[str]:
    """Cho bộ che bí mật khi gửi log."""
    return [a["app_secret"] for a in _read_apps().values() if len(a.get("app_secret") or "") >= 8]


def set_via_app(via_id: str, app_id: str, app_secret: str = "", check: bool = True) -> dict[str, Any]:
    """Lưu App ID + App Secret cho 1 via. Để trống App Secret = giữ secret đang có.
    check=True: hỏi Meta (App Access Token) xem App ID và App Secret có khớp nhau không - sai thì KHÔNG lưu."""
    vias = load_vias()
    v = next((x for x in vias if x["id"] == via_id), None)
    if not v:
        return {"ok": False, "message": "Không tìm thấy via."}
    app_id = re.sub(r"\s+", "", str(app_id or ""))
    app_secret = re.sub(r"\s+", "", str(app_secret or ""))
    if not re.fullmatch(r"\d{3,20}", app_id):
        return {"ok": False, "message": "Meta App ID chỉ gồm chữ số (xem ở developers.facebook.com > App > Cài đặt cơ bản)."}
    apps = load_via_apps()
    old = apps.get(via_id) or {}
    secret = app_secret or (old.get("app_secret", "") if old.get("app_id") == app_id else "")
    if not secret:
        return {"ok": False, "message": f"Nhập App Secret của app {app_id} cho via {v['name']}."}
    if not re.fullmatch(r"[0-9A-Za-z]{16,64}", secret):
        return {"ok": False, "message": "App Secret không đúng dạng (chuỗi chữ và số, thường 32 ký tự). Kiểm tra lại."}
    if check:
        s = cfg.load_settings()
        try:
            st, body = meta.app_credentials_check(app_id, secret, s.get("graph_version", "v27.0"),
                                                  int(s.get("command_timeout_sec", 120)))
        except (urllib.error.URLError, TimeoutError, OSError):
            return {"ok": False, "message": "Không kết nối được Meta để kiểm App ID/App Secret. Kiểm tra mạng rồi lưu lại."}
        if st != 200 or not body.get("access_token"):
            e = _err(st, body)
            log.warning("VIA_APP_CHECK_FAILED via=%s status=%s", via_id, st)
            return {"ok": False, "message": f"Via {v['name']}: Meta từ chối App ID {app_id} + App Secret này "
                                            f"(lỗi {st}: {e.get('message', '')}). Chưa lưu - kiểm tra lại App Secret đúng của app {app_id}."}
    apps[via_id] = {"app_id": app_id, "app_secret": secret}
    _write_apps(apps)
    if v.get("problem", "").startswith("App ID/App Secret"):
        v["problem"] = ""
        save_vias(vias)
    log.info("VIA_APP_SAVED via=%s app_id=%s", via_id, app_id)
    return {"ok": True, "message": f"Đã lưu App ID {app_id} + App Secret cho via {v['name']}"
                                   + (" (Meta xác nhận khớp)." if check else ".")}


# ---------------- quản lý via ----------------
def add_via(name: str) -> dict[str, Any]:
    name = re.sub(r"\s+", " ", str(name or "")).strip()
    if not name:
        return {"ok": False, "message": "Nhập tên via (vd tên tài khoản Facebook)."}
    vias = load_vias()
    if any(_norm(v["name"]) == _norm(name) for v in vias):
        return {"ok": False, "message": f"Đã có via tên '{name}'."}
    via = {"id": "v" + uuid.uuid4().hex[:8], "name": name, "created_at": db.now_iso(), "page_ids": [],
           "last_exchange_at": None, "user_expires_at": None, "data_access_expires_at": None,
           "problem": "", "last_result": None}
    vias.append(via)
    save_vias(vias)
    log.info("VIA_ADDED %s", via["id"])
    return {"ok": True, "via": via, "message": f"Đã thêm via {name}. Nhập Meta App ID + App Secret của via này, bấm Lưu app, rồi Thêm token via này."}


def rename_via(via_id: str, name: str) -> dict[str, Any]:
    name = re.sub(r"\s+", " ", str(name or "")).strip()
    vias = load_vias()
    v = next((x for x in vias if x["id"] == via_id), None)
    if not v or not name:
        return {"ok": False, "message": "Không tìm thấy via hoặc tên trống."}
    if any(_norm(x["name"]) == _norm(name) and x["id"] != via_id for x in vias):
        return {"ok": False, "message": f"Đã có via tên '{name}'."}
    v["name"] = name
    save_vias(vias)
    return {"ok": True, "message": f"Đã đổi tên via thành {name}."}


def delete_via(via_id: str) -> dict[str, Any]:
    vias = load_vias()
    v = next((x for x in vias if x["id"] == via_id), None)
    if not v:
        return {"ok": False, "message": "Không tìm thấy via."}
    toks = cfg.load_tokens()
    for pid in v.get("page_ids", []):
        toks.pop(pid, None)
        db.set_state(_meta_key(pid), "")
    cfg.save_tokens(toks)
    apps = _read_apps()
    if apps.pop(via_id, None) is not None:
        _write_apps(apps)
    save_vias([x for x in vias if x["id"] != via_id])
    log.info("VIA_DELETED %s pages=%s", via_id, len(v.get("page_ids", [])))
    return {"ok": True, "message": f"Đã xóa via {v['name']} và token {len(v.get('page_ids', []))} Page của via này."}


def _folders_of(pids: list[str]) -> list[dict[str, Any]]:
    return [p for p in cfg.load_pages() if str(p.get("page_id") or "") in set(pids)]


def mark_via_problem(page_id: str, reason: str, message: str) -> str | None:
    """Token 1 Page chết vì lý do của cả via (đổi mật khẩu, gỡ app, hết quyền dữ liệu) -> dừng mọi Page của via đó.
    Trả tên via nếu đã đánh dấu."""
    if reason not in VIA_LEVEL_REASONS:
        return None
    vias = load_vias()
    v = via_of_page(page_id, vias)
    if not v:
        return None
    v["problem"] = message
    save_vias(vias)
    for p in _folders_of(v["page_ids"]):
        db.set_state(f"page_token_bad:{p['drive_folder']}", f"Via {v['name']}: {message}")
    log.warning("VIA_STOPPED via=%s reason=%s pages=%s", v["id"], reason, len(v["page_ids"]))
    return v["name"]


# ---------------- trạng thái cho giao diện (không chứa token) ----------------
def status() -> dict[str, Any]:
    vias = load_vias()
    toks = cfg.load_tokens()
    pages = cfg.load_pages()
    apps = load_via_apps()
    out = []
    for v in vias:
        names = [p.get("page_name") or p["drive_folder"] for p in pages if str(p.get("page_id") or "") in v["page_ids"]]
        bad = [p.get("page_name") for p in pages if str(p.get("page_id") or "") in v["page_ids"]
               and db.get_state(f"page_token_bad:{p['drive_folder']}")]
        dae = v.get("data_access_expires_at")
        left = (datetime.fromtimestamp(dae, db.VN_TZ) - datetime.now(db.VN_TZ)).days if dae else None
        level = "ERROR" if v.get("problem") or (left is not None and left < 0) else \
            "WARN" if (left is not None and left <= DATA_ACCESS_WARN_DAYS) or bad or not v["page_ids"] else "OK"
        a = apps.get(v["id"]) or {}
        out.append({"id": v["id"], "name": v["name"], "app_id": a.get("app_id", ""),
                    "app_secret_set": bool(a.get("app_secret")), "page_count": sum(1 for pid in v["page_ids"] if toks.get(pid)),
                    "pages": names, "bad_pages": bad, "last_exchange_at": v.get("last_exchange_at"),
                    "page_token_expiry": "Không hết hạn" if v["page_ids"] else None,
                    "data_access_until": _date(dae), "days_left": left,
                    "user_token_until": _date(v.get("user_expires_at")),
                    "problem": v.get("problem") or "", "level": level, "last_result": v.get("last_result")})
    return {"required_scopes": list(REQUIRED_SCOPES), "vias": out}


def _fail(code: str, message: str) -> dict[str, Any]:
    log.warning("TOKEN_EXCHANGE_FAILED code=%s", code)
    return {"ok": False, "code": code, "message": message, "results": [], "unmatched": []}


def check_page_token_long_lived(pid: str, token: str, app_id: str, secret: str, version: str,
                                timeout: int) -> dict[str, Any]:
    """debug_token: hợp lệ, đúng app, đúng Page, expires_at = 0."""
    st, body = meta.debug_token(token, app_id, secret, version, timeout)
    if st != 200 or "data" not in body:
        e = _err(st, body)
        return {"ok": False, "code": "DEBUG_TOKEN_FAILED",
                "message": f"Không kiểm chứng được token (debug_token lỗi {st}: {e.get('message', '')})."}
    d = body["data"]
    if not d.get("is_valid"):
        msg = (d.get("error") or {}).get("message", "")
        return {"ok": False, "code": "TOKEN_NOT_VALID", "message": f"Meta báo token không hợp lệ: {msg}"}
    if str(d.get("app_id") or "") and str(d.get("app_id")) != str(app_id):
        return {"ok": False, "code": "TOKEN_OTHER_APP",
                "message": f"Token thuộc app khác (App ID {d.get('app_id')}), không phải App ID {app_id} của via này."}
    prof = str(d.get("profile_id") or "")
    if prof and prof != str(pid):
        return {"ok": False, "code": "TOKEN_WRONG_PAGE", "message": f"Token thuộc Page {prof}, không phải Page {pid}."}
    exp = int(d.get("expires_at") or 0)
    if exp != 0:
        when = datetime.fromtimestamp(exp, db.VN_TZ).strftime("%d/%m/%Y %H:%M")
        return {"ok": False, "code": "TOKEN_SHORT_LIVED",
                "message": f"Token ngắn hạn, làm lại bước đổi token (token này hết hạn {when}, không lưu)."}
    return {"ok": True, "code": "TOKEN_LONG_LIVED", "message": "Token Page dài hạn (không hết hạn).",
            "data_access_expires_at": int(d.get("data_access_expires_at") or 0)}


# ---------------- đổi token cho 1 via ----------------
def exchange_and_import(short_token: str, via_id: str = "") -> dict[str, Any]:
    short_token = str(short_token or "").strip()
    if not _lock.acquire(blocking=False):
        return _fail("BUSY", "Đang đổi token, vui lòng chờ.")
    try:
        return _run(short_token, via_id)
    finally:
        _lock.release()


def _run(short_token: str, via_id: str) -> dict[str, Any]:
    s = cfg.load_settings()
    version = s.get("graph_version", "v27.0")
    timeout = int(s.get("command_timeout_sec", 120))
    vias = load_vias()
    via = next((v for v in vias if v["id"] == via_id), None)
    if via is None:
        if via_id or len(vias) > 1:
            return _fail("NO_VIA", "Chọn via trước khi đổi token (Thêm via ở mục Token theo via).")
        if not vias:  # chưa có via nào: tự tạo Via 1
            add_via("Via 1")
            vias = load_vias()
        via = vias[0]
    vname = via["name"]
    app_id, secret = via_app(via["id"])   # App ID + App Secret RIÊNG của via này
    if not app_id:
        return _fail("NO_APP_ID", f"Via {vname} chưa có Meta App ID. Nhập App ID + App Secret ở dòng của via {vname} rồi bấm Lưu app.")
    if not secret:
        return _fail("NO_APP_SECRET", f"Via {vname} chưa có App Secret. Nhập App Secret của app {app_id} ở dòng via {vname} rồi bấm Lưu app.")
    if not short_token:
        return _fail("NO_USER_TOKEN", f"Dán User token của via {vname} (lấy trong Graph API Explorer) vào ô trước.")
    try:
        # Bước 1: short-lived user token -> long-lived user token
        st, body = meta.exchange_long_lived(app_id, secret, short_token, version, timeout)
        if st != 200 or not body.get("access_token"):
            e = _err(st, body)
            code = e.get("code")
            if code == 190:
                hint = "User token đã hết hạn hoặc sai - lấy token mới trong Graph API Explorer rồi bấm lại ngay."
            elif code in (1, 101) or "client_secret" in str(e.get("message", "")) or "app" in str(e.get("type", "")).lower():
                hint = (f"App ID {app_id} hoặc App Secret của via {vname} không đúng - sửa ở dòng via {vname}. "
                        "User token phải tạo trong Graph API Explorer với ĐÚNG app này.")
            else:
                hint = "Kiểm tra lại token và App."
            return _fail("EXCHANGE_FAILED", f"Via {vname} - bước 1 (đổi sang token dài hạn) lỗi {st}: "
                                            f"{e.get('message', '')}. {hint}")
        long_user = body["access_token"]
        user_exp = int(time.time()) + int(body["expires_in"]) if body.get("expires_in") else None

        # Bước 2: User token phải đủ 4 quyền
        st, body = meta.debug_token(long_user, app_id, secret, version, timeout)
        d = body.get("data") or {} if st == 200 else {}
        scopes = set(d.get("scopes") or [])
        if st == 200 and d:
            missing = [x for x in REQUIRED_SCOPES if x not in scopes]
            if missing:
                return _fail("MISSING_SCOPES", f"Via {vname} thiếu quyền: {', '.join(missing)}. Trong Graph API Explorer "
                                               f"tick đủ 4 quyền {', '.join(REQUIRED_SCOPES)} rồi tạo User token mới.")
            user_exp = int(d.get("expires_at") or 0) or user_exp
        user_dae = int(d.get("data_access_expires_at") or 0) or None

        # Bước 3: /me/accounts bằng long-lived user token
        st, body = meta.me_accounts(long_user, version, timeout)
        if st != 200:
            e = _err(st, body)
            return _fail("ACCOUNTS_FAILED", f"Via {vname} - bước 3 (/me/accounts) lỗi {st}: {e.get('message', '')}.")
        accounts = body.get("data") or []
    except (urllib.error.URLError, TimeoutError, OSError):
        return _fail("META_NETWORK_ERROR", "Không kết nối được Meta (mất mạng hoặc bị chặn). Kiểm tra mạng rồi thử lại.")
    if not accounts:
        return _fail("NO_PAGES", f"Via {vname}: /me/accounts không trả Page nào. Via phải có vai trò trên các Page "
                                 "và đã chọn các Page đó khi cấp quyền cho app.")

    pages = cfg.load_pages()
    by_id = {str(p.get("page_id")): p for p in pages if p.get("page_id")}
    by_name: dict[str, list[dict[str, Any]]] = {}
    for p in pages:
        by_name.setdefault(_norm(p.get("page_name")), []).append(p)
    tokens = cfg.load_tokens()
    results, unmatched, pages_changed = [], [], False
    seen: set[str] = set()

    for acc in accounts:
        pid, name, ptok = str(acc.get("id") or ""), acc.get("name") or "", acc.get("access_token") or ""
        tasks = list(acc.get("tasks") or [])
        seen.add(pid)
        page = by_id.get(pid)
        filled = False
        if page is None:
            cands = [p for p in by_name.get(_norm(name), []) if not p.get("page_id")]
            if len(cands) == 1:  # khớp đúng 1 Page chưa có page_id theo tên -> tự điền
                page, filled = cands[0], True
        if page is None:
            unmatched.append({"page_id": pid, "name": name})
            continue
        row = {"drive_folder": page["drive_folder"], "page_name": page.get("page_name"), "fb_name": name,
               "page_id": pid, "filled_id": filled, "tasks": tasks, "via": vname}
        owner = via_of_page(pid, vias)
        owner_ok = owner and owner["id"] != via["id"] and not owner.get("problem") and tokens.get(pid) \
            and not db.get_state(f"page_token_bad:{page['drive_folder']}")
        if owner_ok:
            row.update(ok=None, code="KEPT_OTHER_VIA",
                       message=f"Page đang chạy bằng via {owner['name']} - giữ nguyên, không ghi đè.")
            results.append(row)
            continue
        if "CREATE_CONTENT" not in tasks:
            row.update(ok=False, code="MISSING_CREATE_CONTENT",
                       message=f"Via {vname} thiếu quyền CREATE_CONTENT trên Page {name} (chỉ có: "
                               f"{', '.join(tasks) or 'không có'}) - không đăng được, không lưu token.")
        elif not ptok:
            row.update(ok=False, code="NO_PAGE_TOKEN", message=f"/me/accounts không trả token cho Page {name}.")
        else:
            try:
                chk = check_page_token_long_lived(pid, ptok, app_id, secret, version, timeout)
            except (urllib.error.URLError, TimeoutError, OSError):
                chk = {"ok": False, "code": "META_NETWORK_ERROR", "message": "Mất mạng khi kiểm chứng token."}
            row.update(ok=chk["ok"], code=chk["code"], message=chk["message"])
            if chk["ok"]:
                if filled:
                    page["page_id"] = pid
                    pages_changed = True
                tokens[pid] = ptok
                for v in vias:  # chuyển Page về via này (via cũ đang lỗi / không còn token)
                    if v["id"] != via["id"] and pid in v["page_ids"]:
                        v["page_ids"].remove(pid)
                if pid not in via["page_ids"]:
                    via["page_ids"].append(pid)
                db.set_state(_meta_key(pid), json.dumps({
                    "long_lived": True, "expires_at": 0, "via_id": via["id"],
                    "data_access_expires_at": chk.get("data_access_expires_at", 0),
                    "tasks": tasks, "checked_at": db.now_iso()}, ensure_ascii=False))
                db.set_state(f"page_token_bad:{page['drive_folder']}", "")
                db.set_state(f"token_state:{page['drive_folder']}", json.dumps(
                    {"state": "VALID", "message": chk["message"], "checked_at": db.now_iso()}, ensure_ascii=False))
        if not row["ok"]:
            row["filled_id"] = False  # không tự điền page_id khi không nhận token
        results.append(row)

    # Page via này từng giữ mà nay không còn trong /me/accounts: via mất vai trò trên Page đó
    lost = []
    for p in _folders_of([pid for pid in via["page_ids"] if pid not in seen]):
        db.set_state(f"page_token_bad:{p['drive_folder']}",
                     f"Via {vname} không còn quản lý Page {p.get('page_name')} (không có trong /me/accounts). "
                     "Cấp lại vai trò cho via rồi đổi token lại, hoặc đổi token bằng via khác đang quản lý Page này.")
        lost.append(p.get("page_name") or p["drive_folder"])

    saved = [r for r in results if r["ok"]]
    if pages_changed:
        cfg.save_pages(pages)
    if saved:
        cfg.save_tokens(tokens)
    via.update(last_exchange_at=db.now_iso(), problem="", user_expires_at=user_exp,
               data_access_expires_at=user_dae or via.get("data_access_expires_at"),
               last_result={"saved": len(saved), "rejected": len([r for r in results if r["ok"] is False]),
                            "kept": len([r for r in results if r["ok"] is None]), "unmatched": len(unmatched)})
    if not user_dae:
        daes = [int((token_meta(r["page_id"]) or {}).get("data_access_expires_at") or 0) for r in saved]
        if daes:
            via["data_access_expires_at"] = max(daes)
    save_vias(vias)
    log.info("TOKEN_EXCHANGE_DONE via=%s saved=%s rejected=%s unmatched=%s", via["id"], len(saved),
             via["last_result"]["rejected"], len(unmatched))
    kept = via["last_result"]["kept"]
    return {"ok": True, "code": "DONE", "via": vname,
            "message": f"Via {vname}: lưu {len(saved)} token Page dài hạn; từ chối {via['last_result']['rejected']}"
                       + (f"; giữ nguyên {kept} Page của via khác" if kept else "")
                       + f"; {len(unmatched)} Page Facebook không khớp Page nào trong app.",
            "results": results, "unmatched": unmatched, "lost": lost}


# ---------------- tình trạng token 1 Page ----------------
def page_token_info(page: dict[str, Any], vias: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Cho màn Quản lý Page / Cài đặt Page (không chứa token). level: OK / WARN / ERROR / NONE."""
    pid = str(page.get("page_id") or "")
    has = bool(pid and cfg.load_tokens().get(pid))
    bad = db.get_state(f"page_token_bad:{page['drive_folder']}") or ""
    m = token_meta(pid) if pid else None
    v = via_of_page(pid, vias)
    info: dict[str, Any] = {"has_token": has, "long_lived": bool(m and m.get("long_lived")),
                            "via_id": v["id"] if v else None, "via_name": v["name"] if v else None,
                            "data_access_expires_at": None, "days_left": None}
    if not has:
        info.update(level="NONE", message="Chưa có token. Vào Cài đặt > Token theo via, bấm Thêm token của via quản lý Page này.")
        return info
    if bad:
        info.update(level="ERROR", message=bad)
        return info
    if v and v.get("problem"):
        info.update(level="ERROR", message=f"Via {v['name']}: {v['problem']}")
        return info
    if not info["long_lived"]:
        info.update(level="WARN", message="Token chưa được kiểm chứng là dài hạn (dán tay kiểu cũ). "
                                          "Đổi token qua via để chắc token không hết hạn sau 1-2 giờ.")
        return info
    dae = int(m.get("data_access_expires_at") or 0)
    if dae:
        left = (datetime.fromtimestamp(dae, db.VN_TZ) - datetime.now(db.VN_TZ)).days
        info.update(data_access_expires_at=_date(dae), days_left=left)
        if left < 0:
            info.update(level="ERROR", message=f"Quyền đọc dữ liệu đã hết ngày {info['data_access_expires_at']} "
                                               "(khoảng 90 ngày không tương tác với app). Đăng nhập lại Facebook bằng via, "
                                               "cấp lại quyền cho app rồi đổi token lại.")
            return info
        if left <= DATA_ACCESS_WARN_DAYS:
            info.update(level="WARN", message=f"Token dài hạn. Quyền đọc dữ liệu hết ngày {info['data_access_expires_at']} "
                                              f"(còn {left} ngày) - nên đăng nhập lại và đổi token trước ngày đó.")
            return info
    info.update(level="OK", message="Token dài hạn (không hết hạn)" +
                (f"; quyền đọc dữ liệu tới {info['data_access_expires_at']}." if dae else "."))
    return info
