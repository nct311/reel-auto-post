"""Cửa sổ "Mở Facebook để đăng nhập" (14/12/2026). Trình duyệt giả lập - không mở Facebook thật.
- Cửa sổ ở yên tới khi chủ shop tự đóng hoặc bấm "Đã đăng nhập xong"; Facebook tải chậm (TimeoutError) KHÔNG đóng cửa sổ
  (lỗi thật trên máy chủ shop 12/12: BROWSER_LOGIN_FAIL TimeoutError -> cửa sổ tắt im lặng).
- Đăng nhập xong: lưu phiên (trạng thái "đã đăng nhập") cho via.
- Mở lỗi (thiếu thư viện / hồ sơ bị khóa / không khởi động được): trả lỗi rõ ngay cho nút, không tắt im lặng.
- Chromium đóng kèm bản Setup được dùng khi máy không có Chrome; thiếu thì báo phải cài Setup.
Chạy: .venv\\Scripts\\python.exe -m tests.test_browser_login"""
import shutil
import tempfile
import threading
import time
from pathlib import Path

from app import browser_post as bp
from app import config as cfg
from app import db

TMP = Path(tempfile.mkdtemp(prefix="rap_lg_"))
db.DB_PATH = TMP / "app.db"
db._initialized = False
cfg.LOG_DIR = TMP / "logs"
_real_sleep = time.sleep
bp.time.sleep = lambda *_: _real_sleep(0.01)
FB = {}


class _L:
    def __init__(self, n):
        self.n = n

    def count(self):
        return self.n

    def nth(self, i):
        return self

    def is_visible(self):
        return self.n > 0


class Page:
    @property
    def url(self):
        return FB.get("url", "https://www.facebook.com/")

    def inner_text(self, sel):
        return FB.get("text", "Bảng feed")

    def locator(self, sel):
        return _L(1 if sel == "input[name=pass]" and FB.get("login_form") else 0)

    def close(self):
        FB["closed_tabs"] = FB.get("closed_tabs", 0) + 1

    def bring_to_front(self):
        FB["front"] = True

    def goto(self, url, **k):
        FB["goto_timeout"] = k.get("timeout")
        if FB.get("slow"):
            raise TimeoutError("Timeout 120000ms exceeded")


class Ctx:
    def __init__(self):
        self._pages = [Page() for _ in range(FB.get("tabs", 1))]
        FB["ctx"] = self

    def add_cookies(self, cs):
        FB.setdefault("added", []).extend(cs)

    @property
    def pages(self):
        if FB.get("user_closed"):
            return []
        return self._pages

    def cookies(self, url):
        if FB.get("logged") or FB.get("cuser_early"):
            return [{"name": "c_user", "value": FB.get("uid", "1"), "expires": -1},
                    {"name": "xs", "value": "x", "expires": -1}]
        return []

    def close(self):
        FB["closed"] = FB.get("closed", 0) + 1


class PW:
    class chromium:
        @staticmethod
        def launch_persistent_context(d, **k):
            FB.setdefault("launch", []).append(k.get("channel"))
            if FB.get("launch_error"):
                raise FB["launch_error"]
            return Ctx()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


bp.playwright_factory = PW


def wait(cond, sec=3):
    end = time.time() + sec
    while time.time() < end:
        if cond():
            return True
        _real_sleep(0.02)
    return False


def reset(**kw):
    FB.clear(); FB.update(kw)


def test_1_window_stays_open_until_user_confirms():
    reset()
    r = bp.open_login("v1")
    assert r["ok"] and r["open"] and "tự đăng nhập" in r["message"]
    _real_sleep(0.3)
    assert bp.login_status("v1")["open"] and not FB.get("closed")             # chưa ai đóng -> vẫn mở
    assert FB["front"] and FB["goto_timeout"] >= 120000
    FB["logged"] = True
    assert wait(lambda: bp.login_status("v1")["logged_in_at"])               # thấy đăng nhập -> lưu phiên
    assert bp.login_status("v1")["open"] and "Via đã đăng nhập Facebook" in bp.login_status("v1")["message"]
    assert bp.login_status("v1")["method"] == "window"
    assert bp.finish_login("v1")["ok"]                                          # bấm "Đã đăng nhập xong"
    assert wait(lambda: not bp.login_status("v1")["open"]) and FB["closed"] == 2   # cửa sổ + lần mở lại kiểm phiên
    assert "đã lưu phiên" in bp.login_status("v1")["message"]


