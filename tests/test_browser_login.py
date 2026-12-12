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


class Page:
    def bring_to_front(self):
        FB["front"] = True

    def goto(self, url, **k):
        FB["goto_timeout"] = k.get("timeout")
        if FB.get("slow"):
            raise TimeoutError("Timeout 120000ms exceeded")


class Ctx:
    def __init__(self):
        self._pages = [Page()]
        FB["ctx"] = self

    @property
    def pages(self):
        if FB.get("user_closed"):
            return []
        return self._pages

    def cookies(self, url):
        return [{"name": "c_user", "value": "1"}] if FB.get("logged") else []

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
    assert bp.login_status("v1")["open"] and "Đã đăng nhập" in bp.login_status("v1")["message"]
    assert bp.login_status("v1")["method"] == "window"
    assert bp.finish_login("v1")["ok"]                                          # bấm "Đã đăng nhập xong"
    assert wait(lambda: not bp.login_status("v1")["open"]) and FB["closed"] == 1
    assert "đã đóng cửa sổ" in bp.login_status("v1")["message"]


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
