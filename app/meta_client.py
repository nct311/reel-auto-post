"""Gọi Meta Graph API chính thức. Phase 0 chỉ có kiểm tra token (đọc thông tin Page).

Token không bao giờ được ghi log hay trả về giao diện.
"""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from .logs import log

GRAPH_HOST = "https://graph.facebook.com"


def _get(path: str, params: dict[str, str], timeout: int) -> tuple[int, dict[str, Any]]:
    url = f"{GRAPH_HOST}/{path}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers={"User-Agent": "ReelsAutoPoster/phase0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            body = json.loads(e.read().decode("utf-8"))
        except Exception:
            body = {}
        return e.code, body


def check_page_token(page_id: str, token: str, graph_version: str = "v27.0",
                     timeout: int = 30) -> dict[str, Any]:
    """Gọi /me bằng token Page: token hợp lệ thì /me chính là Page đó."""
    if not page_id:
        return {"ok": False, "code": "PAGE_NO_ID", "message": "Page chưa có page_id."}
    if not token:
        return {"ok": False, "code": "TOKEN_MISSING", "message": "Chưa có token cho Page này."}
    try:
        status, body = _get(f"{graph_version}/me", {"fields": "id,name", "access_token": token}, timeout)
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        log.warning("META_NETWORK_ERROR page=%s %s", page_id, e)
        return {"ok": False, "code": "META_NETWORK_ERROR",
                "message": "Không kết nối được Meta (mất mạng hoặc bị chặn). Kiểm tra mạng rồi thử lại."}
    if status == 200 and body.get("id"):
        if str(body["id"]) != str(page_id):
            return {"ok": False, "code": "TOKEN_WRONG_PAGE",
                    "message": f"Token này thuộc '{body.get('name')}' (ID {body['id']}), không phải Page {page_id}. "
                               "Lấy đúng token Page trong /me/accounts."}
        return {"ok": True, "code": "TOKEN_OK", "message": f"Token hợp lệ - {body.get('name')}",
                "name": body.get("name")}
    err = body.get("error") or {}
    code = err.get("code")
    if code == 190:
        tcode, msg = token_error_reason(err)
        return {"ok": False, "code": "TOKEN_INVALID_190", "reason": tcode, "message": msg}
    if status == 429 or code in (4, 17, 32, 613):
        return {"ok": False, "code": "META_RATE_LIMIT",
                "message": "Meta đang giới hạn tốc độ. Chờ ít nhất 60 phút rồi kiểm tra lại."}
    if code == 2500 or "version" in str(err.get("message", "")).lower():
        return {"ok": False, "code": "META_BAD_VERSION",
                "message": f"Meta không nhận phiên bản Graph API '{graph_version}'. Kiểm tra mục graph_version trong Cài đặt."}
    log.warning("META_TOKEN_CHECK_FAILED page=%s status=%s code=%s", page_id, status, code)
    return {"ok": False, "code": "META_ERROR",
            "message": f"Meta trả lỗi {status} (mã {code}): {err.get('message', 'không rõ')}"}


REDO_EXCHANGE = "Vào Cài đặt > Token Page dài hạn, làm lại bước đổi token."
REDO_LOWER = "vào Cài đặt > Token Page dài hạn, làm lại bước đổi token."


def token_error_reason(err: dict[str, Any]) -> tuple[str, str]:
    """Phân loại lỗi 190 theo error_subcode / nội dung Meta trả về, để báo đúng lý do token chết."""
    sub = err.get("error_subcode")
    text = str(err.get("message", "")).lower()
    if "data access" in text:
        return ("TOKEN_DATA_ACCESS_EXPIRED",
                "Quyền đọc dữ liệu của app đã hết (khoảng 90 ngày không tương tác với app). "
                "Đăng nhập lại Facebook, cấp lại quyền cho app rồi " + REDO_LOWER)
    if sub == 460 or "password" in text:
        return ("TOKEN_PASSWORD_CHANGED",
                "Token Page chết vì tài khoản Facebook quản trị đã đổi mật khẩu (hoặc phiên đăng nhập bị Facebook hủy). "
                + REDO_EXCHANGE)
    if sub == 458 or "not authorized application" in text or "has not authorized" in text:
        return ("TOKEN_APP_REMOVED",
                "Token Page chết vì tài khoản quản trị đã gỡ app hoặc thu hồi quyền của app. "
                "Cấp lại quyền cho app rồi " + REDO_LOWER)
    if "role" in text or "admin" in text:
        return ("TOKEN_ROLE_LOST",
                "Token Page chết vì tài khoản lấy token không còn vai trò quản lý Page này. "
                "Cấp lại vai trò trên Page rồi " + REDO_LOWER)
    if sub == 463 or "expired" in text:
        return ("TOKEN_EXPIRED",
                "Token này là token ngắn hạn và đã hết hạn. " + REDO_EXCHANGE)
    return ("TOKEN_INVALID",
            f"Meta báo token không còn hợp lệ (mã 190{'/' + str(sub) if sub else ''}): {err.get('message', '')} "
            + REDO_EXCHANGE)


