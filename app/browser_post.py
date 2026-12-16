"""Đăng Reel qua trình duyệt để có giỏ hàng (12/12/2026) - chỉ cho Page chủ shop tự bật.

Vì sao: tài liệu Meta (Reels Publishing API, Page /video_reels, Video node) không có tham số gắn thẻ sản phẩm /
giỏ hàng cho Reel của Page - chỉ có place và collaborators. Giỏ hàng chỉ có khi đăng trên giao diện Facebook.

Cách làm: Chrome (hoặc Edge) với hồ sơ trình duyệt RIÊNG cho từng via (data/browser_profiles/<via_id>). Chủ shop
tự đăng nhập Facebook vào hồ sơ đó 1 lần (nút "Mở Facebook để đăng nhập") - tool không bao giờ gõ mật khẩu, không
lưu mật khẩu. Lúc đăng: mở khung đăng Reel của Page -> tải clip -> dán caption -> chờ Facebook quét link và hiện gợi
ý giỏ hàng -> bấm chọn -> bấm Đăng. Mỗi bước chụp ảnh màn hình (logs/browser_shots/<job>/).

An toàn:
- Không thấy gợi ý giỏ hàng / chưa đăng nhập / giao diện lạ: KHÔNG bấm Đăng, trả lỗi -> publisher đăng qua API như
  cũ và Lịch sử ghi rõ lý do (không bao giờ báo đã gắn giỏ khi chưa gắn).
- Facebook hiện kiểm tra tài khoản (checkpoint / captcha / xác minh): dừng ngay, không tìm cách vượt qua.
- Đã bấm Đăng thì không đăng lại qua API (tránh 2 Reel); chưa xác nhận được thì để chủ shop kiểm tra.
"""
from __future__ import annotations

import re
import threading
import time
from pathlib import Path
from typing import Any, Callable

from . import config as cfg
from . import db
from .logs import log

CART_RE = re.compile(r"giỏ hàng|gắn thẻ sản phẩm|thẻ sản phẩm|thêm sản phẩm|liên kết sản phẩm|"
                     r"tag products?|add products?|shopping", re.I)
NEXT_RE = re.compile(r"^\s*(Tiếp|Tiếp tục|Next)\s*$", re.I)
POST_RE = re.compile(r"^\s*(Đăng|Đăng ngay|Chia sẻ|Chia sẻ ngay|Share|Share now|Publish|Post)\s*$", re.I)
DONE_RE = re.compile(r"đã đăng|đã được đăng|đã chia sẻ|đang đăng thước phim|your reel (is|was) (shared|published)|"
                     r"published|shared", re.I)
CHECK_RE = re.compile(r"checkpoint|captcha|xác minh danh tính|xác nhận danh tính|confirm your identity|"
                      r"security check|kiểm tra bảo mật", re.I)
# Thử thách xác minh của Facebook (chọn hình / mã 2 bước / xác nhận danh tính): tool CHỈ nhận ra để dừng và chờ
# chủ shop tự làm trên cửa sổ Chrome - không giải hộ, không nhập mã, không bấm Xác nhận hộ.
CHALLENGE_URL_RE = re.compile(r"checkpoint|two_step_verification|two_factor|/authentication|captcha|"
                              r"login/identify|/recover|confirmemail|login_approvals", re.I)
CHALLENGE_TEXT_RE = re.compile(r"chọn tất cả hình ảnh|select all images|mã xác thực|mã đăng nhập|"
                               r"xác thực 2 yếu tố|xác thực hai yếu tố|two-factor|authentication code|"
                               r"kiểm tra thông báo|check your notifications|phê duyệt đăng nhập|approve (this )?login", re.I)
DEFAULT_URL = "https://business.facebook.com/latest/reels_composer/?asset_id={page_id}"
# 16/12/2026 (chủ shop chốt, theo ảnh mẫu): đăng trên facebook.com - via chuyển sang Page rồi mở "Tạo thước phim"
FB_HOME = "https://www.facebook.com/"
FB_REEL_CREATE = "https://www.facebook.com/reels/create/"
SWITCH_RE = re.compile(r"^\s*(Chuyển ngay|Chuyển|Chuyển sang Trang|Switch now|Switch|Switch to Page)\s*$", re.I)
# 13/12/2026: biểu ngữ sản phẩm (liên kết tiếp thị) - theo đúng chữ chủ shop thấy trên giao diện Facebook.
# Giao diện chưa kiểm chứng bằng tool -> mỗi bước chụp ảnh; không thấy đúng chữ thì báo lỗi, không bấm bừa.
AFFIL_RE = re.compile(r"liên kết tiếp thị|tạo biểu ngữ sản phẩm|affiliate link|product banner", re.I)
CUSTOM_RE = re.compile(r"^\s*(Tùy chỉnh|Tuỳ chỉnh|Customi[sz]e)\s*$", re.I)
DIALOG_RE = re.compile(r"Thêm liên kết sản phẩm|Add product link", re.I)
URL_LABEL_RE = re.compile(r"^\s*(URL|Liên kết|Link)\b", re.I)
NAME_LABEL_RE = re.compile(r"Tên liên kết|Link name|Tên hiển thị", re.I)
VALID_RE = re.compile(r"hợp lệ|đã xác minh|valid|verified", re.I)
INVALID_RE = re.compile(r"không hợp lệ|không được hỗ trợ|không thể dùng|invalid|not supported", re.I)
SAVE_RE = re.compile(r"^\s*(Lưu|Save)\s*$", re.I)
# khung đăng Reel 12/2026: không còn ô chọn file sẵn trên trang - phải bấm "Thêm video" để Facebook mở hộp chọn file
ADD_VIDEO_RE = re.compile(r"^\s*(Thêm video|Tải video lên|Add video|Upload video)\b", re.I)
UPLOAD_MENU_RE = re.compile(r"tải lên từ (máy tính|thiết bị)|upload from (computer|device)|chọn tệp|select file", re.I)
COMPOSER_RE = re.compile(r"Tạo thước phim|Create reel|File phương tiện|Chi tiết về thước phim", re.I)
UPLOADING_RE = re.compile(r"đang tải lên|đang xử lý|uploading|processing", re.I)
# chữ tiến trình "Đang tải lên 95%" (không lấy số % khác trên trang, vd "Link giảm 20%" trong caption)
PROGRESS_RE = re.compile(r"(đang tải lên|uploading)\s*:?\s*\d{1,3}\s?%", re.I)
CAPTION_LABEL_RE = re.compile(r"^\s*(Mô tả|Description)\b", re.I)
CAPTION_PH_RE = re.compile(r"Cho người xem biết|mô tả thước phim|Describe your reel|Tell viewers", re.I)
URL_PH_RE = re.compile(r"URL|https?://|Dán liên kết|Nhập liên kết|Paste (a )?link|Enter (a )?link", re.I)
LINK_NAME = "Link giảm 20%"
AI_RE = re.compile(r"Thêm nhãn AI|nhãn AI|AI label|Add AI label", re.I)
AI_STEP = {"kind": "ai_label", "role": "switch", "label": "Thêm nhãn AI", "placeholder": "", "text": "", "dialog": "",
           "tag": "", "title": "", "near": "", "editable": False}
PRODUCT_ADDED_RE = re.compile(r"Đã thêm sản phẩm liên kết tiếp thị|affiliate product(s)? added", re.I)

# lỗi TRƯỚC khi bấm Đăng -> publisher đăng qua API thay thế
NOT_LOGGED_IN = "FB_NOT_LOGGED_IN"
CHECKPOINT = "FB_CHECKPOINT"
NO_CART = "CART_SUGGESTION_NOT_FOUND"
UI_CHANGED = "FB_UI_NOT_FOUND"
NO_BROWSER = "BROWSER_NOT_AVAILABLE"
NO_LIB = "BROWSER_LIB_MISSING"
# biểu ngữ sản phẩm (không chặn đăng, trừ khi Page đặt "dừng")
NO_AFFIL = "BANNER_PROMPT_NOT_FOUND"
LINK_NOT_OK = "BANNER_LINK_NOT_VERIFIED"
BANNER_UI = "BANNER_UI_NOT_FOUND"
BANNER_STOP = "BANNER_FAILED_PAGE_STOPS"
# lỗi SAU khi bấm Đăng -> không đăng lại
UNCONFIRMED = "BROWSER_POST_UNCONFIRMED"
# mẫu thao tác / dừng ở bước caption (16/12/2026) - TRƯỚC khi bấm Đăng
TPL_STEP = "TEMPLATE_STEP_NOT_FOUND"
AI_MISSING = "AI_LABEL_SWITCH_NOT_FOUND"      # không thấy / không bật được công tắc "Thêm nhãn AI": KHÔNG đăng bài
USER_CANCEL = "BROWSER_USER_CANCELLED"
WAIT_TIMEOUT = "BROWSER_WAIT_USER_TIMEOUT"

REASON = {
    AI_MISSING: "không thấy (hoặc không bật được) công tắc \"Thêm nhãn AI\" ở màn hình Chia sẻ - tool không đăng bài này",
    TPL_STEP: "không làm được 1 bước trong mẫu thao tác của Page (giao diện Facebook có thể đã đổi - làm lại thao tác mẫu)",
    USER_CANCEL: "dừng ở bước caption chờ bạn thao tác tiếp, bài này đã dừng",
    WAIT_TIMEOUT: "dừng ở bước caption chờ bạn thao tác tiếp nhưng hết thời gian chờ, bài này đã dừng",
    NOT_LOGGED_IN: "via chưa đăng nhập Facebook trong hồ sơ trình duyệt của tool (bấm Mở Facebook để đăng nhập "
                   "hoặc dán cookie của via trong Cài đặt Page)",
    "BROWSER_PROFILE_LOCKED": "hồ sơ trình duyệt của via đang bị một cửa sổ Chrome cũ của tool giữ - đóng cửa sổ đó rồi thử lại",
    CHECKPOINT: "Facebook đang yêu cầu kiểm tra tài khoản - tool dừng, không vượt qua; mở Facebook xử lý tay",
    NO_CART: "Facebook không hiện gợi ý giỏ hàng cho link trong caption sau thời gian chờ",
    UI_CHANGED: "không tìm thấy nút / ô cần thao tác trên giao diện Facebook (giao diện có thể đã đổi)",
    NO_BROWSER: "máy không mở được Chrome / Chromium đóng kèm / Edge để đăng qua trình duyệt (bản cài thiếu Chromium thì "
                "tải bản Setup mới cài đè)",
    NO_AFFIL: "đã dán link Shopee chính vào caption nhưng Facebook không nhận diện link: không nhảy ra giỏ hàng / biểu ngữ "
              "sản phẩm, không hiện nút Tùy chỉnh bên trái khung đăng Reel (tool không tự đổi sang link rút gọn)",
    LINK_NOT_OK: "nhập link Shopee chính vào ô URL nhưng không thấy dấu tích xanh xác nhận link hợp lệ",
    BANNER_UI: "không tìm thấy nút / ô để gắn biểu ngữ sản phẩm trên giao diện Facebook (đã tìm theo chữ hiển thị)",
    BANNER_STOP: "chưa gắn được biểu ngữ sản phẩm và Page đặt \"dừng hẳn\" khi lỗi đăng qua trình duyệt",
    NO_LIB: "bản cài chưa có thư viện điều khiển trình duyệt (Playwright) - tải bản Setup mới cài đè để dùng đăng qua "
            "trình duyệt (nút Cập nhật trong app chỉ thay code, không cài thêm thư viện)",
}

_locks: dict[str, threading.Lock] = {}
_login: dict[str, dict[str, Any]] = {}


def enabled(page: dict[str, Any] | None) -> bool:
    """Mặc định TẮT - chỉ Page chủ shop bật riêng."""
    return bool(page) and page.get("browser_cart") is True


def _lock(via_id: str) -> threading.Lock:
    return _locks.setdefault(via_id, threading.Lock())


def profile_dir(via_id: str) -> Path:
    d = db.DB_PATH.parent / "browser_profiles" / re.sub(r"[^\w.-]", "_", via_id or "none")
    d.mkdir(parents=True, exist_ok=True)
    return d


def via_for_page(page: dict[str, Any]) -> dict[str, Any] | None:
    from . import auth
    pid = str(page.get("page_id") or "")
    return next((v for v in auth.load_vias() if pid in (v.get("page_ids") or [])), None)