def test_2_slow_facebook_does_not_close_window():
    reset(slow=True)
    r = bp.open_login("v2")
    assert r["ok"]
    _real_sleep(0.3)
    st = bp.login_status("v2")
    assert st["open"] and "tải chậm" in st["message"] and not FB.get("closed")
    FB["user_closed"] = True                                                    # chủ shop tự đóng cửa sổ
    assert wait(lambda: not bp.login_status("v2")["open"])
    assert "chưa thấy đăng nhập" in bp.login_status("v2")["message"]
    assert bp._lock("v2").acquire(blocking=False); bp._lock("v2").release()     # nhả khóa hồ sơ


def test_3_launch_errors_reported_right_away():
    reset(launch_error=RuntimeError("Failed to create a ProcessSingleton for your profile directory"))
    r = bp.open_login("v3")
    assert not r["ok"] and r["code"] == bp.PROFILE_LOCKED and "Chrome" in r["message"]
    assert not bp.login_status("v3")["open"]
    reset(launch_error=RuntimeError("Executable doesn't exist at C:/x/chrome.exe"))
    old = bp.bundled_browsers
    bp.bundled_browsers = lambda: None
    try:
        r = bp.open_login("v3")
        assert not r["ok"] and r["code"] == bp.NO_BROWSER and "Setup mới" in r["message"]
        assert FB["launch"] == ["chrome", "msedge"]                             # không có Chromium đóng kèm
    finally:
        bp.bundled_browsers = old


def test_4_bundled_chromium_tried_between_chrome_and_edge():
    reset(launch_error=RuntimeError("no chrome"))
    old = bp.bundled_browsers
    bp.bundled_browsers = lambda: TMP
    try:
        r = bp.open_login("v4")
        assert not r["ok"] and FB["launch"] == ["chrome", "chromium", "msedge"]
        assert "Setup mới" not in r["message"]
    finally:
        bp.bundled_browsers = old


def test_5_stale_lock_freed_live_lock_reported():
    d = bp.profile_dir("v5")
    (d / "lockfile").write_text("x")
    assert bp._free_stale_lock("v5") and not (d / "lockfile").exists()        # không ai giữ -> xóa được
    f = open(d / "lockfile", "w")                                              # có tiến trình giữ (Windows chặn xóa)
    try:
        held = not bp._free_stale_lock("v5")
        if held:
            reset()
            r = bp.open_login("v5")
            assert not r["ok"] and r["code"] == bp.PROFILE_LOCKED
    finally:
        f.close()