# ---------------- đổi token dài hạn (chạy phía server, cần App Secret) ----------------
def exchange_long_lived(app_id: str, app_secret: str, short_token: str, version: str,
                        timeout: int) -> tuple[int, dict[str, Any]]:
    return _get(f"{version}/oauth/access_token",
                {"grant_type": "fb_exchange_token", "client_id": app_id, "client_secret": app_secret,
                 "fb_exchange_token": short_token}, timeout)


def app_credentials_check(app_id: str, app_secret: str, version: str, timeout: int) -> tuple[int, dict[str, Any]]:
    """Kiểm App ID + App Secret có khớp nhau: xin App Access Token (grant_type=client_credentials, tài liệu
    Meta "App Access Tokens"). Sai secret -> 400 "Error validating client secret". Token trả về không lưu."""
    return _get(f"{version}/oauth/access_token",
                {"grant_type": "client_credentials", "client_id": app_id, "client_secret": app_secret}, timeout)


def me_accounts(user_token: str, version: str, timeout: int) -> tuple[int, dict[str, Any]]:
    """GET /me/accounts, gom đủ các trang kết quả (paging.next)."""
    status, body = _get(f"{version}/me/accounts",
                        {"fields": "id,name,access_token,tasks", "limit": "100", "access_token": user_token}, timeout)
    data = list(body.get("data") or []) if status == 200 else []
    after = ((body.get("paging") or {}).get("cursors") or {}).get("after") if status == 200 else None
    guard = 0
    while status == 200 and (body.get("paging") or {}).get("next") and after and guard < 20:
        guard += 1
        status, body = _get(f"{version}/me/accounts",
                            {"fields": "id,name,access_token,tasks", "limit": "100", "after": after,
                             "access_token": user_token}, timeout)
        if status != 200:
            break
        data += body.get("data") or []
        after = ((body.get("paging") or {}).get("cursors") or {}).get("after")
    return status, ({"data": data} if status == 200 else body)


def debug_token(input_token: str, app_id: str, app_secret: str, version: str,
                timeout: int) -> tuple[int, dict[str, Any]]:
    return _get(f"{version}/debug_token",
                {"input_token": input_token, "access_token": f"{app_id}|{app_secret}"}, timeout)


# ======================================================================
# Phase 4 - đăng Reel: POST /{page-id}/video_reels theo 3 bước start - upload - finish (FR-13).
# Publisher là nơi duy nhất gọi các hàm dưới đây. Token chỉ nằm trong body/header, không trong log.
# ======================================================================
RUPLOAD_HOST = "https://rupload.facebook.com"

TRANSIENT = "TRANSIENT"     # mất mạng, timeout, 5xx, Meta báo lỗi tạm -> thử lại có giới hạn (FR-23)
TOKEN = "TOKEN"             # 190 -> dừng riêng Page, không thử lại (FR-25)
RATE_LIMIT = "RATE_LIMIT"   # 429 / mã rate-limit -> tạm dừng Page >= 60 phút (FR-26)
PERMANENT = "PERMANENT"     # lỗi dữ liệu / quyền -> FAILED, không thử lại

RATE_LIMIT_CODES = {4, 17, 32, 613, 80001, 80002, 80005, 368}
TOKEN_CODES = {190, 102, 463, 467}


class GraphError(Exception):
    def __init__(self, kind: str, code: str, message: str, http_status: int | None = None,
                 meta_code: Any = None, subcode: Any = None):
        super().__init__(message)
        self.kind, self.code, self.message = kind, code, message
        self.http_status, self.meta_code, self.subcode = http_status, meta_code, subcode


def object_not_ready(e: GraphError) -> bool:
    """Meta trả (#100, subcode 33) "Object with ID ... does not exist" khi bài vừa đăng chưa xử lý xong
    (gặp thật 09/12/2026: comment gửi 8 giây sau khi Reel lên). Với bài app vừa đăng thì đây là "chưa sẵn sàng",
    không phải lỗi vĩnh viễn -> chờ rồi thử comment lại."""
    return e.meta_code == 100 and (e.subcode == 33 or "does not exist" in (e.message or ""))


