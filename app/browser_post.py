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
LINK_NAME = "Link giảm 20%"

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

REASON = {
    NOT_LOGGED_IN: "via chưa đăng nhập Facebook trong hồ sơ trình duyệt của tool (bấm Mở Facebook để đăng nhập "
                   "hoặc dán cookie của via trong Cài đặt Page)",
    "BROWSER_PROFILE_LOCKED": "hồ sơ trình duyệt của via đang bị một cửa sổ Chrome cũ của tool giữ - đóng cửa sổ đó rồi thử lại",
    CHECKPOINT: "Facebook đang yêu cầu kiểm tra tài khoản - tool dừng, không vượt qua; mở Facebook xử lý tay",
    NO_CART: "Facebook không hiện gợi ý giỏ hàng cho link trong caption sau thời gian chờ",
    UI_CHANGED: "không tìm thấy nút / ô cần thao tác trên giao diện Facebook (giao diện có thể đã đổi)",
    NO_BROWSER: "máy không mở được Chrome / Chromium đóng kèm / Edge để đăng qua trình duyệt (bản cài thiếu Chromium thì "
                "tải bản Setup mới cài đè)",
    NO_AFFIL: "Facebook không hiện dòng \"Bạn đang chia sẻ liên kết tiếp thị? Hãy tùy chỉnh liên kết...\" sau khi dán caption",
    LINK_NOT_OK: "nhập link Shopee chính vào ô URL nhưng không thấy dấu tích xanh xác nhận link hợp lệ",
    BANNER_UI: "không tìm thấy nút Tùy chỉnh / cửa sổ Thêm liên kết sản phẩm / ô URL / ô Tên liên kết / nút Lưu",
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
            "method": db.get_state(f"browser_login_method:{via_id}") or ""}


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
                db.set_state(f"browser_login_method:{via_id}", "window")
                db.set_state(f"browser_login:{via_id}", db.now_iso())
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
                db.set_state(f"browser_login:{via_id}", "")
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
                    db.set_state(f"browser_uid:{via_id}", uid)
                    db.set_state(f"browser_login:{via_id}", db.now_iso())
                    db.set_state(f"browser_login_method:{via_id}", "cookie")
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
    return ""


def _wait_for(fn: Callable[[], Any], seconds: float, step: float = 1.0) -> Any:
    end = time.time() + seconds
    while time.time() < end:
        got = fn()
        if got:
            return got
        time.sleep(step)
    return None


def _banner(pg: Any, shot: Callable[[Any, str], None], main_link: str, link_name: str,
            s: dict[str, Any]) -> tuple[bool, str, str]:
    """Gắn biểu ngữ sản phẩm. Trả (ok, mã lỗi, chi tiết). Chỉ bấm khi thấy đúng chữ / nút."""
    if not main_link:
        return False, LINK_NOT_OK, "bài chưa có link Shopee chính"
    wait = int(s.get("browser_cart_wait_sec", 60))
    if not _wait_for(lambda: _visible(pg.get_by_text(AFFIL_RE)), wait, 2):
        return False, NO_AFFIL, f"chờ {wait} giây"
    btn = _wait_for(lambda: _visible(pg.get_by_role("button", name=CUSTOM_RE)), 10, 1)
    if not btn:
        return False, BANNER_UI, "nút Tùy chỉnh"
    btn.click()
    _pause()
    dlg = _wait_for(lambda: _visible(pg.get_by_role("dialog").filter(has_text=DIALOG_RE)), 20, 1)
    if not dlg:
        return False, BANNER_UI, "cửa sổ Thêm liên kết sản phẩm"
    shot(pg, "cua_so_them_lien_ket")
    url_in = _visible(dlg.get_by_label(URL_LABEL_RE)) or _visible(dlg.locator("input[type=url]")) \
        or _visible(dlg.get_by_role("textbox").first)
    if not url_in:
        return False, BANNER_UI, "ô URL"
    url_in.fill(main_link)
    _pause()
    ok = _wait_for(lambda: "bad" if _visible(dlg.get_by_text(INVALID_RE)) else
                   (_visible(dlg.get_by_label(VALID_RE)) or _visible(dlg.get_by_role("img", name=VALID_RE))), 30, 1)
    shot(pg, "da_nhap_url")
    if not ok or ok == "bad":
        return False, LINK_NOT_OK, "Facebook báo link không hợp lệ" if ok == "bad" else "chờ 30 giây"
    name_in = _visible(dlg.get_by_label(NAME_LABEL_RE))
    if not name_in:
        return False, BANNER_UI, "ô Tên liên kết"
    name_in.fill(link_name)
    _pause()
    save = _visible(dlg.get_by_role("button", name=SAVE_RE))
    if not save or not save.is_enabled():
        return False, BANNER_UI, "nút Lưu"
    save.click()
    _pause()
    closed = _wait_for(lambda: not _visible(pg.get_by_role("dialog").filter(has_text=DIALOG_RE)), 20, 1)
    shot(pg, "da_luu_bieu_ngu")
    if not closed:
        return False, BANNER_UI, "bấm Lưu nhưng cửa sổ Thêm liên kết sản phẩm không đóng"
    return True, "", ""


