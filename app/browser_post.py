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
DEFAULT_URL = "https://business.facebook.com/latest/reels_composer/?asset_id={page_id}"

# lỗi TRƯỚC khi bấm Đăng -> publisher đăng qua API thay thế
NOT_LOGGED_IN = "FB_NOT_LOGGED_IN"
CHECKPOINT = "FB_CHECKPOINT"
NO_CART = "CART_SUGGESTION_NOT_FOUND"
UI_CHANGED = "FB_UI_NOT_FOUND"
NO_BROWSER = "BROWSER_NOT_AVAILABLE"
NO_LIB = "BROWSER_LIB_MISSING"
# lỗi SAU khi bấm Đăng -> không đăng lại
UNCONFIRMED = "BROWSER_POST_UNCONFIRMED"

REASON = {
    NOT_LOGGED_IN: "via chưa đăng nhập Facebook trong hồ sơ trình duyệt của tool (bấm Mở Facebook để đăng nhập)",
    CHECKPOINT: "Facebook đang yêu cầu kiểm tra tài khoản - tool dừng, không vượt qua; mở Facebook xử lý tay",
    NO_CART: "Facebook không hiện gợi ý giỏ hàng cho link trong caption sau thời gian chờ",
    UI_CHANGED: "không tìm thấy nút / ô cần thao tác trên giao diện Facebook (giao diện có thể đã đổi)",
    NO_BROWSER: "máy không mở được Chrome / Edge để đăng qua trình duyệt",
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
def _launch(pw: Any, via_id: str, headless: bool = False) -> Any:
    last = None
    for ch in ("chrome", "msedge"):
        try:
            return pw.chromium.launch_persistent_context(str(profile_dir(via_id)), channel=ch, headless=headless,
                                                         viewport={"width": 1280, "height": 900}, locale="vi-VN")
        except Exception as e:  # thử trình duyệt kế
            last = e
    raise RuntimeError(f"{NO_BROWSER}: {type(last).__name__ if last else '?'}")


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
    return {"open": bool(st.get("open")), "logged_in_at": saved or "", "message": st.get("message", "")}


def open_login(via_id: str) -> dict[str, Any]:
    """Mở cửa sổ Facebook bằng hồ sơ của via để chủ shop TỰ đăng nhập. Tool chỉ theo dõi cookie đăng nhập,
    không đọc / lưu mật khẩu. Chủ shop đóng cửa sổ khi xong."""
    if (_login.get(via_id) or {}).get("open"):
        return {"ok": True, "message": "Cửa sổ đăng nhập đang mở."}
    if playwright_factory is _playwright and not available():
        return {"ok": False, "message": "Không mở được: " + REASON[NO_LIB] + "."}
    if not _lock(via_id).acquire(blocking=False):
        return {"ok": False, "message": "Via này đang đăng bài qua trình duyệt - chờ xong rồi mở lại."}

    def run() -> None:
        _login[via_id] = {"open": True, "message": "Đang mở Facebook - đăng nhập xong thì đóng cửa sổ."}
        try:
            with playwright_factory() as pw:
                ctx = _launch(pw, via_id)
                page = ctx.pages[0] if ctx.pages else ctx.new_page()
                page.goto("https://www.facebook.com/", wait_until="domcontentloaded")
                while ctx.pages:
                    try:
                        if any(c.get("name") == "c_user" for c in ctx.cookies("https://www.facebook.com")):
                            if not db.get_state(f"browser_login:{via_id}"):
                                log.info("BROWSER_LOGIN_OK via=%s", via_id)
                            db.set_state(f"browser_login:{via_id}", db.now_iso())
                            _login[via_id]["message"] = "Đã đăng nhập - đóng cửa sổ khi xong."
                    except Exception:
                        break
                    time.sleep(3)
                try:
                    ctx.close()
                except Exception:
                    pass
        except Exception as e:
            _login[via_id]["message"] = f"Không mở được trình duyệt: {str(e)[:120]}"
            log.warning("BROWSER_LOGIN_FAIL via=%s %s", via_id, type(e).__name__)
        finally:
            _login[via_id]["open"] = False
            _lock(via_id).release()

    threading.Thread(target=run, name=f"fb-login-{via_id}", daemon=True).start()
    return {"ok": True, "message": "Đã mở Facebook bằng hồ sơ riêng của via - tự đăng nhập rồi đóng cửa sổ."}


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


def _wait_for(fn: Callable[[], Any], seconds: float, step: float = 1.0) -> Any:
    end = time.time() + seconds
    while time.time() < end:
        got = fn()
        if got:
            return got
        time.sleep(step)
    return None


def post_reel(job: dict[str, Any], page: dict[str, Any], clip_file: str, caption: str,
              s: dict[str, Any] | None = None, on_submit: Callable[[], None] | None = None) -> dict[str, Any]:
    """Trả về {"ok", "submitted", "cart", "code", "message", "shots"}.
    submitted=True nghĩa là ĐÃ bấm Đăng (dù xác nhận được hay không) -> publisher không được đăng lại qua API."""
    s = s or cfg.load_settings()
    via = via_for_page(page)
    out: dict[str, Any] = {"ok": False, "submitted": False, "cart": False, "code": "", "message": "", "shots": []}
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
                url = str(s.get("browser_reel_url") or DEFAULT_URL).format(page_id=page.get("page_id") or "")
                pg.goto(url, wait_until="domcontentloaded", timeout=60000)
                time.sleep(4)
                shot(pg, "mo_khung_dang")
                try:
                    text = (pg.inner_text("body") or "")[:20000]   # chữ đang hiện, không đọc mã nguồn trang
                except Exception:
                    text = ""
                if CHECK_RE.search(pg.url) or CHECK_RE.search(text):
                    return fail(pg, CHECKPOINT)
                if "login" in pg.url or _visible(pg.locator("input[name=email]")):
                    return fail(pg, NOT_LOGGED_IN)
                # 1. tải clip
                file_in = _wait_for(lambda: pg.locator("input[type=file]").count() and pg.locator("input[type=file]"), 30)
                if not file_in:
                    return fail(pg, UI_CHANGED, "ô chọn video")
                file_in.first.set_input_files(clip_file)
                shot(pg, "da_chon_video")
                # 2. dán caption (như dán tay: chèn cả khối chữ)
                box = _wait_for(lambda: _visible(pg.locator("[contenteditable=true][role=textbox], "
                                                            "div[contenteditable=true], textarea")), 120, 2)
                if not box:
                    return fail(pg, UI_CHANGED, "ô mô tả")
                box.click()
                pg.keyboard.insert_text(caption)
                shot(pg, "da_dan_caption")
                # 3. chờ gợi ý giỏ hàng
                wait = int(s.get("browser_cart_wait_sec", 60))
                cart = _wait_for(lambda: _visible(pg.get_by_role("button", name=CART_RE))
                                 or _visible(pg.get_by_role("checkbox", name=CART_RE))
                                 or _visible(pg.get_by_text(CART_RE)), wait, 2)
                if not cart:
                    return fail(pg, NO_CART, f"chờ {wait} giây")
                cart.click()
                time.sleep(3)
                shot(pg, "da_chon_gio_hang")
                out["cart"] = True
                log.info("BROWSER_CART_CHOSEN job=%s page=%s", job["id"], page.get("page_name"))
                # 4. Tiếp -> Đăng
                for _ in range(4):
                    nxt = _visible(pg.get_by_role("button", name=NEXT_RE))
                    if not nxt or _visible(pg.get_by_role("button", name=POST_RE)):
                        break
                    nxt.click()
                    time.sleep(3)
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
                out.update(ok=True, code="BROWSER_POSTED", message="Đã đăng qua trình duyệt, đã chọn giỏ hàng trước khi đăng.")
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