def _classify(status: int, body: dict[str, Any]) -> GraphError:
    err = body.get("error") or {}
    code, sub = err.get("code"), err.get("error_subcode")
    msg = str(err.get("message") or "không rõ")
    if code in TOKEN_CODES:
        return GraphError(TOKEN, "TOKEN_INVALID_190",
                          "Token Page hết hạn hoặc bị thu hồi (mã 190). Lấy token mới rồi dán vào Cài đặt Page.",
                          status, code)
    if status == 429 or code in RATE_LIMIT_CODES:
        return GraphError(RATE_LIMIT, "META_RATE_LIMIT",
                          f"Meta đang giới hạn tốc độ (mã {code}). Page này tạm dừng ít nhất 60 phút.", status, code)
    if status >= 500 or err.get("is_transient") or code in (1, 2):
        return GraphError(TRANSIENT, "META_TEMPORARY", f"Meta lỗi tạm thời ({status}, mã {code}): {msg}", status, code)
    if code == 12:
        return GraphError(PERMANENT, "META_DEPRECATED_ENDPOINT",
                          f"Meta báo endpoint/ID kiểu cũ (mã 12) - ID bài không đúng dạng {{page_id}}_{{post_id}}. Meta: {msg}",
                          status, code)
    if code in (10, 200, 210, 230) or (isinstance(code, int) and 200 <= code < 300):
        return GraphError(PERMANENT, "META_PERMISSION",
                          "Token thiếu quyền đăng (cần pages_manage_posts, pages_read_engagement) "
                          f"hoặc tài khoản không có quyền quản lý Page. Meta: {msg}", status, code)
    return GraphError(PERMANENT, "META_ERROR", f"Meta từ chối ({status}, mã {code}/{sub}): {msg}", status, code, sub)