def post_reel(job: dict[str, Any], page: dict[str, Any], clip_file: str, caption: str,
              s: dict[str, Any] | None = None, on_submit: Callable[[], None] | None = None,
              main_link: str = "", link_name: str = LINK_NAME, on_banner_fail: str = "post") -> dict[str, Any]:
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
            shot(pg, "loi")
        out.update(code=code, message=REASON.get(code, code) + (f" ({detail})" if detail else ""))
        log.warning("BROWSER_POST_FAIL job=%s page=%s code=%s submitted=%s %s", job["id"], page.get("page_name"),
                    code, out["submitted"], detail[:120])
        return out

    try:
        with playwright_factory() as pw:
            try:
                ctx = _launch(pw, vid, headless=bool(s.get("browser_headless", False)))
            except Exception as e:
                return fail(None, NO_BROWSER, str(e)[:120])
            try:
                pg = ctx.pages[0] if ctx.pages else ctx.new_page()
                for extra in list(ctx.pages)[1:]:   # chỉ 1 tab
                    try:
                        extra.close()
                    except Exception:
                        pass
                url = str(s.get("browser_reel_url") or DEFAULT_URL).format(page_id=page.get("page_id") or "")
                pg.goto(url, wait_until="domcontentloaded", timeout=90000)
                # chờ theo trạng thái thật: khung đăng (ô chọn video) / trang đăng nhập / kiểm tra tài khoản
                state = _wait_for(lambda: _page_state(pg), 60, 2)
                shot(pg, "mo_khung_dang")
                if state == "checkpoint":
                    return fail(pg, CHECKPOINT)
                if state == "login":
                    return fail(pg, NOT_LOGGED_IN)
                # 1. tải clip
                file_in = pg.locator("input[type=file]") if state == "composer" else None
                if not file_in:
                    return fail(pg, UI_CHANGED, "ô chọn video")
                file_in.first.set_input_files(clip_file)
                _pause()
                shot(pg, "da_chon_video")
                # 2. dán caption (như dán tay: chèn cả khối chữ)
                box = _wait_for(lambda: _visible(pg.locator("[contenteditable=true][role=textbox], "
                                                            "div[contenteditable=true], textarea")), 120, 2)
                if not box:
                    return fail(pg, UI_CHANGED, "ô mô tả")
                box.click()
                _pause()
                pg.keyboard.insert_text(caption)
                _pause()
                shot(pg, "da_dan_caption")
                # 3. biểu ngữ sản phẩm: Tùy chỉnh -> URL link chính -> dấu tích xanh -> Tên liên kết -> Lưu
                ok_b, bcode, bdetail = _banner(pg, shot, main_link, link_name, s)
                out.update(banner=ok_b, cart=ok_b, banner_code=bcode,
                           banner_message="" if ok_b else REASON.get(bcode, bcode) + (f" ({bdetail})" if bdetail else ""))
                if ok_b:
                    log.info("BROWSER_BANNER_OK job=%s page=%s name=%r", job["id"], page.get("page_name"), link_name)
                else:   # không gắn được biểu ngữ: DỪNG phần trình duyệt, không bấm Đăng (publisher: API thay thế / dừng hẳn)
                    log.warning("BROWSER_BANNER_FAIL job=%s page=%s code=%s %s", job["id"], page.get("page_name"),
                                bcode, bdetail[:80])
                    return fail(pg, BANNER_STOP if on_banner_fail == "stop" else bcode, bdetail)
                # 4. Tiếp -> Đăng (mỗi lần bấm Tiếp chờ giao diện đổi bước, không chờ mù theo giây)
                for _ in range(4):
                    nxt = _visible(pg.get_by_role("button", name=NEXT_RE))
                    if not nxt or _visible(pg.get_by_role("button", name=POST_RE)):
                        break
                    before_txt = _body_text(pg)[:4000]
                    nxt.click()
                    _pause()
                    if not _wait_for(lambda: _visible(pg.get_by_role("button", name=POST_RE))
                                     or _body_text(pg)[:4000] != before_txt, 60, 1):
                        return fail(pg, UI_CHANGED, "bấm Tiếp nhưng giao diện không chuyển bước")
                post_btn = _wait_for(lambda: (lambda b: b if b and b.is_enabled() else None)(
                    _visible(pg.get_by_role("button", name=POST_RE))), 600, 5)   # chờ Facebook xử lý xong video
                if not post_btn:
                    return fail(pg, UI_CHANGED, "nút Đăng")
                shot(pg, "truoc_khi_dang")
                if on_submit:
                    on_submit()          # ghi mốc "đã bấm Đăng" TRƯỚC khi bấm -> mất điện cũng không đăng lại
                post_btn.click()
                out["submitted"] = True
                ok = _wait_for(lambda: _visible(pg.get_by_text(DONE_RE)), 300, 3)
                shot(pg, "sau_khi_dang")
                if not ok:
                    return fail(pg, UNCONFIRMED, "không thấy thông báo đăng xong")
                out.update(ok=True, code="BROWSER_POSTED",
                           message="Đã đăng qua trình duyệt" + (f", đã gắn biểu ngữ sản phẩm \"{link_name}\"." if out["banner"]
                                                                 else f" - CHƯA gắn được biểu ngữ sản phẩm: {out['banner_message']}."))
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