def _shots_dir(job_id: str) -> Path:
    d = cfg.LOG_DIR / "browser_shots" / job_id
    d.mkdir(parents=True, exist_ok=True)
    return d


# ---------------- mở trình duyệt (tách ra để test thay bằng trình duyệt giả) ----------------
PROFILE_LOCKED = "BROWSER_PROFILE_LOCKED"
LOGIN_URL = "https://www.facebook.com/"
FB_PAGE_RE = re.compile(r"^https://([a-z0-9-]+\.)*facebook\.com/", re.I)   # chỉ kết luận khi tab đã ở facebook.com


def bundled_browsers() -> Path | None:
    """Chromium đóng kèm bản Setup (python/ms-playwright). Bản cập nhật trong app không có thư mục này."""
    import sys
    d = Path(sys.executable).resolve().parent / "ms-playwright"
    return d if d.is_dir() and any(d.glob("chromium-*")) else None


def _free_stale_lock(via_id: str) -> bool:
    """Chrome để lại file khóa khi bị tắt ngang. Xóa được = không còn tiến trình nào giữ hồ sơ (an toàn);
    không xóa được = hồ sơ đang bị một cửa sổ Chrome cũ của tool giữ -> False."""
    d = profile_dir(via_id)
    for name in ("lockfile", "SingletonLock", "SingletonCookie", "SingletonSocket"):
        f = d / name
        if f.exists() or f.is_symlink():
            try:
                f.unlink()
            except OSError:
                return False
    return True


def _launch(pw: Any, via_id: str, headless: bool = False) -> Any:
    """Chrome trên máy trước (đủ bộ giải mã video), rồi Chromium đóng kèm bản Setup, rồi Edge."""
    import os
    bb = bundled_browsers()
    if bb and not os.environ.get("PLAYWRIGHT_BROWSERS_PATH"):
        os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(bb)
    if not _free_stale_lock(via_id):
        raise RuntimeError(f"{PROFILE_LOCKED}: hồ sơ trình duyệt của via đang bị một cửa sổ Chrome cũ của tool giữ - "
                           "đóng cửa sổ đó (hoặc tắt chrome.exe chạy hồ sơ này trong Task Manager) rồi bấm lại")
    errs: list[str] = []
    for ch in ("chrome", "chromium", "msedge"):   # "chromium" = bản đóng kèm (chạy được cả có / không hiện cửa sổ)
        if ch == "chromium" and not bb:
            continue
        try:
            return pw.chromium.launch_persistent_context(str(profile_dir(via_id)), channel=ch, headless=headless,
                                                         viewport={"width": 1280, "height": 900}, locale="vi-VN",
                                                         timeout=60000)
        except Exception as e:  # thử trình duyệt kế
            msg = str(e)
            if re.search(r"already in use|ProcessSingleton|profile.*(lock|in use)|SingletonLock", msg, re.I):
                raise RuntimeError(f"{PROFILE_LOCKED}: hồ sơ trình duyệt của via đang được một tiến trình Chrome khác dùng - "
                                   "đóng cửa sổ Chrome của tool rồi bấm lại") from None
            errs.append(f"{'chromium đóng kèm' if ch == 'chromium' else ch}: {type(e).__name__}")
    hint = "" if bb else " Bản cài chưa có Chromium đóng kèm - tải bản Setup mới cài đè (nút Cập nhật trong app không cài trình duyệt)."
    raise RuntimeError(f"{NO_BROWSER}: không mở được Chrome / Chromium / Edge ({'; '.join(errs)}).{hint}")


def available() -> bool:
    import importlib.util
    return importlib.util.find_spec("playwright") is not None


def _playwright() -> Any:
    from playwright.sync_api import sync_playwright
    return sync_playwright()


playwright_factory: Callable[[], Any] = _playwright


# ---------------- đăng nhập 1 lần cho via ----------------
def login_status(via_id: str) -> dict[str, Any]:
    st = _login.get(via_id) or {}
    saved = db.get_state(f"browser_login:{via_id}")
    return {"open": bool(st.get("open")), "logged_in_at": saved or "", "message": st.get("message", ""),
            "window_logged": bool(st.get("logged")), "state": st.get("state", ""),
            "method": db.get_state(f"browser_login_method:{via_id}") or "",
            "logged_out_at": "" if saved else (db.get_state(f"browser_logout:{via_id}") or ""),
            "logout_reason": "" if saved else (db.get_state(f"browser_logout_reason:{via_id}") or ""),
            "checked_at": db.get_state(f"browser_checked:{via_id}") or "",
            "checking": bool(_checking.get(via_id))}


def _mark_login(via_id: str, method: str, uid: str = "") -> None:
    """Ghi đăng nhập thành công (thời gian ghi sau cùng: lúc giao diện thấy "đã đăng nhập" thì mọi thứ đã lưu xong)."""
    if uid:
        db.set_state(f"browser_uid:{via_id}", uid)
    db.set_state(f"browser_login_method:{via_id}", method)
    db.set_state(f"browser_logout_reason:{via_id}", "")
    db.set_state(f"browser_logout:{via_id}", "")
    db.set_state(f"browser_login:{via_id}", db.now_iso())


def mark_logged_out(via_id: str, reason: str) -> None:
    """Phiên không còn dùng được (hết hạn / Facebook bắt đăng nhập lại / xác minh / chủ shop bấm Đăng xuất):
    trạng thái đổi thành Đã đăng xuất kèm lý do; không đăng qua trình duyệt tới khi đăng nhập lại."""
    if db.get_state(f"browser_login:{via_id}"):
        log.warning("BROWSER_LOGGED_OUT via=%s reason=%s", via_id, reason[:80])
    db.set_state(f"browser_logout_reason:{via_id}", reason)
    db.set_state(f"browser_logout:{via_id}", db.now_iso())
    db.set_state(f"browser_login:{via_id}", "")


R_EXPIRED = "phiên đăng nhập / cookie Facebook trong hồ sơ của via đã hết hạn"
R_NO_SESSION = "hồ sơ trình duyệt của via không còn phiên đăng nhập Facebook"
R_RELOGIN = "Facebook bắt đăng nhập lại (phiên hết hạn hoặc đã đăng xuất trên Facebook)"
R_VERIFY = "Facebook đang yêu cầu xác minh tài khoản - mở Facebook để đăng nhập và tự xác minh"
R_USER = "bạn đã bấm Đăng xuất trong tool"


def _cookie_session(ctx: Any, now: float | None = None) -> tuple[bool, str, str]:
    """Kiểm phiên trong hồ sơ, chỉ đọc cookie trên máy (không mở trang): (còn phiên, lý do nếu không, c_user)."""
    now = time.time() if now is None else now
    ck = {c.get("name"): c for c in ctx.cookies("https://www.facebook.com")}
    need = [ck.get(n) for n in FB_NEED]
    if not all(need):
        return False, R_NO_SESSION, ""
    if any(0 < float(c.get("expires") or -1) < now for c in need):
        return False, R_EXPIRED, ""
    return True, "", str(ck["c_user"].get("value") or "")


_checking: dict[str, bool] = {}


def check_session(via_id: str, online: bool = False, s: dict[str, Any] | None = None) -> dict[str, Any]:
    """Kiểm lại phiên đăng nhập của via. online=False: chỉ đọc cookie trong hồ sơ (mở Cài đặt Page, không vào Facebook).
    online=True (nút Kiểm tra lại): mở facebook.com bằng hồ sơ của via, chỉ đọc trang - không bấm / gõ gì."""
    if (_login.get(via_id) or {}).get("open"):
        return {**login_status(via_id), "ok": True, "message": "Cửa sổ đăng nhập đang mở - chưa kiểm tra lại."}
    if not online and not db.get_state(f"browser_login:{via_id}"):
        return {**login_status(via_id), "ok": True}           # đã đăng xuất / chưa đăng nhập: không cần mở hồ sơ
    if playwright_factory is _playwright and not available():
        return {**login_status(via_id), "ok": False, "message": "Chưa kiểm tra được: " + REASON[NO_LIB] + "."}
    if not _lock(via_id).acquire(blocking=False):
        return {**login_status(via_id), "ok": True, "message": "Via đang đăng bài qua trình duyệt - kiểm tra lại sau."}
    s = s or cfg.load_settings()
    _checking[via_id] = True
    msg, ok = "", True
    try:
        with playwright_factory() as pw:
            ctx = _launch(pw, via_id, headless=True if not online else bool(s.get("browser_headless", False)))
            try:
                alive, why, uid = _cookie_session(ctx)
                if not alive:
                    mark_logged_out(via_id, why)
                elif online:
                    pg = ctx.pages[0] if ctx.pages else ctx.new_page()
                    for extra in list(ctx.pages)[1:]:
                        try:
                            extra.close()
                        except Exception:
                            pass
                    pg.goto(LOGIN_URL, wait_until="commit", timeout=120000)
                    state = _wait_for(lambda: (lambda x: x if x in ("challenge", "login", "logged") else None)(
                        _window_state(ctx)[0]), 45, 2) or "loading"
                    if state == "challenge":
                        mark_logged_out(via_id, R_VERIFY)
                    elif state == "login":
                        mark_logged_out(via_id, R_RELOGIN)
                    elif state == "logged":
                        if not db.get_state(f"browser_login:{via_id}"):
                            _mark_login(via_id, db.get_state(f"browser_login_method:{via_id}") or "window", uid)
                    else:
                        ok, msg = False, "Facebook tải quá lâu - chưa kết luận được, trạng thái giữ nguyên. Thử lại sau."
            finally:
                ctx.close()
        db.set_state(f"browser_checked:{via_id}", db.now_iso())
    except Exception as e:
        ok, msg = False, f"Chưa kiểm tra được phiên đăng nhập ({type(e).__name__}) - trạng thái giữ nguyên."
        log.warning("BROWSER_CHECK_FAIL via=%s %s", via_id, type(e).__name__)
    finally:
        _checking[via_id] = False
        _lock(via_id).release()
    st = login_status(via_id)
    return {**st, "ok": ok, "message": msg or ("Via đã đăng nhập Facebook." if st["logged_in_at"]
                                                 else "Via đã đăng xuất Facebook: " + (st["logout_reason"] or R_NO_SESSION) + ".")}


def logout(via_id: str) -> dict[str, Any]:
    """Đăng xuất via khỏi hồ sơ trình duyệt của tool: xóa cookie Facebook trong hồ sơ trên máy này
    (không vào Facebook, không bấm gì). Lần sau phải đăng nhập lại (mở Facebook hoặc dán cookie)."""
    if (_login.get(via_id) or {}).get("open"):
        return {**login_status(via_id), "ok": False, "message": "Cửa sổ đăng nhập đang mở - đóng cửa sổ đó trước rồi bấm Đăng xuất."}
    if playwright_factory is _playwright and not available():
        return {**login_status(via_id), "ok": False, "message": "Chưa đăng xuất được: " + REASON[NO_LIB] + "."}
    if not _lock(via_id).acquire(blocking=False):
        return {**login_status(via_id), "ok": False, "message": "Via đang đăng bài / kiểm tra qua trình duyệt - chờ xong rồi bấm Đăng xuất."}
    try:
        with playwright_factory() as pw:
            ctx = _launch(pw, via_id, headless=True)
            try:
                ctx.clear_cookies()
                left = any(c.get("name") in FB_NEED for c in ctx.cookies("https://www.facebook.com"))
            finally:
                ctx.close()
        if left:
            return {**login_status(via_id), "ok": False, "message": "Chưa xóa được phiên đăng nhập trong hồ sơ - thử lại."}
        mark_logged_out(via_id, R_USER)
        log.info("BROWSER_LOGOUT via=%s", via_id)
        return {**login_status(via_id), "ok": True, "message": "Đã đăng xuất: đã xóa phiên Facebook trong hồ sơ trình duyệt của via."}
    except Exception as e:
        log.warning("BROWSER_LOGOUT_FAIL via=%s %s", via_id, type(e).__name__)
        return {**login_status(via_id), "ok": False, "message": f"Chưa đăng xuất được ({type(e).__name__})."}
    finally:
        _lock(via_id).release()


WAIT_VERIFY = ("Đang chờ xác minh tài khoản: Facebook yêu cầu xác minh (chọn hình / mã 2 bước / xác nhận danh tính). "
               "Tự làm trên cửa sổ Chrome - tool không giải hộ, không nhập mã, không bấm Xác nhận hộ. Xong tool tự nhận ra.")