def _request(method: str, url: str, *, data: bytes | None = None, headers: dict[str, str] | None = None,
             timeout: int) -> dict[str, Any]:
    h = {"User-Agent": "ReelsAutoPoster/phase4", **(headers or {})}
    req = urllib.request.Request(url, data=data, headers=h, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode("utf-8") or "{}"
            return json.loads(raw)
    except urllib.error.HTTPError as e:
        try:
            body = json.loads(e.read().decode("utf-8"))
        except Exception:
            body = {}
        raise _classify(e.code, body) from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise GraphError(TRANSIENT, "META_NETWORK_ERROR",
                         f"Không kết nối được Meta (mất mạng / timeout): {type(e).__name__}") from None
    except json.JSONDecodeError:
        raise GraphError(TRANSIENT, "META_BAD_RESPONSE", "Meta trả về dữ liệu không đọc được.") from None


def _post_form(path: str, params: dict[str, Any], timeout: int) -> dict[str, Any]:
    body = urllib.parse.urlencode({k: v for k, v in params.items() if v is not None}).encode("utf-8")
    return _request("POST", f"{GRAPH_HOST}/{path}", data=body,
                    headers={"Content-Type": "application/x-www-form-urlencoded"}, timeout=timeout)


def reels_start(page_id: str, token: str, version: str, timeout: int) -> dict[str, str]:
    r = _post_form(f"{version}/{page_id}/video_reels", {"upload_phase": "start", "access_token": token}, timeout)
    if not r.get("video_id"):
        raise GraphError(TRANSIENT, "META_BAD_RESPONSE", "Bước start không trả video_id.")
    return {"video_id": str(r["video_id"]), "upload_url": str(r.get("upload_url") or "")}


def reels_upload(video_id: str, token: str, version: str, file_path: str, timeout: int,
                 upload_url: str = "") -> None:
    size = os.path.getsize(file_path)
    url = upload_url or f"{RUPLOAD_HOST}/video-upload/{version}/{video_id}"
    with open(file_path, "rb") as f:
        data = f.read()
    r = _request("POST", url, data=data, timeout=timeout,
                 headers={"Authorization": f"OAuth {token}", "offset": "0", "file_size": str(size),
                          "Content-Type": "application/octet-stream"})
    if r.get("success") is not True:
        raise GraphError(TRANSIENT, "META_UPLOAD_INCOMPLETE", "Tải video lên Meta chưa xong (upload không báo success).")


def reels_finish(page_id: str, video_id: str, token: str, version: str, description: str, timeout: int,
                 ai_label: bool) -> dict[str, Any]:
    params = {"upload_phase": "finish", "video_id": video_id, "video_state": "PUBLISHED",
              "description": description, "access_token": token}
    if ai_label:
        params["is_ai_generated"] = "true"  # mục 9 - chưa kiểm chứng, phải xác nhận trên Reel test
    r = _post_form(f"{version}/{page_id}/video_reels", params, timeout)
    if r.get("success") is not True:
        raise GraphError(TRANSIENT, "META_FINISH_UNCONFIRMED", "Bước finish không báo success.")
    return r


def video_status(video_id: str, token: str, version: str, timeout: int) -> dict[str, Any]:
    """Đọc lại video để đối chiếu (FR-24): status + post_id nếu Meta đã tạo bài."""
    q = urllib.parse.urlencode({"fields": "status,post_id,permalink_url,published,privacy", "access_token": token})
    return _request("GET", f"{GRAPH_HOST}/{version}/{video_id}?{q}", timeout=timeout)


def page_reel_ids(page_id: str, token: str, version: str, timeout: int, limit: int = 25) -> list[str]:
    """GET /{page-id}/video_reels - danh sách Reel của Page (chỉ đọc), để xác nhận video vừa đăng là Reel."""
    q = urllib.parse.urlencode({"fields": "id", "limit": limit, "access_token": token})
    r = _request("GET", f"{GRAPH_HOST}/{version}/{page_id}/video_reels?{q}", timeout=timeout)
    return [str(x.get("id")) for x in r.get("data") or [] if x.get("id")]


def page_stories(page_id: str, token: str, version: str, timeout: int, limit: int = 10) -> list[dict[str, Any]]:
    """GET /{page-id}/stories - Tin của Page (chỉ đọc). App KHÔNG bao giờ đăng Tin; dùng để phát hiện
    Facebook tự chia sẻ Reel sang Tin (gặp thật 09-10/12/2026: Tin dạng ảnh xuất hiện ~3 giây sau Reel)."""
    q = urllib.parse.urlencode({"limit": limit, "access_token": token})
    r = _request("GET", f"{GRAPH_HOST}/{version}/{page_id}/stories?{q}", timeout=timeout)
    return list(r.get("data") or [])


MIN_GRAPH_VERSION = 27
FULL_POST_ID = re.compile(r"^\d+_\d+$")


def graph_version_at_least(version: str) -> str:
    """Không bao giờ dùng Graph API cũ hơn v27.0 cho comment (bản cũ từng gây lỗi #12)."""
    m = re.match(r"^v(\d+)\.(\d+)$", str(version or ""))
    return version if m and int(m.group(1)) >= MIN_GRAPH_VERSION else f"v{MIN_GRAPH_VERSION}.0"


def full_post_id(page_id: str, post_id: str | None, video_id: str | None = None) -> str:
    """ID bài đầy đủ {page_id}_{id} để đăng comment. post_id trần (Meta trả ở GET /{video_id}?fields=post_id)
    bị Graph hiểu là 'status' kiểu cũ -> lỗi (#12) singular statuses API is deprecated."""
    page_id = str(page_id or "")
    p = str(post_id or "")
    if p.startswith("video:"):
        p = ""
    if p and "_" in p:
        return p if p.split("_", 1)[0] == page_id else f"{page_id}_{p.split('_', 1)[1]}"
    if p:
        return f"{page_id}_{p}"
    return f"{page_id}_{video_id}" if video_id else ""


def post_comment(object_id: str, token: str, version: str, message: str, timeout: int) -> str:
    """POST /v27.0/{page_id}_{post_id}/comments, body message=..., token Page. Không gọi /statuses, không POST /{id}."""
    if not FULL_POST_ID.match(str(object_id)):
        raise GraphError(PERMANENT, "COMMENT_BAD_TARGET",
                         f"ID bài '{object_id}' không đúng dạng {{page_id}}_{{post_id}} - không đăng comment.")
    r = _post_form(f"{graph_version_at_least(version)}/{object_id}/comments",
                   {"message": message, "access_token": token}, timeout)
    if not r.get("id"):
        raise GraphError(TRANSIENT, "META_BAD_RESPONSE", "Đăng comment không trả id.")
    return str(r["id"])


def first_comment(object_id: str, token: str, version: str, timeout: int) -> str | None:
    """Đọc comment cấp 1 đầu tiên của Reel (cũ nhất trước) - Graph API: GET /{object-id}/comments
    với filter=toplevel, order=chronological. Chỉ ĐỌC; Graph API không có lệnh ghim comment."""
    q = urllib.parse.urlencode({"filter": "toplevel", "order": "chronological", "limit": "1",
                                "fields": "id", "access_token": token})
    r = _request("GET", f"{GRAPH_HOST}/{graph_version_at_least(version)}/{object_id}/comments?{q}", timeout=timeout)
    data = r.get("data") or []
    return str(data[0]["id"]) if data and data[0].get("id") else None


def same_comment(a: str | None, b: str | None) -> bool:
    """Meta có thể trả id dạng '<post>_<comment>' hoặc chỉ '<comment>' -> so phần cuối."""
    if not a or not b:
        return False
    return a == b or a.rsplit("_", 1)[-1] == b.rsplit("_", 1)[-1]