def test_5b_verification_challenge_waits_for_user_then_saves_session():
    """Facebook bắt chọn hình xe đạp / mã 2 bước: tool chỉ báo Đang chờ xác minh, không tính là đã đăng nhập
    (dù Facebook đã đặt c_user), chủ shop tự làm xong -> tool tự nhận ra, lưu phiên, mở lại không phải đăng nhập."""
    db.set_state("browser_login:v7", "")
    reset(url="https://www.facebook.com/two_step_verification/authentication/?encrypted_context=x",
          text="Chọn tất cả hình ảnh có xe đạp", cuser_early=True, tabs=2)
    assert bp.open_login("v7")["ok"]
    assert wait(lambda: bp.login_status("v7")["state"] == "challenge")
    st = bp.login_status("v7")
    assert st["open"] and "Đang chờ xác minh tài khoản" in st["message"] and "không giải hộ" in st["message"]
    assert not st["logged_in_at"] and not st["window_logged"]                    # chưa báo đã đăng nhập
    assert FB.get("closed_tabs") == 1                                           # chỉ giữ 1 tab
    FB.update(url="https://www.facebook.com/", text="Bảng feed", logged=True, uid="1000777")   # chủ shop tự giải xong
    assert wait(lambda: bp.login_status("v7")["state"] == "logged")
    assert bp.login_status("v7")["logged_in_at"] and "Via đã đăng nhập Facebook" in bp.login_status("v7")["message"]
    bp.finish_login("v7")
    assert wait(lambda: not bp.login_status("v7")["open"])
    st = bp.login_status("v7")
    assert "đã lưu phiên" in st["message"] and st["logged_in_at"]
    assert {c["name"] for c in FB["added"]} == {"c_user", "xs"} and all(c["expires"] > time.time() for c in FB["added"])
    assert db.get_state("browser_uid:v7") == "1000777"
    reset(logged=True, uid="1000777")                                           # mở lại: phiên cũ còn
    assert bp.open_login("v7")["ok"]
    assert wait(lambda: bp.login_status("v7")["state"] == "logged")
    bp.finish_login("v7"); assert wait(lambda: not bp.login_status("v7")["open"])


def test_5c_closed_during_challenge_says_so():
    reset(url="https://www.facebook.com/checkpoint/1501092823525282/", cuser_early=True)
    assert bp.open_login("v8")["ok"]
    assert wait(lambda: bp.login_status("v8")["state"] == "challenge")
    FB["user_closed"] = True
    assert wait(lambda: not bp.login_status("v8")["open"])
    assert "đang chờ xác minh" in bp.login_status("v8")["message"] and not bp.login_status("v8")["logged_in_at"]


def test_5d_login_page_and_shared_account_warning():
    reset(url="https://www.facebook.com/login/", login_form=True)
    assert bp.open_login("v9")["ok"]
    assert wait(lambda: bp.login_status("v9")["state"] == "login")
    assert "tool không gõ mật khẩu" in bp.login_status("v9")["message"]
    bp.finish_login("v9"); assert wait(lambda: not bp.login_status("v9")["open"])
    db.set_state("browser_uid:v9", "555")
    assert "khác" in bp._uid_warning("v9", "556")


def test_5e_no_solving_code():
    """Không có code bấm / gõ trong lúc cửa sổ đăng nhập mở (chỉ đọc trạng thái)."""
    src = Path("app/browser_post.py").read_text(encoding="utf-8")
    fn = src[src.index("def _window_state"):src.index("def _uid_warning")] + src[src.index("def open_login"):src.index("def finish_login")]
    for bad in (".click(", ".fill(", ".type(", "keyboard", "set_input_files", "check("):
        assert bad not in fn, bad


def test_6_missing_library_says_install_setup():
    old_f, old_a = bp.playwright_factory, bp.available
    bp.playwright_factory, bp.available = bp._playwright, lambda: False
    try:
        r = bp.open_login("v6")
        assert not r["ok"] and r["code"] == bp.NO_LIB and "Setup mới" in r["message"]
    finally:
        bp.playwright_factory, bp.available = old_f, old_a


def test_7_ui_message_next_to_button_and_done_button():
    h = Path("app/static/index.html").read_text(encoding="utf-8")
    assert 'id="pmBrLoginMsg"' in h and 'id="pmBrDone"' in h and "/api/browser/login/done" in h
    js = h[h.index("$('#pmBrLogin').onclick"):h.index("$('#pmBrDone').onclick")]
    assert "pmBrLoginMsg(r.ok, r.message)" in js and "pmBrLoginMsg(false, err.message)" in js and "toast(" not in js
    assert '@app.post("/api/browser/login/done")' in Path("app/main.py").read_text(encoding="utf-8")


if __name__ == "__main__":
    n = 0
    try:
        for name, fn in sorted(globals().items()):
            if name.startswith("test_") and callable(fn):
                fn()
                n += 1
                print("PASS", name)
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    print(f"OK {n}/{n}")