def _window_state(ctx: Any) -> tuple[str, str]:
    """('challenge' | 'login' | 'logged' | 'loading', c_user). Thử thách xác minh được ưu tiên: Facebook có thể đặt
    cookie c_user trước khi xác minh xong, nên thấy c_user mà còn ở trang xác minh thì CHƯA tính là đăng nhập."""
    pages = list(ctx.pages)
    if not pages:                 # cửa sổ đã đóng: không kết luận gì thêm
        return "closed", ""
    for pg in pages:
        try:
            url = pg.url or ""
        except Exception:
            url = ""
        if CHALLENGE_URL_RE.search(url) or CHECK_RE.search(url):
            return "challenge", ""
        body = _body_text(pg)[:6000] if pg is pages[-1] else ""
        if body and (CHALLENGE_TEXT_RE.search(body) or CHECK_RE.search(body)):
            return "challenge", ""
    uid = next((str(c.get("value") or "") for c in ctx.cookies("https://www.facebook.com") if c.get("name") == "c_user"), "")
    main = pages[-1]
    try:
        murl = main.url or ""
    except Exception:
        murl = ""
    if not FB_PAGE_RE.search(murl):   # tab trống / đang tải: chưa kết luận (cookie c_user có thể đã có từ trước)
        return "loading", ""
    try:
        on_login = "login" in murl or bool(_visible(main.locator("input[name=pass]")))
    except Exception:
        on_login = False
    if uid and not on_login:
        return "logged", uid
    return ("login" if on_login else "loading"), ""


def _uid_warning(via_id: str, uid: str) -> str:
    """1 via = 1 hồ sơ = 1 tài khoản: cảnh báo khi hồ sơ này đổi tài khoản, hoặc via khác đang dùng cùng tài khoản."""
    if not uid:
        return ""
    old = db.get_state(f"browser_uid:{via_id}") or ""
    if old and old != uid:
        return " ⚠ Hồ sơ của via này trước đây đăng nhập tài khoản Facebook khác - kiểm tra đúng via chưa."
    try:
        from . import auth
        for v in auth.load_vias():
            if v.get("id") != via_id and db.get_state(f"browser_uid:{v.get('id')}") == uid:
                return f" ⚠ Via {v.get('name')} cũng đang đăng nhập cùng tài khoản Facebook này - mỗi via nên là 1 tài khoản riêng."
    except Exception:
        pass
    return ""


def _keep_session(ctx: Any) -> None:
    """Cookie đăng nhập không ghi hạn sẽ mất khi đóng Chrome: đặt lại hạn SESSION_DAYS cho chúng (giá trị giữ nguyên,
    chỉ nằm trong hồ sơ của via)."""
    now = time.time()
    fix = [{**c, "expires": now + SESSION_DAYS * 86400} for c in ctx.cookies("https://www.facebook.com")
           if c.get("name") in ("c_user", "xs", "fr", "datr", "sb") and (c.get("expires") in (None, -1) or c.get("expires", 0) < 0)]
    if fix:
        ctx.add_cookies(fix)


def _session_saved(pw: Any, via_id: str) -> bool:
    try:
        ctx2 = _launch(pw, via_id, headless=True)
        try:
            return any(c.get("name") == "c_user" for c in ctx2.cookies("https://www.facebook.com"))
        finally:
            ctx2.close()
    except Exception:
        return False


def open_login(via_id: str, wait_sec: float = 45) -> dict[str, Any]:
    """Mở cửa sổ Facebook bằng hồ sơ của via để chủ shop TỰ đăng nhập. Tool chỉ theo dõi cookie đăng nhập,
    không đọc / lưu mật khẩu. Cửa sổ ở yên tới khi chủ shop tự đóng hoặc bấm "Đã đăng nhập xong" trong tool.
    Mở lỗi (thiếu thư viện / hồ sơ bị khóa / không khởi động được) thì trả lỗi rõ ngay, không tắt im lặng."""
    if (_login.get(via_id) or {}).get("open"):
        return {"ok": True, "open": True, "message": "Cửa sổ đăng nhập đang mở."}
    if playwright_factory is _playwright and not available():
        return {"ok": False, "code": NO_LIB, "message": "Không mở được: " + REASON[NO_LIB] + "."}
    if not _lock(via_id).acquire(blocking=False):
        return {"ok": False, "code": NO_BROWSER, "message": "Via này đang đăng bài / kiểm tra cookie qua trình duyệt - chờ xong rồi mở lại."}
    ready = threading.Event()
    res: dict[str, Any] = {}
    st = _login[via_id] = {"open": True, "done": False, "message": "Đang mở trình duyệt..."}

    def seen_login(ctx: Any) -> None:
        """Đọc trạng thái cửa sổ (chỉ đọc địa chỉ trang, chữ đang hiện và cookie - không bấm / gõ gì)."""
        state, uid = _window_state(ctx)
        if state == "closed":
            return
        if state != st.get("state"):
            log.info("BROWSER_LOGIN_STATE via=%s state=%s", via_id, state)
        if state == "challenge":
            st["message"] = WAIT_VERIFY
        elif state == "logged":
            if st.get("logged") is not True or st.get("uid") != uid:   # chỉ ghi khi vừa đổi trạng thái
                log.info("BROWSER_LOGIN_OK via=%s", via_id)
                st["message"] = "Via đã đăng nhập Facebook - bấm \"Đã đăng nhập xong\" (hoặc tự đóng cửa sổ) để lưu phiên." \
                                + _uid_warning(via_id, uid)
                st["logged"] = True
                st["uid"] = uid
                _mark_login(via_id, "window")
        elif state == "login":
            st["message"] = "Chưa đăng nhập - tự nhập tài khoản Facebook của via trong cửa sổ Chrome (tool không gõ mật khẩu)."
        st["state"] = state            # đặt sau cùng: lúc báo "logged" thì phiên đã ghi xong

    def run() -> None:
        try:
            with playwright_factory() as pw:
                try:
                    ctx = _launch(pw, via_id)
                except Exception as e:
                    code = PROFILE_LOCKED if str(e).startswith(PROFILE_LOCKED) else NO_BROWSER
                    res.update(ok=False, code=code, message="Không mở được trình duyệt: " + str(e).split(": ", 1)[-1][:300])
                    log.warning("BROWSER_LOGIN_FAIL via=%s code=%s", via_id, code)
                    return
                res.update(ok=True, open=True, message="Đã mở cửa sổ Facebook bằng hồ sơ riêng của via - tự đăng nhập "
                                                       "trong cửa sổ đó (tool không gõ mật khẩu).")
                st["message"] = "Cửa sổ đăng nhập đang mở - đăng nhập Facebook trong cửa sổ đó."
                ready.set()
                try:
                    page = ctx.pages[0] if ctx.pages else ctx.new_page()
                    for extra in list(ctx.pages)[1:]:     # chỉ 1 tab (hồ sơ có thể mở lại tab cũ)
                        try:
                            extra.close()
                        except Exception:
                            pass
                    try:
                        page.bring_to_front()
                    except Exception:
                        pass
                    try:
                        page.goto(LOGIN_URL, wait_until="commit", timeout=120000)
                    except Exception as e:   # Facebook tải chậm: KHÔNG đóng cửa sổ, để chủ shop tải lại
                        st["message"] = (f"Facebook tải chậm ({type(e).__name__}) - cửa sổ vẫn mở, bấm tải lại trang "
                                         "trong cửa sổ rồi đăng nhập.")
                        log.warning("BROWSER_LOGIN_SLOW via=%s %s", via_id, type(e).__name__)
                    while not st.get("done"):
                        try:
                            if not ctx.pages:          # chủ shop đã đóng cửa sổ
                                break
                            seen_login(ctx)
                        except Exception:
                            break                      # trình duyệt đã bị đóng
                        time.sleep(2)
                    try:
                        seen_login(ctx)                # lần cuối trước khi đóng
                        if st.get("logged"):
                            _keep_session(ctx)         # cookie phiên -> có hạn, để đóng Chrome không mất đăng nhập
                    except Exception:
                        pass
                finally:
                    try:
                        ctx.close()                    # phiên đăng nhập nằm lại trong hồ sơ của via
                    except Exception:
                        pass
                if st.get("logged"):                   # mở lại hồ sơ (không hiện cửa sổ, chỉ đọc cookie) xem phiên còn
                    st["saved"] = _session_saved(pw, via_id)
                    if st["saved"] and st.get("uid"):
                        db.set_state(f"browser_uid:{via_id}", st["uid"])
        except Exception as e:
            res.setdefault("ok", False)
            res.setdefault("code", NO_BROWSER)
            res.setdefault("message", f"Không mở được trình duyệt ({type(e).__name__}).")
            st["message"] = f"Cửa sổ đăng nhập lỗi ({type(e).__name__})."
            log.warning("BROWSER_LOGIN_FAIL via=%s %s", via_id, type(e).__name__)
        finally:
            st["open"] = False
            if not res.get("ok"):
                st["message"] = res.get("message", st["message"])
            elif st.get("logged") and st.get("saved"):
                st["message"] = "Via đã đăng nhập Facebook - đã lưu phiên vào hồ sơ của via, lần sau mở không phải đăng nhập lại."
            elif st.get("logged"):
                st["message"] = ("Đã thấy đăng nhập nhưng hồ sơ không giữ được phiên sau khi đóng Chrome - mở lại đăng nhập, "
                                 "hoặc dán cookie của via.")
                mark_logged_out(via_id, "hồ sơ trình duyệt không giữ được phiên sau khi đóng Chrome")
            elif st.get("state") == "challenge":
                st["message"] = ("Cửa sổ đã đóng khi Facebook còn đang chờ xác minh tài khoản - mở lại và tự hoàn tất "
                                 "xác minh trên cửa sổ Chrome.")
            else:
                st["message"] = "Cửa sổ đã đóng nhưng tool chưa thấy đăng nhập Facebook - mở lại nếu chưa đăng nhập."
            _lock(via_id).release()
            ready.set()

    threading.Thread(target=run, name=f"fb-login-{via_id}", daemon=True).start()
    ready.wait(wait_sec)
    if not res:
        return {"ok": True, "open": True, "message": "Đang mở trình duyệt (khởi động hơi lâu) - đợi cửa sổ Facebook hiện ra."}
    return dict(res)


def finish_login(via_id: str) -> dict[str, Any]:
    """Chủ shop bấm "Đã đăng nhập xong" trong tool: kiểm cookie lần cuối rồi đóng cửa sổ."""
    st = _login.get(via_id) or {}
    if not st.get("open"):
        return {"ok": True, "message": "Cửa sổ đăng nhập không mở."}
    st["done"] = True
    return {"ok": True, "message": "Đang lưu phiên đăng nhập và đóng cửa sổ..."}


# ---------------- đăng nhập bằng cookie (14/12/2026) ----------------
# Cookie chỉ nạp vào hồ sơ trình duyệt riêng của via trên máy này: không lưu vào config / SQLite, không ghi log,
# không trả lại cho giao diện, không gửi đi đâu. Lỗi chỉ ghi mã + tên lỗi (không kèm nội dung cookie).
FB_NEED = ("c_user", "xs")
COOKIE_OK = "COOKIE_LOGIN_OK"
COOKIE_BAD = "COOKIE_FORMAT"          # sai định dạng / thiếu cookie bắt buộc
COOKIE_EXPIRED = "COOKIE_EXPIRED"     # Facebook không nhận (hết hạn / đã đăng xuất)
COOKIE_WRONG_VIA = "COOKIE_WRONG_VIA" # đăng nhập được nhưng không mở được khung đăng Reel của Page
SESSION_DAYS = 180
_NAME_OK = re.compile(r"^[A-Za-z0-9_.\-]{1,64}$")
_SAMESITE = {"no_restriction": "None", "none": "None", "unspecified": "Lax", "lax": "Lax", "strict": "Strict"}


def parse_cookies(text: str, now: float | None = None) -> dict[str, Any]:
    """Nhận chuỗi "c_user=..; xs=..; .." (có thể kèm "Cookie:"), file Netscape (tab) hoặc JSON xuất từ trình duyệt
    (mảng cookie, {"cookies": [...]}, hoặc {"tên": "giá trị"}). Chỉ giữ cookie của facebook.com.
    Trả {"ok", "cookies" (dạng Playwright), "missing", "message", "format"} - message không chứa giá trị cookie."""
    now = time.time() if now is None else now
    raw = (text or "").strip()
    out: dict[str, Any] = {"ok": False, "cookies": [], "missing": [], "message": "", "format": ""}
    if not raw:
        out["message"] = "Chưa dán cookie."
        return out
    items: list[dict[str, Any]] = []
    other = 0
    if raw[0] in "[{":
        import json
        out["format"] = "JSON"
        try:
            data = json.loads(raw)
        except ValueError as e:
            out["message"] = f"Cookie dạng JSON bị lỗi định dạng (dòng {getattr(e, 'lineno', '?')}, cột {getattr(e, 'colno', '?')})."
            return out
        if isinstance(data, dict) and isinstance(data.get("cookies"), list):
            data = data["cookies"]
        if isinstance(data, dict):
            data = [{"name": k, "value": v} for k, v in data.items() if isinstance(v, (str, int))]
        if not isinstance(data, list):
            out["message"] = "Cookie dạng JSON phải là danh sách cookie (mỗi cookie có name, value, domain)."
            return out
        for c in data:
            if not isinstance(c, dict) or "name" not in c or "value" not in c:
                continue
            dom = str(c.get("domain") or c.get("host") or "facebook.com")
            if "facebook.com" not in dom.lower():
                other += 1
                continue
            items.append(c)
    else:
        lines = [ln for ln in raw.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
        if lines and all(len(ln.split("\t")) >= 7 for ln in lines):
            out["format"] = "Netscape"
            for ln in lines:
                dom, _f, path, sec, exp, name, value = ln.split("\t")[:7]
                if "facebook.com" not in dom.lower():
                    other += 1
                    continue
                items.append({"name": name, "value": value, "domain": dom, "path": path,
                              "secure": sec.upper() == "TRUE", "expirationDate": float(exp or 0) or None})
        else:
            out["format"] = "chuỗi"
            body = re.sub(r"^\s*cookie\s*:\s*", "", raw, flags=re.I)
            for part in re.split(r"[;\n]", body):
                if "=" not in part:
                    continue
                name, value = part.split("=", 1)
                items.append({"name": name.strip(), "value": value.strip().strip('"')})
    cookies: dict[str, dict[str, Any]] = {}
    bad_names = 0
    expired: list[str] = []
    for c in items:
        name, value = str(c["name"]).strip(), str(c["value"]).strip()
        if not _NAME_OK.match(name) or not value or re.search(r"[\s;,]", value):
            bad_names += 1
            continue
        exp = c.get("expirationDate", c.get("expires"))
        try:
            exp = float(exp) if exp not in (None, "", -1) else None
        except (TypeError, ValueError):
            exp = None
        if exp and exp > 1e11:          # một số tiện ích ghi mili giây
            exp /= 1000
        if exp and exp < now:
            expired.append(name)
            continue
        ck: dict[str, Any] = {"name": name, "value": value, "domain": ".facebook.com", "path": str(c.get("path") or "/"),
                              "secure": True, "httpOnly": bool(c.get("httpOnly", name in ("xs", "fr", "datr", "sb"))),
                              "sameSite": _SAMESITE.get(str(c.get("sameSite") or "no_restriction").lower(), "None")}
        # cookie không ghi hạn (dán dạng chuỗi) = cookie phiên: Chrome xóa khi đóng -> đặt hạn 180 ngày để hồ sơ giữ lại
        # (Facebook vẫn tự quyết phiên còn hay hết ở phía máy chủ)
        ck["expires"] = exp or now + SESSION_DAYS * 86400
        cookies[name] = ck
    missing = [n for n in FB_NEED if n not in cookies]
    out["missing"] = missing
    if missing:
        gone = [n for n in missing if n in expired]
        if gone:
            out["message"] = f"Cookie đã hết hạn: {', '.join(gone)} quá ngày hết hạn ghi trong cookie. Xuất lại cookie khi via đang đăng nhập facebook.com."
        else:
            out["message"] = (f"Cookie thiếu {', '.join(missing)} (cookie đăng nhập của facebook.com)."
                              + (f" Đã bỏ {other} cookie không phải của facebook.com." if other else "")
                              + " Xuất lại cookie khi via đang đăng nhập facebook.com (cần ít nhất c_user và xs).")
        return out
    if not cookies["c_user"]["value"].isdigit():
        out["message"] = "Cookie c_user phải là dãy số (ID tài khoản Facebook) - cookie dán vào không đúng."
        return out
    out.update(ok=True, cookies=list(cookies.values()),
               message=f"Đọc được {len(cookies)} cookie facebook.com ({out['format']})"
                       + (f", bỏ {other} cookie của trang khác" if other else "")
                       + (f", bỏ {bad_names} cookie lỗi" if bad_names else "") + ".")
    return out


def login_cookie(via_id: str, page: dict[str, Any], text: str, s: dict[str, Any] | None = None) -> dict[str, Any]:
    """Nạp cookie vào hồ sơ của via, mở khung đăng Reel của Page để kiểm tra. Chỉ báo đã đăng nhập khi kiểm tra được.
    Không đạt: trả lại cookie cũ của hồ sơ (lần đăng nhập trước vẫn dùng được)."""
    s = s or cfg.load_settings()
    pc = parse_cookies(text)
    if not pc["ok"]:
        log.warning("BROWSER_COOKIE_FAIL via=%s code=%s", via_id, COOKIE_BAD)
        return {"ok": False, "code": COOKIE_BAD, "message": pc["message"]}
    if playwright_factory is _playwright and not available():
        return {"ok": False, "code": NO_LIB, "message": "Chưa kiểm tra được: " + REASON[NO_LIB] + "."}
    if not _lock(via_id).acquire(blocking=False):
        return {"ok": False, "code": NO_BROWSER, "message": "Hồ sơ trình duyệt của via đang bận (đang đăng bài / cửa sổ đăng nhập đang mở) - chờ xong rồi thử lại."}
    shots = _shots_dir("cookie_" + re.sub(r"[^\w.-]", "_", via_id))
    res: dict[str, Any] = {"ok": False, "code": "", "message": ""}

    def shot(pg: Any, name: str) -> None:
        try:
            pg.screenshot(path=str(shots / f"{name}.png"))
        except Exception:
            pass

    try:
        with playwright_factory() as pw:
            try:
                ctx = _launch(pw, via_id, headless=bool(s.get("browser_headless", False)))
            except Exception as e:
                res.update(code=PROFILE_LOCKED if str(e).startswith(PROFILE_LOCKED) else NO_BROWSER,
                           message="Chưa kiểm tra được: " + str(e).split(": ", 1)[-1][:300])
                return res
            try:
                try:
                    old = ctx.cookies("https://www.facebook.com")
                except Exception:
                    old = []
                ctx.clear_cookies()
                try:
                    ctx.add_cookies(pc["cookies"])
                except Exception as e:   # không đưa nội dung lỗi ra (có thể chứa giá trị cookie)
                    res.update(code=COOKIE_BAD, message=f"Trình duyệt không nhận cookie ({type(e).__name__}) - kiểm tra lại cookie dán vào.")
                    raise _Restore()
                pg = ctx.pages[0] if ctx.pages else ctx.new_page()
                url = str(s.get("browser_reel_url") or DEFAULT_URL).format(page_id=page.get("page_id") or "")
                pg.goto(url, wait_until="domcontentloaded", timeout=90000)
                state = _wait_for(lambda: _page_state(pg), 45, 2)   # chờ trạng thái thật của trang
                shot(pg, "kiem_tra_cookie")
                still = any(c.get("name") == "c_user" for c in ctx.cookies("https://www.facebook.com"))
                if state == "checkpoint":
                    res.update(code=CHECKPOINT, message="Cookie vào được Facebook nhưng " + REASON[CHECKPOINT] + ".")
                    raise _Restore()
                if not still or state == "login":
                    res.update(code=COOKIE_EXPIRED, message="Cookie hết hạn hoặc không hợp lệ: Facebook không nhận phiên đăng nhập (đã đăng xuất / đổi mật khẩu / cookie cũ). Xuất lại cookie khi via đang đăng nhập.")
                    raise _Restore()
                if state != "composer":
                    shot(pg, "khong_mo_duoc_khung_dang")
                    res.update(code=COOKIE_WRONG_VIA, message=f"Cookie đăng nhập được Facebook nhưng tài khoản này không mở được khung đăng Reel của Page {page.get('page_name')} - không đúng via hoặc via không có quyền trên Page.")
                    raise _Restore()
                res.update(ok=True, code=COOKIE_OK)
            except _Restore:
                try:
                    ctx.clear_cookies()
                    if old:
                        ctx.add_cookies(old)
                except Exception:
                    pass
                log.warning("BROWSER_COOKIE_FAIL via=%s page=%s code=%s", via_id, page.get("page_name"), res["code"])
            finally:
                try:
                    ctx.close()
                except Exception:
                    pass
            if res["ok"]:   # mở lại hồ sơ: cookie phải còn sau khi đóng trình duyệt thì mới báo đã đăng nhập
                kept = False
                try:
                    ctx2 = _launch(pw, via_id, headless=True)
                    try:
                        kept = any(c.get("name") == "c_user" for c in ctx2.cookies("https://www.facebook.com"))
                    finally:
                        ctx2.close()
                except Exception:
                    kept = False
                if kept:
                    uid = next((c["value"] for c in pc["cookies"] if c["name"] == "c_user"), "")
                    warn = _uid_warning(via_id, uid)
                    _mark_login(via_id, "cookie", uid)
                    res["message"] = f"Đã đăng nhập Facebook bằng cookie: tài khoản mở được khung đăng Reel của Page {page.get('page_name')}." + warn
                    log.info("BROWSER_COOKIE_OK via=%s page=%s n=%s", via_id, page.get("page_name"), len(pc["cookies"]))
                else:
                    res.update(ok=False, code=COOKIE_BAD, message="Cookie dùng được lúc kiểm tra nhưng hồ sơ trình duyệt không giữ lại sau khi đóng - chưa đăng nhập được, thử lại.")
                    log.warning("BROWSER_COOKIE_FAIL via=%s page=%s code=NOT_PERSISTED", via_id, page.get("page_name"))
    except Exception as e:
        res.update(ok=False, code=UI_CHANGED, message=f"Chưa kiểm tra được cookie ({type(e).__name__}).")
        log.warning("BROWSER_COOKIE_FAIL via=%s code=%s %s", via_id, UI_CHANGED, type(e).__name__)
    finally:
        _lock(via_id).release()
    return res


class _Restore(Exception):
    """Kiểm tra cookie không đạt -> trả lại cookie cũ của hồ sơ."""


# ---------------- đăng 1 Reel ----------------
def _visible(loc: Any) -> Any | None:
    try:
        n = loc.count()
    except Exception:
        return None
    for i in range(min(n, 8)):
        el = loc.nth(i)
        try:
            if el.is_visible():
                return el
        except Exception:
            continue
    return None


PAUSE_SEC = 1.5   # nghỉ sau mỗi thao tác cho giao diện Facebook kịp xử lý - không dồn thao tác liên tục


def _pause() -> None:
    time.sleep(PAUSE_SEC)


def _first_visible(ways: list[Callable[[], Any]]) -> Any | None:
    """Thử lần lượt nhiều cách tìm (theo vai trò + chữ, nhãn, chữ hiển thị, placeholder ...), lấy phần tử hiện đầu tiên."""
    for way in ways:
        try:
            el = _visible(way())
        except Exception:
            el = None
        if el is not None:
            return el
    return None


def _find_button(scope: Any, rx: re.Pattern) -> Any | None:
    """Nút theo chữ hiển thị - không theo vị trí cố định: nút / liên kết / mục menu / aria-label / chữ trên nút."""
    return _first_visible([lambda: scope.get_by_role("button", name=rx), lambda: scope.get_by_role("link", name=rx),
                           lambda: scope.get_by_role("menuitem", name=rx), lambda: scope.get_by_label(rx),
                           lambda: scope.get_by_text(rx)])


_CUSTOM_X = ("normalize-space(.)='Tùy chỉnh' or normalize-space(.)='Tuỳ chỉnh' or normalize-space(.)='Customize' "
             "or normalize-space(.)='Customise'")
_FORM_X = ("contains(., 'Chi tiết về thước phim') or contains(., 'File phương tiện') or contains(., 'Reel details') "
           "or contains(., 'Mô tả')")
_PREVIEW_X = "contains(., 'Bình luận') or contains(., 'Comment')"


def _form_scopes(box: Any, pg: Any) -> list[Any]:
    """Phần bên trái khung đăng Reel (cột nhập: File phương tiện / Chi tiết về thước phim / Mô tả), KHÔNG gồm khung
    xem trước bên phải. Tìm theo chữ của các khối, không theo tọa độ. Dự phòng: khối chứa dòng "liên kết tiếp thị"."""
    return [pg.get_by_text(AFFIL_RE).locator(f"xpath=ancestor::div[.//*[{_CUSTOM_X}]][1]"),
            box.locator(f"xpath=ancestor::div[.//text()[{_FORM_X}]][not(.//text()[{_PREVIEW_X}])][last()]")]


def _custom_left(pg: Any, box: Any) -> Any | None:
    """Nút Tùy chỉnh Facebook hiện bên trái khung đăng sau khi nhận diện link (giỏ hàng / biểu ngữ sản phẩm).
    Chỉ tìm trong phần đó - không lấy nút Tùy chỉnh ở chỗ khác trên trang."""
    for sc in _form_scopes(box, pg):
        try:
            area = _visible(sc)
        except Exception:
            area = None
        if area is not None:
            btn = _find_button(area, CUSTOM_RE)
            if btn is not None:
                return btn
    return None


def _find_dialog(pg: Any) -> Any | None:
    """Cửa sổ "Thêm liên kết sản phẩm": hộp thoại có chữ đó; không có vai trò dialog thì lấy khối chứa tiêu đề."""
    return _first_visible([lambda: pg.get_by_role("dialog").filter(has_text=DIALOG_RE),
                           lambda: pg.locator("[aria-modal=true]").filter(has_text=DIALOG_RE),
                           lambda: pg.get_by_text(DIALOG_RE).locator("xpath=ancestor::div[.//input][1]")])


def _textboxes(scope: Any) -> list[Any]:
    out = []
    try:
        loc = scope.locator("input:not([type=hidden]):not([type=file]):not([type=checkbox]), textarea, [contenteditable=true]")
        for i in range(min(loc.count(), 8)):
            el = loc.nth(i)
            try:
                if el.is_visible():
                    out.append(el)
            except Exception:
                pass
    except Exception:
        pass
    return out


def _body_text(pg: Any) -> str:
    try:
        return (pg.inner_text("body") or "")[:20000]   # chữ đang hiện, không đọc mã nguồn trang
    except Exception:
        return ""


def _page_state(pg: Any) -> str:
    """'checkpoint' / 'login' / 'composer' (có ô chọn video) / '' (chưa tải xong)."""
    body = _body_text(pg)
    if CHECK_RE.search(pg.url or "") or CHALLENGE_URL_RE.search(pg.url or "") or CHECK_RE.search(body) \
            or CHALLENGE_TEXT_RE.search(body):
        return "checkpoint"
    if "login" in (pg.url or "") or _visible(pg.locator("input[name=email]")):
        return "login"
    try:
        if pg.locator("input[type=file]").count():
            return "composer"
    except Exception:
        pass
    if _find_button(pg, ADD_VIDEO_RE) is not None:   # khung đăng mới: nút "Thêm video"
        return "composer"
    return ""


_DESC_JS = """e => {
  const lab = e.getAttribute('aria-label') || (e.labels && e.labels[0] ? e.labels[0].innerText : '');
  const tag = e.tagName.toLowerCase();
  const role = e.getAttribute('role') || (tag == 'button' ? 'button' : tag == 'a' ? 'link' :
               (tag == 'input' || tag == 'textarea' || e.isContentEditable) ? 'textbox' : tag);
  const box = e.closest('label');
  return {tag, role, label: (lab || '').trim().slice(0, 80),
          text: (tag == 'input' || tag == 'textarea' || e.isContentEditable) ? '' : (e.innerText || '').replace(/\\s+/g, ' ').trim().slice(0, 80),
          placeholder: (e.getAttribute('placeholder') || e.getAttribute('aria-placeholder') || '').slice(0, 80),
          near: box ? (box.innerText || '').trim().split('\\n')[0].slice(0, 40) : ''};
}"""


def _desc(el: Any, kind: str, guess: str = "", **extra: Any) -> dict[str, Any]:
    """Bước mẫu từ phần tử tool vừa thao tác THÀNH CÔNG: chữ / nhãn / placeholder / vai trò (không tọa độ, không giá trị)."""
    d: dict[str, Any] = {}
    try:
        d = dict(el.evaluate(_DESC_JS) or {})
    except Exception:
        d = {}
    if not (d.get("label") or d.get("text") or d.get("placeholder") or d.get("near")) and guess:
        d["label" if kind == "fill" else "text"] = guess
    d = {k: v for k, v in d.items() if v}
    d["kind"] = kind
    d.update(extra)
    return d


def _upload_clip(pg: Any, clip_file: str, learn: list[dict[str, Any]] | None = None) -> str:
    """Đưa clip vào khung đăng. Trả '' nếu đã đưa, ngược lại là chỗ không thấy. Không gõ đường dẫn vào hộp thoại
    của Windows: Facebook mở hộp chọn file thì tool nhận hộp đó và giao file trực tiếp."""
    learn = learn if learn is not None else []
    try:
        if pg.locator("input[type=file]").count():
            pg.locator("input[type=file]").first.set_input_files(clip_file)
            learn.append({"kind": "upload", "role": "file", "tag": "input"})
            return ""
    except Exception:
        pass
    btn = _find_button(pg, ADD_VIDEO_RE)
    if btn is None:
        return "nút Thêm video (cũng không có ô chọn file)"
    try:
        with pg.expect_file_chooser(timeout=15000) as fc:
            btn.click()
        fc.value.set_files(clip_file)
        learn.append(_desc(btn, "upload", "Thêm video"))
        return ""
    except Exception:
        pass
    _pause()
    try:   # bấm Thêm video mà Facebook hiện menu / ô chọn file thay vì mở hộp chọn file
        if pg.locator("input[type=file]").count():
            pg.locator("input[type=file]").first.set_input_files(clip_file)
            learn.append(_desc(btn, "upload", "Thêm video"))
            return ""
    except Exception:
        pass
    item = _find_button(pg, UPLOAD_MENU_RE)
    if item is None:
        return "hộp chọn file sau khi bấm Thêm video"
    try:
        learn.append(_desc(btn, "click", "Thêm video"))
        with pg.expect_file_chooser(timeout=15000) as fc:
            item.click()
        fc.value.set_files(clip_file)
        learn.append(_desc(item, "upload", "Tải lên từ máy tính"))
        return ""
    except Exception:
        return "hộp chọn file sau khi bấm mục tải lên"


def _uploading(pg: Any) -> str:
    """Chữ tiến trình đang hiện (vd "Đang tải lên 95%"), '' nếu không còn tiến trình."""
    el = _visible(pg.get_by_text(PROGRESS_RE))
    if el is None:
        return ""
    try:
        return re.sub(r"\s+", " ", el.inner_text() or "").strip()[:40] or "đang tải lên"
    except Exception:
        return "đang tải lên"


def _wait_uploaded(pg: Any, s: dict[str, Any]) -> str:
    """Chờ video tải lên xong 100% (hết chữ "Đang tải lên NN%") rồi mới làm bước tiếp. Trả '' nếu xong,
    ngược lại là chữ tiến trình cuối cùng thấy."""
    sec = int(s.get("browser_upload_wait_sec", 900))
    last = [""]

    def done() -> bool:
        t = _uploading(pg)
        if t:
            last[0] = t
            return False
        return True
    return "" if _wait_for(done, sec, 2) else (last[0] or "đang tải lên")


def _acting_as(pg: Any, name: str) -> bool:
    """Via đang dùng Facebook với tư cách Page: ô đăng bài trên trang chủ ghi "<Page> ơi, bạn đang nghĩ gì thế?"."""
    if not name:
        return False
    n = re.escape(name.strip())
    rx = re.compile(rf"{n}\s*ơi,?\s*bạn đang nghĩ gì|What's on your mind,?\s*{n}", re.I)
    return _visible(pg.get_by_text(rx)) is not None or _visible(pg.get_by_role("button", name=rx)) is not None


def open_fb_composer(pg: Any, page: dict[str, Any], shot: Callable[[Any, str], None]) -> tuple[str, str]:
    """facebook.com: bảo đảm via đang dùng Facebook với tư cách Page (chưa thì vào Page bấm "Chuyển ngay"), rồi mở
    khung "Tạo thước phim". Trả ('', '') nếu đã ở khung; ngược lại (trạng thái 'checkpoint'/'login'/'', chi tiết bước)."""
    name = str(page.get("page_name") or "")
    pg.goto(FB_HOME, wait_until="domcontentloaded", timeout=90000)

    def home_state() -> str:
        st = _page_state(pg)
        if st in ("checkpoint", "login"):
            return st
        return "page" if _acting_as(pg, name) else ("fb" if _visible(pg.get_by_role("navigation")) or
                                                        _visible(pg.get_by_role("main")) else "")
    st = _wait_for(home_state, 30, 2) or ""
    if st in ("checkpoint", "login"):
        return st, ""
    if st != "page":
        # chưa ở tư cách Page: vào trang Page, bấm "Chuyển ngay" (như chủ shop tự bấm), rồi về trang chủ kiểm tra lại
        shot(pg, "chua_o_tu_cach_page")
        pg.goto(f"https://www.facebook.com/{page.get('page_id') or ''}", wait_until="domcontentloaded", timeout=90000)
        btn = _wait_for(lambda: _find_button(pg, SWITCH_RE), 20, 2)
        if btn is None:
            return "", (f"bước chuyển sang Page: via chưa dùng Facebook với tư cách Page {name} và trên Page không thấy "
                        "nút \"Chuyển ngay\"")
        btn.click()
        _pause()
        dlg = _wait_for(lambda: _first_visible([lambda: pg.get_by_role("dialog")]), 8, 1)
        if dlg is not None:
            ok = _find_button(dlg, SWITCH_RE)
            if ok is not None:
                ok.click()
                _pause()
        _wait_for(lambda: "switch" not in (pg.url or ""), 20, 2)
        pg.goto(FB_HOME, wait_until="domcontentloaded", timeout=90000)
        if not _wait_for(lambda: _acting_as(pg, name), 30, 2):
            return "", (f"bước chuyển sang Page: đã bấm \"Chuyển ngay\" nhưng trang chủ chưa hiện "
                        f"\"{name} ơi, bạn đang nghĩ gì thế?\"")
    shot(pg, "trang_chu_page")
    pg.goto(FB_REEL_CREATE, wait_until="domcontentloaded", timeout=90000)

    def composer() -> str:
        st_ = _page_state(pg)
        if st_ in ("checkpoint", "login"):
            return st_
        return "composer" if st_ == "composer" and _visible(pg.get_by_text(COMPOSER_RE)) is not None else ""
    st = _wait_for(composer, 60, 2) or ""
    if st in ("checkpoint", "login"):
        return st, ""
    if st != "composer":
        return "", "bước mở khung Tạo thước phim: chờ 60 giây không thấy khung \"Tạo thước phim\" có nút \"Thêm video\""
    return "", ""


def _caption_box(pg: Any) -> Any | None:
    return _first_visible([lambda: pg.get_by_role("textbox", name=CAPTION_LABEL_RE),
                           lambda: pg.get_by_label(CAPTION_LABEL_RE),
                           lambda: pg.get_by_role("textbox", name=CAPTION_PH_RE),
                           lambda: pg.get_by_placeholder(CAPTION_PH_RE),
                           lambda: pg.locator("[contenteditable=true][role=textbox]"),
                           lambda: pg.locator("div[contenteditable=true]"),
                           lambda: pg.locator("textarea")])


def _wait_for(fn: Callable[[], Any], seconds: float, step: float = 1.0) -> Any:
    end = time.time() + seconds
    while time.time() < end:
        got = fn()
        if got:
            return got
        time.sleep(step)
    return None


def _banner(pg: Any, shot: Callable[[Any, str], None], main_link: str, link_name: str,
            s: dict[str, Any], box: Any = None, learn: list[dict[str, Any]] | None = None) -> tuple[bool, str, str]:
    """Gắn biểu ngữ sản phẩm. Trả (ok, mã lỗi, chi tiết "bước ...: không thấy ..."). Mỗi nút / ô tìm theo chữ hiển thị
    bằng nhiều cách, chờ theo giao diện thật; không thấy thì dừng (không bấm mù theo vị trí / thời gian)."""
    if not main_link:
        return False, LINK_NOT_OK, "bài chưa có link Shopee chính"
    wait = int(s.get("browser_cart_wait_sec", 60))
    box = box if box is not None else _caption_box(pg)
    # chờ Facebook nhận diện link trong caption: giỏ hàng / biểu ngữ sản phẩm nhảy ra, nút Tùy chỉnh hiện bên trái
    btn = _wait_for(lambda: _custom_left(pg, box) if box is not None else None, wait, 2)
    if not btn:
        line = _visible(pg.get_by_text(AFFIL_RE)) is not None
        return False, NO_AFFIL, (f"bước chờ dòng tùy chỉnh: đã dán caption có link chính, chờ {wait} giây " + (
            "thấy dòng \"Bạn đang chia sẻ liên kết tiếp thị?\" nhưng không thấy nút \"Tùy chỉnh\" ở dòng đó" if line else
            "Facebook không nhận diện link / không hiện dòng \"Bạn đang chia sẻ liên kết tiếp thị? ... Tùy chỉnh\"")
            + f" (link trên caption: {_short_url(main_link)} - tool không tự đổi sang link rút gọn)")
    shot(pg, "thay_nut_tuy_chinh")
    learn = learn if learn is not None else []
    learn.append(_desc(btn, "click", "Tùy chỉnh"))
    btn.click()
    _pause()
    dlg = _wait_for(lambda: _find_dialog(pg), 20, 1)
    if not dlg:
        return False, BANNER_UI, "bước mở cửa sổ: bấm Tùy chỉnh nhưng không thấy cửa sổ \"Thêm liên kết sản phẩm\""
    shot(pg, "cua_so_them_lien_ket")
    url_in = _first_visible([lambda: dlg.get_by_label(URL_LABEL_RE), lambda: dlg.get_by_role("textbox", name=URL_LABEL_RE),
                             lambda: dlg.get_by_placeholder(URL_PH_RE), lambda: dlg.locator("input[type=url]")])
    boxes = [] if url_in else _textboxes(dlg)
    if not url_in and boxes:
        url_in = boxes[0]                 # ô đầu tiên trong cửa sổ Thêm liên kết sản phẩm là ô URL
    if not url_in:
        return False, BANNER_UI, "bước nhập link: trong cửa sổ Thêm liên kết sản phẩm không thấy ô \"URL\""
    if not same_link(_value(url_in), main_link):      # Facebook tự điền URL từ caption: đúng link chính thì giữ nguyên
        url_in.fill(main_link)
        _pause()
    ok = _wait_for(lambda: "bad" if _visible(dlg.get_by_text(INVALID_RE)) else _url_tick(dlg, url_in), 30, 1)
    shot(pg, "da_nhap_url")
    if not ok or ok == "bad":
        return False, LINK_NOT_OK, ("bước kiểm tra URL: Facebook báo link không hợp lệ" if ok == "bad"
                                    else "bước kiểm tra URL: chờ 30 giây ô URL không có dấu tích xanh")
    if not same_link(_value(url_in), main_link):
        return False, LINK_NOT_OK, "bước kiểm tra URL: ô URL không phải link Shopee chính của bài"
    dname = "Thêm liên kết sản phẩm"
    learn.append(_desc(url_in, "fill", "URL", dialog=dname, value="{main_link}"))
    name_in = _first_visible([lambda: dlg.get_by_label(NAME_LABEL_RE), lambda: dlg.get_by_role("textbox", name=NAME_LABEL_RE),
                              lambda: dlg.get_by_placeholder(NAME_LABEL_RE)])
    if not name_in:
        rest = [b for b in _textboxes(dlg) if not _same(b, url_in) and _value(b) != main_link]
        name_in = rest[0] if len(rest) == 1 else None   # chỉ còn đúng 1 ô ngoài ô URL -> ô Tên liên kết
    if not name_in:
        return False, BANNER_UI, "bước đổi tên: không thấy ô \"Tên liên kết\""
    name_in.fill(link_name)
    learn.append(_desc(name_in, "fill", "Tên liên kết", dialog=dname, value="{link_name}"))
    _pause()
    save = _find_button(dlg, SAVE_RE)
    if not save or not save.is_enabled():
        return False, BANNER_UI, "bước Lưu: không thấy nút \"Lưu\"" + ("" if not save else " bấm được")
    learn.append(_desc(save, "click", "Lưu", dialog=dname))
    save.click()
    _pause()
    closed = _wait_for(lambda: _find_dialog(pg) is None, 20, 1)
    shot(pg, "da_luu_bieu_ngu")
    if not closed:
        return False, BANNER_UI, "bước Lưu: bấm Lưu nhưng cửa sổ Thêm liên kết sản phẩm không đóng"
    return True, "", ""


def same_link(a: str, b: str) -> bool:
    """So link bỏ khác biệt vụn (http/https, www, dấu / cuối)."""
    def norm(x: str) -> str:
        x = (x or "").strip().lower()
        x = re.sub(r"^https?://(www\.)?", "", x)
        return x.rstrip("/")
    return bool(a and b) and norm(a) == norm(b)


def _url_tick(dlg: Any, url_in: Any) -> Any | None:
    """Dấu tích xanh của ô URL: biểu tượng có nhãn hợp lệ, hoặc biểu tượng (svg / ảnh) hiện ngay trong khung ô URL."""
    hit = _visible(dlg.get_by_label(VALID_RE)) or _visible(dlg.get_by_role("img", name=VALID_RE))
    if hit is not None:
        return hit
    for xp in ("xpath=ancestor::label[1]", "xpath=ancestor::div[.//input][1]"):
        try:
            hit = _visible(url_in.locator(xp).locator("svg, img, [role=img]"))
        except Exception:
            hit = None
        if hit is not None:
            return hit
    return None


def _short_url(u: str) -> str:
    """Link để ghi Lịch sử: chỉ host + đường dẫn (không ghi tham số tiếp thị)."""
    from urllib.parse import urlsplit
    p = urlsplit(u or "")
    return f"{p.hostname or ''}{p.path}" if p.hostname else "(chưa có link)"


def _switch_on(el: Any) -> bool | None:
    try:
        v = el.get_attribute("aria-checked")
        if v in ("true", "false"):
            return v == "true"
    except Exception:
        pass
    try:
        return bool(el.is_checked())
    except Exception:
        return None


def _ensure_ai_label(pg: Any) -> str:
    """Màn hình Cài đặt (sau Tiếp): bật công tắc "Thêm nhãn AI" trước khi Đăng. '' = đã bật, ngược lại là chỗ không được."""
    def find() -> Any | None:
        return _first_visible([lambda: pg.get_by_role("switch", name=AI_RE), lambda: pg.get_by_role("checkbox", name=AI_RE),
                               lambda: pg.get_by_text(AI_RE).locator(
                                   "xpath=ancestor::div[.//*[@role='switch' or @type='checkbox']][1]").locator(
                                   "[role=switch], input[type=checkbox]")])
    sw = _wait_for(find, 20, 1)
    if sw is None:
        return "bước bật nhãn AI: không thấy công tắc \"Thêm nhãn AI\" trên màn hình trước khi Đăng"
    if _switch_on(sw) is True:
        return ""
    sw.click()
    _pause()
    if _wait_for(lambda: _switch_on(find() or sw) is True, 10, 1):
        return ""
    return "bước bật nhãn AI: đã bấm công tắc \"Thêm nhãn AI\" nhưng công tắc vẫn chưa bật"


def _value(el: Any) -> str:
    try:
        return str(el.input_value() or "").strip()
    except Exception:
        return ""


def _same(a: Any, b: Any) -> bool:
    if a is b:
        return True
    try:
        return bool(a.evaluate("(x, y) => x === y", b.element_handle()))
    except Exception:
        return False


def _enabled(el: Any) -> bool:
    try:
        return bool(el.is_enabled())
    except Exception:
        return True


WAIT_MSG = "Đã nhập xong caption - chờ bạn thao tác tiếp"
_waiting: dict[str, dict[str, Any]] = {}


def waiting_list() -> list[dict[str, Any]]:
    return [{k: w.get(k) for k in ("job", "page", "folder", "code", "since", "message")} for w in list(_waiting.values())]


def answer_wait(job_id: str, action: str) -> dict[str, Any]:
    """Chủ shop bấm Tiếp (tool bấm Tiếp + Đăng) hoặc Hủy (dừng bài) trong tool."""
    w = _waiting.get(job_id)
    if not w:
        return {"ok": False, "message": "Bài này không còn ở bước chờ."}
    w["answer"] = "next" if action == "next" else "cancel"
    return {"ok": True, "message": "Tool đang bấm Tiếp và Đăng..." if action == "next" else "Đang dừng bài này..."}


def _bring_front(ctx: Any, pg: Any) -> None:
    """Đưa cửa sổ Facebook ra trước mặt (thu nhỏ rồi mở lại để Windows đưa cửa sổ lên trên)."""
    try:
        pg.bring_to_front()
    except Exception:
        pass
    try:
        cdp = ctx.new_cdp_session(pg)
        wid = cdp.send("Browser.getWindowForTarget")["windowId"]
        cdp.send("Browser.setWindowBounds", {"windowId": wid, "bounds": {"windowState": "minimized"}})
        cdp.send("Browser.setWindowBounds", {"windowId": wid, "bounds": {"windowState": "normal"}})
    except Exception:
        pass


def _wait_user(ctx: Any, pg: Any, job: dict[str, Any], page: dict[str, Any], s: dict[str, Any],
               on_wait: Callable[[], None] | None) -> str:
    """Dừng ở bước caption: 'next' | 'cancel' | 'closed' | 'timeout'. Trong lúc chờ tool không bấm gì trên Facebook."""
    w = _waiting[job["id"]] = {"job": job["id"], "page": page.get("page_name"), "folder": page.get("drive_folder"),
                               "code": job.get("code"), "since": db.now_iso(), "answer": "",
                               "message": WAIT_MSG + ": trên cửa sổ Facebook tự bấm Tùy chỉnh, nhập link chính, đổi tên, "
                                                     "Lưu - rồi bấm Tiếp trong tool (tool bấm Tiếp + Đăng) hoặc Hủy."}
    _bring_front(ctx, pg)
    if on_wait:
        on_wait()
    log.info("BROWSER_WAIT_USER job=%s page=%s", job["id"], page.get("page_name"))
    end = time.time() + 60 * float(s.get("browser_wait_user_min", 60))
    try:
        while time.time() < end:
            try:
                if pg.is_closed():
                    return "closed"
            except Exception:
                return "closed"
            a = w.get("answer")
            if a == "cancel":
                return "cancel"
            if a == "next":
                if _find_dialog(pg) is not None:      # còn mở cửa sổ Thêm liên kết sản phẩm: chưa Lưu
                    w["answer"] = ""
                    w["message"] = ("Cửa sổ Thêm liên kết sản phẩm còn mở - bấm Lưu trên Facebook rồi bấm Tiếp lại "
                                    "trong tool.")
                else:
                    return "next"
            try:
                pg.wait_for_timeout(1000)
            except Exception:
                return "closed"
        return "timeout"
    finally:
        _waiting.pop(job["id"], None)


def _user_banner_steps(events: list[Any], link_name: str) -> list[dict[str, Any]]:
    """Các bước chủ shop tự làm lúc dừng ở caption: Tùy chỉnh -> URL -> Tên liên kết -> Lưu (bỏ bước tool đã làm:
    tải clip, caption; dừng trước Tiếp / Đăng vì tool bấm). Facebook tự điền URL (chủ shop không gõ) thì thêm bước
    kiểm tra ô URL = link chính ngay sau Tùy chỉnh."""
    from . import browser_tpl as bt
    steps = bt.compile_steps([e for e in events if isinstance(e, dict)], link_name)
    out: list[dict[str, Any]] = []
    for x in steps:
        n = bt._name(x)
        if x["kind"] in ("upload", "caption"):
            continue
        if x["kind"] == "click" and (NEXT_RE.search(n) or POST_RE.search(n) or x.get("submit")):
            break
        out.append({k: v for k, v in x.items() if k != "submit"})
    ci = next((i for i, x in enumerate(out) if x["kind"] == "click" and CUSTOM_RE.search(bt._name(x))), -1)
    if ci < 0:
        return []
    out = out[ci:]                                   # bắt đầu từ Tùy chỉnh
    names = [x for x in out if x["kind"] == "fill" and x.get("value") != "{main_link}"]
    if names:   # ô Tên liên kết: lần sau tool nhập đúng tên cài đặt (mặc định "Link giảm 20%")
        names[-1]["value"] = "{link_name}"
        out = [x for x in out if not (x["kind"] == "fill" and x.get("value") not in ("{main_link}", "{link_name}"))]
    if not any(x.get("value") == "{main_link}" for x in out):
        out.insert(1, {"kind": "fill", "role": "textbox", "label": "URL", "dialog": "Thêm liên kết sản phẩm",
                       "value": "{main_link}"})
    return out


def post_reel(job: dict[str, Any], page: dict[str, Any], clip_file: str, caption: str,
              s: dict[str, Any] | None = None, on_submit: Callable[[], None] | None = None,
              main_link: str = "", link_name: str = LINK_NAME, on_banner_fail: str = "post",
              tpl: dict[str, Any] | None = None, stop_caption: bool = False,
              on_wait: Callable[[], None] | None = None, record_first: bool = False) -> dict[str, Any]:
    """Trả về {"ok", "submitted", "cart", "code", "message", "shots"}.
    submitted=True nghĩa là ĐÃ bấm Đăng (dù xác nhận được hay không) -> publisher không được đăng lại qua API."""
    s = s or cfg.load_settings()
    via = via_for_page(page)
    out: dict[str, Any] = {"ok": False, "submitted": False, "cart": False, "banner": False, "banner_code": "",
                           "banner_message": "", "code": "", "message": "", "shots": []}
    if not via:
        out.update(code=NOT_LOGGED_IN, message="Page chưa thuộc via nào (chưa đổi token qua via) - "
                                               + REASON[NOT_LOGGED_IN])
        return out
    vid = via["id"]
    if not db.get_state(f"browser_login:{vid}"):   # chưa đăng nhập / đã đăng xuất: không mở trình duyệt để đăng
        why = db.get_state(f"browser_logout_reason:{vid}") or ""
        out.update(code=NOT_LOGGED_IN, message=(f"via {via.get('name')} đã đăng xuất Facebook ({why})" if why else
                                                f"via {via.get('name')} chưa đăng nhập Facebook trong tool")
                   + " - không đăng qua trình duyệt; đăng nhập lại trong Cài đặt Page > Đăng qua trình duyệt")
        log.warning("BROWSER_POST_FAIL job=%s page=%s code=%s not_logged_in", job["id"], page.get("page_name"), NOT_LOGGED_IN)
        return out
    if playwright_factory is _playwright and not available():
        out.update(code=NO_LIB, message=REASON[NO_LIB])
        log.warning("BROWSER_POST_FAIL job=%s page=%s code=%s", job["id"], page.get("page_name"), NO_LIB)
        return out
    if not _lock(vid).acquire(timeout=600):
        out.update(code=NO_BROWSER, message="Hồ sơ trình duyệt của via đang bận (cửa sổ đăng nhập đang mở?).")
        return out
    shots = _shots_dir(job["id"])
    n = [0]

    def shot(pg: Any, name: str) -> None:
        n[0] += 1
        p = shots / f"{n[0]:02d}_{name}.png"
        try:
            pg.screenshot(path=str(p))
            out["shots"].append(str(p))
        except Exception:
            pass

    def fail(pg: Any, code: str, detail: str = "") -> dict[str, Any]:
        if pg is not None:
            shot(pg, "loi")                 # chụp khung đăng Reel lúc không thấy nút / ô
            if out["shots"]:
                out["shot"] = out["shots"][-1]
        out.update(code=code, message=REASON.get(code, code) + (f" ({detail})" if detail else ""))
        log.warning("BROWSER_POST_FAIL job=%s page=%s code=%s submitted=%s %s", job["id"], page.get("page_name"),
                    code, out["submitted"], detail[:120])
        return out

    try:
        with playwright_factory() as pw:
            try:
                ctx = _launch(pw, vid, headless=bool(s.get("browser_headless", False)) and not stop_caption)
            except Exception as e:
                return fail(None, NO_BROWSER, str(e)[:120])
            try:
                alive, why, _uid = _cookie_session(ctx)     # kiểm phiên trước khi vào Facebook
                if not alive:
                    mark_logged_out(vid, why)
                    return fail(None, NOT_LOGGED_IN, "đã đăng xuất: " + why)
                rec_events: list[Any] = []
                if record_first:
                    # lần chạy đầu tiên (chưa có mẫu): ghi lại các bước chủ shop tự làm trên cửa sổ lúc dừng ở caption
                    # (Tùy chỉnh, URL, Tên liên kết, Lưu) - chỉ chữ / nhãn, không ghi mật khẩu / file
                    from . import browser_tpl as bt0
                    try:
                        ctx.expose_binding("__rapRec", lambda _src, ev: rec_events.append(ev))
                        ctx.add_init_script(bt0.RECORDER_JS)
                    except Exception as e:
                        log.warning("BROWSER_FIRST_RECORD_OFF job=%s %s", job["id"], type(e).__name__)
                pg = ctx.pages[0] if ctx.pages else ctx.new_page()
                for extra in list(ctx.pages)[1:]:   # chỉ 1 tab
                    try:
                        extra.close()
                    except Exception:
                        pass
                entry_miss = ""
                if s.get("browser_entry", "facebook") == "business":
                    url = str(s.get("browser_reel_url") or DEFAULT_URL).format(page_id=page.get("page_id") or "")
                    pg.goto(url, wait_until="domcontentloaded", timeout=90000)
                    # chờ theo trạng thái thật: khung đăng (ô chọn video) / trang đăng nhập / kiểm tra tài khoản
                    state = _wait_for(lambda: _page_state(pg), 60, 2)
                else:
                    # facebook.com: via ở tư cách Page -> khung "Tạo thước phim"
                    state, entry_miss = open_fb_composer(pg, page, shot)
                    state = state or ("" if entry_miss else "composer")
                shot(pg, "mo_khung_dang")
                if state == "checkpoint":
                    mark_logged_out(vid, R_VERIFY)
                    return fail(pg, CHECKPOINT, "đã đăng xuất: " + R_VERIFY)
                if state == "login":
                    mark_logged_out(vid, R_RELOGIN)
                    return fail(pg, NOT_LOGGED_IN, "đã đăng xuất: " + R_RELOGIN)
                tpl_steps = list((tpl or {}).get("steps") or [])
                out["mode"] = "template" if tpl_steps else "auto"
                learn: list[dict[str, Any]] = []      # các bước chạy THÀNH CÔNG (đường tự tìm nút) -> mẫu chung
                out["stop_caption"] = bool(stop_caption)

                def do_step(i: int, stp: dict[str, Any]) -> tuple[str, str]:
                    """Làm 1 bước của mẫu: chờ nút / ô của bước hiện ra rồi mới thao tác. Trả (mã lỗi, chi tiết) nếu không được."""
                    from . import browser_tpl as bt
                    nm = bt._name(stp) or stp.get("placeholder") or ""
                    head = f"mẫu bước {i + 1}/{len(tpl_steps)} ({bt.describe(stp)})"
                    wait = 600 if stp.get("submit") else (120 if NEXT_RE.search(nm) else
                                                          (int(s.get("browser_cart_wait_sec", 60)) if CUSTOM_RE.search(nm) else 60))
                    if stp["kind"] == "ai_label":               # mẫu: bật công tắc "Thêm nhãn AI" ở màn hình Chia sẻ
                        if not s.get("ai_label_param", True):
                            return "", ""                        # chủ shop tắt nhãn AI trong Cài đặt
                        miss_ai = _ensure_ai_label(pg)
                        if miss_ai:
                            return AI_MISSING, f"{head}: {miss_ai}"
                        out["ai_label"] = True
                        shot(pg, f"mau_{i + 1:02d}_bat_nhan_ai")
                        return "", ""
                    if stp["kind"] == "upload" and not nm:      # mẫu: ô chọn file có sẵn trên khung đăng
                        try:
                            pg.locator("input[type=file]").first.set_input_files(clip_file)
                        except Exception:
                            return TPL_STEP, f"{head}: không thấy ô chọn video"
                        _pause()
                        left = _wait_uploaded(pg, s)
                        if left:
                            return TPL_STEP, f"{head}: video vẫn chưa tải lên xong ({left})"
                        shot(pg, f"mau_{i + 1:02d}_tai_clip")
                        return "", ""
                    el = _wait_for(lambda: (lambda e: e if e is not None and _enabled(e) else None)(bt.locate(pg, stp)), wait, 1)
                    if el is None and CUSTOM_RE.search(nm) and _visible(pg.get_by_text(AFFIL_RE)) is None:
                        # không phải mẫu hỏng: Facebook không nhận diện link chính (không hiện dòng tùy chỉnh)
                        return NO_AFFIL, (f"{head}: đã dán caption có link chính, chờ {wait} giây Facebook không hiện dòng "
                                          "\"Bạn đang chia sẻ liên kết tiếp thị? ... Tùy chỉnh\" (link trên caption: "
                                          f"{_short_url(main_link)} - tool không tự đổi sang link rút gọn)")
                    if el is None:
                        return TPL_STEP, f"{head}: chờ {wait} giây không thấy " + ("ô" if stp["kind"] in ("fill", "caption") else "nút") \
                            + (f" \"{nm}\"" if nm else "") + (f" trong cửa sổ \"{stp['dialog']}\"" if stp.get("dialog") else "")
                    if stp["kind"] == "upload":
                        try:
                            with pg.expect_file_chooser(timeout=15000) as fc:
                                el.click()
                            fc.value.set_files(clip_file)
                        except Exception:
                            try:
                                pg.locator("input[type=file]").first.set_input_files(clip_file)
                            except Exception:
                                return TPL_STEP, f"{head}: bấm \"{nm}\" nhưng Facebook không mở hộp chọn file"
                        _pause()
                        if not _wait_for(lambda: _visible(pg.locator("video")) or _visible(pg.get_by_text(UPLOADING_RE))
                                         or bt.locate(pg, stp) is None, 120, 2):
                            return TPL_STEP, f"{head}: đã giao clip nhưng khung đăng không hiện video / tiến trình tải"
                        left = _wait_uploaded(pg, s)
                        if left:
                            return TPL_STEP, f"{head}: video vẫn chưa tải lên xong ({left})"
                        shot(pg, f"mau_{i + 1:02d}_tai_clip")
                    elif stp["kind"] == "caption":
                        el.click()
                        _pause()
                        pg.keyboard.insert_text(caption)
                        shot(pg, f"mau_{i + 1:02d}_caption")
                    elif stp["kind"] == "fill":
                        val = {"{main_link}": main_link, "{link_name}": link_name, "{caption}": caption}.get(stp["value"], stp["value"])
                        if stp["value"] == "{main_link}" and not main_link:
                            return LINK_NOT_OK, f"{head}: bài chưa có link Shopee chính"
                        if not (stp["value"] == "{main_link}" and same_link(_value(el), main_link)):
                            el.fill(val)          # Facebook đã tự điền đúng link chính thì giữ nguyên
                        if stp["value"] == "{main_link}":
                            dlg_ = _find_dialog(pg) or pg
                            ok_ = _wait_for(lambda: "bad" if _visible(dlg_.get_by_text(INVALID_RE)) else _url_tick(dlg_, el), 30, 1)
                            if ok_ == "bad":
                                return LINK_NOT_OK, f"{head}: Facebook báo link không hợp lệ"
                            if not ok_:
                                return LINK_NOT_OK, f"{head}: chờ 30 giây ô URL không có dấu tích xanh"
                        shot(pg, f"mau_{i + 1:02d}_nhap")
                    else:
                        if NEXT_RE.search(nm) or stp.get("submit"):
                            left = _wait_uploaded(pg, s)   # không bấm Tiếp / Đăng khi video còn đang tải
                            if left:
                                return TPL_STEP, f"{head}: video vẫn chưa tải lên xong ({left}) - chưa bấm"
                        if stp.get("submit"):
                            if s.get("ai_label_param", True):   # kiểm lại ngay trước Đăng (công tắc phải đang bật)
                                miss_ai = _ensure_ai_label(pg)
                                if miss_ai:
                                    return AI_MISSING, f"{head}: {miss_ai}"
                                out["ai_label"] = True
                            out["banner_seen"] = _visible(pg.get_by_text(PRODUCT_ADDED_RE)) is not None
                            shot(pg, "truoc_khi_dang")
                            if on_submit:
                                on_submit()      # ghi mốc "đã bấm Đăng" TRƯỚC khi bấm
                            el.click()
                            out["submitted"] = True
                            return "", ""
                        el.click()
                    _pause()
                    return "", ""

                def next_and_post() -> dict[str, Any] | None:
                    """Tiếp -> Đăng (mỗi lần bấm Tiếp chờ giao diện đổi bước, không chờ mù theo giây). None = đã bấm Đăng."""
                    left = _wait_uploaded(pg, s)       # không bấm Tiếp khi video còn đang tải
                    if left:
                        return fail(pg, UI_CHANGED, f"bước Tiếp: video vẫn chưa tải lên xong ({left}) - chưa bấm Tiếp")
                    for _ in range(4):
                        nxt = _find_button(pg, NEXT_RE)
                        if not nxt or _find_button(pg, POST_RE):
                            break
                        before_txt = _body_text(pg)[:4000]
                        learn.append(_desc(nxt, "click", "Tiếp"))
                        nxt.click()
                        _pause()
                        if not _wait_for(lambda: _find_button(pg, POST_RE) or _body_text(pg)[:4000] != before_txt, 60, 1):
                            return fail(pg, UI_CHANGED, "bước Tiếp: bấm Tiếp nhưng giao diện không chuyển bước")
                    post_btn = _wait_for(lambda: (lambda b: b if b and b.is_enabled() else None)(
                        _find_button(pg, POST_RE)), 600, 5)   # chờ Facebook xử lý xong video
                    if not post_btn:
                        return fail(pg, UI_CHANGED, "bước Đăng: chờ 10 phút không thấy nút \"Đăng\" bấm được")
                    if s.get("ai_label_param", True):
                        miss_ai = _ensure_ai_label(pg)     # bật nhãn AI cho Reel trước khi Đăng
                        if miss_ai:
                            return fail(pg, AI_MISSING, miss_ai)
                        out["ai_label"] = True
                        learn.append(dict(AI_STEP))        # mẫu: Tiếp -> bật nhãn AI -> Đăng
                    out["banner_seen"] = (_visible(pg.get_by_text(PRODUCT_ADDED_RE)) is not None
                                          or _visible(pg.get_by_text(re.compile(re.escape(link_name), re.I))) is not None)
                    shot(pg, "truoc_khi_dang")
                    learn.append(_desc(post_btn, "click", "Đăng", submit=True))
                    if on_submit:
                        on_submit()          # ghi mốc "đã bấm Đăng" TRƯỚC khi bấm -> mất điện cũng không đăng lại
                    post_btn.click()
                    out["submitted"] = True
                    return None

                if entry_miss:
                    return fail(pg, UI_CHANGED, entry_miss)
                if state != "composer" and not tpl_steps:
                    return fail(pg, UI_CHANGED, "bước mở khung đăng Reel: chờ 60 giây không thấy nút \"Thêm video\" / ô chọn video")
                if tpl_steps:
                    # đăng theo mẫu thao tác của Page: đúng các bước đã ghi, đúng thứ tự
                    from . import browser_tpl as bt
                    cap_i = bt.caption_index(tpl_steps)
                    if stop_caption and cap_i < 0:
                        return fail(pg, TPL_STEP, "mẫu thao tác không có bước dán caption - làm lại thao tác mẫu")
                    upto = cap_i if stop_caption else len(tpl_steps) - 1
                    for i, stp in enumerate(tpl_steps[:upto + 1]):
                        code_, why_ = do_step(i, stp)
                        if code_:
                            return fail(pg, code_, why_)
                    if not stop_caption:
                        names = [bt._name(x) for x in tpl_steps]
                        ok_b = (any(CUSTOM_RE.search(n) for n in names) and any(SAVE_RE.search(n) for n in names)
                                and any(x.get("value") == "{main_link}" for x in tpl_steps))
                        out.update(banner=ok_b, cart=ok_b, banner_code="" if ok_b else BANNER_UI,
                                   banner_message="" if ok_b else "mẫu thao tác không có đủ bước Tùy chỉnh / link chính / Lưu")
                        if not out["submitted"]:      # mẫu không có bước Đăng
                            r_ = next_and_post()
                            if r_ is not None:
                                return r_
                else:
                    # 1. tải clip: ô chọn file (giao diện cũ) hoặc nút "Thêm video" -> hộp chọn file (giao diện 12/2026)
                    miss = _upload_clip(pg, clip_file, learn)
                    if miss:
                        return fail(pg, UI_CHANGED, "bước tải clip: không thấy " + miss)
                    _pause()
                    if not _wait_for(lambda: _find_button(pg, ADD_VIDEO_RE) is None or _visible(pg.locator("video"))
                                     or _visible(pg.get_by_text(UPLOADING_RE)), 120, 2):
                        return fail(pg, UI_CHANGED, "bước tải clip: đã giao file nhưng khung đăng không hiện video / tiến trình tải")
                    left = _wait_uploaded(pg, s)       # chờ tải lên xong 100% rồi mới làm bước tiếp
                    if left:
                        return fail(pg, UI_CHANGED, f"bước tải clip: chờ {int(s.get('browser_upload_wait_sec', 900)) // 60} "
                                                    f"phút video vẫn chưa tải lên xong ({left})")
                    shot(pg, "da_tai_xong_video")
                    # 2. dán caption (như dán tay: chèn cả khối chữ)
                    box = _wait_for(lambda: _caption_box(pg), 120, 2)
                    if not box:
                        return fail(pg, UI_CHANGED, "bước dán caption: không thấy ô \"Mô tả\"")
                    learn.append(_desc(box, "caption", ""))
                    box.click()
                    _pause()
                    pg.keyboard.insert_text(caption)
                    _pause()
                    shot(pg, "da_dan_caption")
                    if not stop_caption:
                        # 3. biểu ngữ sản phẩm: Tùy chỉnh -> URL link chính -> dấu tích xanh -> Tên liên kết -> Lưu
                        ok_b, bcode, bdetail = _banner(pg, shot, main_link, link_name, s, box, learn)
                        out.update(banner=ok_b, cart=ok_b, banner_code=bcode,
                                   banner_message="" if ok_b else REASON.get(bcode, bcode) + (f" ({bdetail})" if bdetail else ""))
                        if ok_b:
                            log.info("BROWSER_BANNER_OK job=%s page=%s name=%r", job["id"], page.get("page_name"), link_name)
                        else:   # không gắn được biểu ngữ: DỪNG phần trình duyệt, không bấm Đăng
                            log.warning("BROWSER_BANNER_FAIL job=%s page=%s code=%s %s", job["id"], page.get("page_name"),
                                        bcode, bdetail[:80])
                            return fail(pg, BANNER_STOP if on_banner_fail == "stop" else bcode, bdetail)
                        r_ = next_and_post()
                        if r_ is not None:
                            return r_
                if stop_caption:
                    # dừng ở bước caption: chủ shop tự gắn biểu ngữ trên cửa sổ, tool KHÔNG bấm Tùy chỉnh / đổi tên
                    shot(pg, "dung_o_caption")
                    ans = _wait_user(ctx, pg, job, page, s, on_wait)
                    if ans != "next":
                        code_ = WAIT_TIMEOUT if ans == "timeout" else USER_CANCEL
                        why_ = {"cancel": "bạn bấm Hủy", "closed": "cửa sổ Facebook đã bị đóng",
                                "timeout": f"chờ {int(s.get('browser_wait_user_min', 60))} phút chưa thấy bạn bấm Tiếp"}[ans]
                        return fail(pg if ans != "closed" else None, code_, why_)
                    seen = _visible(pg.get_by_text(re.compile(re.escape(link_name), re.I))) is not None
                    out.update(manual=True, manual_seen=seen, banner=False, cart=False)
                    in_composer = (_visible(pg.get_by_text(COMPOSER_RE)) is not None or _find_button(pg, NEXT_RE) is not None
                                   or _find_button(pg, POST_RE) is not None)
                    if not in_composer:
                        # cửa sổ không còn ở khung Tạo thước phim: có thể bạn đã tự bấm Đăng trên Facebook. Tool không
                        # bấm gì thêm và coi như ĐÃ đăng -> publisher tìm Reel mới, KHÔNG đăng lại qua API (tránh 2 Reel).
                        shot(pg, "khong_con_khung_dang")
                        if on_submit:
                            on_submit()
                        out.update(submitted=True, user_posted=True, code=UNCONFIRMED,
                                   message="Khi bạn bấm Tiếp trong tool, cửa sổ Facebook không còn ở khung Tạo thước phim "
                                           "(có thể bạn đã tự bấm Đăng trên Facebook) - tool không bấm gì thêm và không đăng "
                                           "lại qua API")
                        log.warning("BROWSER_USER_POSTED_SELF job=%s page=%s", job["id"], page.get("page_name"))
                        return out
                    k_pre = len(learn)
                    if record_first:
                        out["rec_steps"] = _user_banner_steps(rec_events, link_name)
                    log.info("BROWSER_WAIT_USER_NEXT job=%s page=%s seen_name=%s", job["id"], page.get("page_name"), seen)
                    shot(pg, "ban_bam_tiep")
                    rest = []
                    if tpl_steps:
                        from . import browser_tpl as bt
                        cap_i = bt.caption_index(tpl_steps)
                        rest = [(i, x) for i, x in enumerate(tpl_steps) if i > cap_i and (x["kind"] == "ai_label" or (
                                x["kind"] == "click" and (NEXT_RE.search(bt._name(x)) or x.get("submit"))))]
                    if rest and any(x.get("submit") for _, x in rest):
                        for i, stp in rest:
                            if NEXT_RE.search(stp.get("label") or stp.get("text") or "") and _find_button(pg, NEXT_RE) is None:
                                continue          # bạn đã tự bấm Tiếp trên Facebook
                            code_, why_ = do_step(i, stp)
                            if code_:
                                return fail(pg, code_, why_)
                    else:
                        r_ = next_and_post()
                        if r_ is not None:
                            return r_
                ok = _wait_for(lambda: _visible(pg.get_by_text(DONE_RE)), 300, 3)
                shot(pg, "sau_khi_dang")
                if not ok:
                    return fail(pg, UNCONFIRMED, "không thấy thông báo đăng xong")
                if out.get("manual"):
                    out["manual_seen"] = bool(out.get("manual_seen") or out.get("banner_seen"))
                    msg = (f"Đã đăng qua trình duyệt - dừng ở bước caption, bạn tự gắn biểu ngữ trên cửa sổ Facebook rồi bấm Tiếp"
                           + (" (tool thấy \"Đã thêm sản phẩm liên kết tiếp thị\" / tên liên kết trước khi Đăng)." if out["manual_seen"]
                              else f" (tool KHÔNG thấy sản phẩm liên kết trên khung đăng - mở Reel kiểm tra biểu ngữ).")
                           + (" Đã bật nhãn AI." if out.get("ai_label") else ""))
                else:
                    msg = ("Đã đăng qua trình duyệt" + ((" theo mẫu chung" if (tpl or {}).get("source") == "first_success"
                                                         else " theo mẫu thao tác của Page") if tpl_steps else "")
                           + (f", đã gắn biểu ngữ sản phẩm \"{link_name}\"." if out["banner"]
                              else f" - CHƯA gắn được biểu ngữ sản phẩm: {out['banner_message']}."))
                out.update(ok=True, code="BROWSER_POSTED", message=msg)
                if not tpl_steps and not out.get("manual") and out["banner"]:
                    out["learned"] = learn           # lần chạy thành công (tự tìm nút) -> publisher lưu mẫu chung
                elif record_first and out.get("manual") and out.get("rec_steps"):
                    # lần chạy đầu tiên: tool tải clip + caption, chủ shop gắn biểu ngữ, tool Tiếp + Đăng -> mẫu
                    out["learned"] = learn[:k_pre] + out["rec_steps"] + learn[k_pre:]
                log.info("BROWSER_POSTED job=%s page=%s", job["id"], page.get("page_name"))
                return out
            finally:
                try:
                    ctx.close()
                except Exception:
                    pass
    except Exception as e:  # lỗi lạ: nếu đã bấm Đăng thì vẫn là "chưa xác nhận", không đăng lại
        return fail(None, UNCONFIRMED if out["submitted"] else UI_CHANGED, type(e).__name__)
    finally:
        _lock(vid).release()
