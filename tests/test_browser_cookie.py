"""Đăng nhập Facebook cho via bằng cookie (14/12/2026). Trình duyệt giả lập - không mở Facebook thật.
- Đọc cookie dạng chuỗi / JSON (mảng, {"cookies": [...]}, {tên: giá trị}) / Netscape, chỉ giữ cookie facebook.com.
- Thiếu c_user / xs, sai định dạng, hết hạn: báo rõ thiếu gì, không mở trình duyệt, không báo đã đăng nhập.
- Nạp vào hồ sơ của via -> mở khung đăng Reel của Page: chỉ báo đã đăng nhập khi mở được; không đạt thì trả lại
  cookie cũ. Cookie không vào log, không vào SQLite / config, không trả lại cho giao diện.
Chạy: .venv\\Scripts\\python.exe -m tests.test_browser_cookie"""
import json
import logging
import shutil
import tempfile
import time
from pathlib import Path

from app import browser_post as bp
from app import config as cfg
from app import db
from app.logs import log

TMP = Path(tempfile.mkdtemp(prefix="rap_ck_"))
db.DB_PATH = TMP / "app.db"
db._initialized = False
cfg.LOG_DIR = TMP / "logs"
PAGE = {"drive_folder": "16. Her Daily look", "page_name": "Her Daily look", "page_id": "111", "enabled": True}
bp._wait_for = lambda fn, seconds, step=1.0: fn()
bp.time.sleep = lambda *_: None
S = {**cfg.DEFAULT_SETTINGS}
SECRET_XS = "41%3AzzSECRETxsVALUEzz%3A2%3A1700000000"
UID = "100012345678901"
GOOD = f"c_user={UID}; xs={SECRET_XS}; fr=0abcFRvalue.1.2; datr=DATRvalue"
FB = {}      # "valid": các cookie Facebook coi là còn phiên; "access": tài khoản có quyền đăng Reel cho Page
LOG = []


class _Cap(logging.Handler):
    def emit(self, rec):
        LOG.append(rec.getMessage())


log.addHandler(_Cap())


class Loc:
    def __init__(self, n):
        self.n = n

    def count(self):
        return self.n

    def nth(self, i):
        return self

    def is_visible(self):
        return self.n > 0


class Page:
    def __init__(self, ctx):
        self.ctx, self.url = ctx, ""

    def _session(self):
        return self.ctx.jar.get("xs") == FB.get("valid_xs") and self.ctx.jar.get("c_user") == FB.get("valid_uid")

    def goto(self, url, **k):
        if not self._session():
            self.ctx.jar.pop("c_user", None)          # Facebook xóa phiên không hợp lệ
            self.url = "https://www.facebook.com/login/?next=x"
        else:
            self.url = url

    def screenshot(self, path):
        Path(path).write_bytes(b"png")

    def inner_text(self, sel):
        return "Vui lòng xác minh danh tính" if FB.get("checkpoint") else "Meta Business Suite"

    def locator(self, sel):
        if sel == "input[name=email]":
            return Loc(0 if "login" not in self.url else 1)
        if sel == "input[type=file]":
            return Loc(1 if self._session() and FB.get("access") else 0)
        return Loc(0)


class Ctx:
    def __init__(self):
        self.jar = dict(FB.get("profile", {}))
        self.pages = [Page(self)]

    def cookies(self, url):
        return [{"name": k, "value": v, "domain": ".facebook.com", "path": "/", "sameSite": "None"} for k, v in self.jar.items()]

    def clear_cookies(self):
        self.jar = {}

    def add_cookies(self, cs):
        for c in cs:
            assert c["domain"] == ".facebook.com" and c["path"] and c["sameSite"] in ("None", "Lax", "Strict")
            self.jar[c["name"]] = c["value"]

    def close(self):
        FB["profile"] = dict(self.jar)                 # hồ sơ trình duyệt giữ cookie sau khi đóng
        FB["launches"] = FB.get("launches", 0) + 1


class PW:
    class chromium:
        @staticmethod
        def launch_persistent_context(d, **k):
            return Ctx()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


bp.playwright_factory = PW


def reset(**kw):
    FB.clear(); FB.update(valid_xs=SECRET_XS, valid_uid=UID, access=True); FB.update(kw); LOG.clear()


def no_leak():
    blob = "\n".join(LOG)
    for f in (cfg.LOG_DIR.rglob("*.log") if cfg.LOG_DIR.exists() else []):
        blob += f.read_text(encoding="utf-8", errors="ignore")
    con = db.connect() if hasattr(db, "connect") else None
    rows = []
    if con is not None:
        rows = [str(r) for r in con.execute("SELECT * FROM app_state").fetchall()]
    blob += "\n".join(rows)
    assert SECRET_XS not in blob and "DATRvalue" not in blob and "FRvalue" not in blob


def test_1_parse_formats():
    p = bp.parse_cookies("Cookie: " + GOOD)
    assert p["ok"] and p["format"] == "chuỗi" and {c["name"] for c in p["cookies"]} == {"c_user", "xs", "fr", "datr"}
    assert all(c["domain"] == ".facebook.com" and c["secure"] for c in p["cookies"])
    future = time.time() + 86400 * 30
    arr = [{"domain": ".facebook.com", "name": "c_user", "value": UID, "expirationDate": future, "sameSite": "no_restriction", "httpOnly": False},
           {"domain": ".facebook.com", "name": "xs", "value": SECRET_XS, "expirationDate": future, "sameSite": "lax", "httpOnly": True},
           {"domain": ".google.com", "name": "SID", "value": "g"}]
    p = bp.parse_cookies(json.dumps(arr))
    assert p["ok"] and p["format"] == "JSON" and len(p["cookies"]) == 2 and "bỏ 1 cookie của trang khác" in p["message"]
    xs = next(c for c in p["cookies"] if c["name"] == "xs")
    assert xs["sameSite"] == "Lax" and xs["httpOnly"] and abs(xs["expires"] - future) < 1
    assert bp.parse_cookies(json.dumps({"cookies": arr}))["ok"]                         # dạng storage state
    assert bp.parse_cookies(json.dumps({"c_user": UID, "xs": SECRET_XS}))["ok"]          # {tên: giá trị}
    ms = [{**arr[0], "expirationDate": future * 1000}, arr[1]]                           # mili giây
    assert bp.parse_cookies(json.dumps(ms))["ok"]
    net = f".facebook.com\tTRUE\t/\tTRUE\t{int(future)}\tc_user\t{UID}\n.facebook.com\tTRUE\t/\tTRUE\t{int(future)}\txs\t{SECRET_XS}"
    p = bp.parse_cookies(net)
    assert p["ok"] and p["format"] == "Netscape"
    for msg in [p["message"] for p in (bp.parse_cookies(GOOD), bp.parse_cookies(json.dumps(arr)))]:
        assert SECRET_XS not in msg and UID not in msg                                   # thông báo không lộ cookie


def test_2_parse_errors_say_what_is_missing():
    assert bp.parse_cookies("")["message"] == "Chưa dán cookie."
    p = bp.parse_cookies("fr=abc; datr=x")
    assert not p["ok"] and p["missing"] == ["c_user", "xs"] and "thiếu c_user, xs" in p["message"]
    p = bp.parse_cookies(f"c_user={UID}")
    assert not p["ok"] and p["missing"] == ["xs"] and "thiếu xs" in p["message"]
    p = bp.parse_cookies('[{"name": "c_user", "value": 1')
    assert not p["ok"] and "JSON bị lỗi định dạng" in p["message"]
    p = bp.parse_cookies(json.dumps([{"domain": ".google.com", "name": "c_user", "value": UID}]))
    assert not p["ok"] and "không phải của facebook.com" in p["message"]
    old = time.time() - 3600
    p = bp.parse_cookies(json.dumps([{"domain": ".facebook.com", "name": "c_user", "value": UID, "expirationDate": old},
                                     {"domain": ".facebook.com", "name": "xs", "value": SECRET_XS, "expirationDate": old}]))
    assert not p["ok"] and "hết hạn" in p["message"]
    p = bp.parse_cookies("c_user=abc; xs=1")
    assert not p["ok"] and "c_user phải là dãy số" in p["message"]


def test_3_bad_cookie_never_opens_browser_or_claims_login():
    reset()
    r = bp.login_cookie("v1", PAGE, "xs=only")
    assert not r["ok"] and r["code"] == bp.COOKIE_BAD and "thiếu c_user" in r["message"]
    assert FB.get("launches", 0) == 0 and not db.get_state("browser_login:v1")


def test_4_good_cookie_logs_in_and_checks_page_composer():
    reset()
    r = bp.login_cookie("v1", PAGE, GOOD, S)
    assert r["ok"] and r["code"] == bp.COOKIE_OK and "Đã đăng nhập Facebook bằng cookie" in r["message"]
    assert FB["profile"]["xs"] == SECRET_XS                                              # cookie nằm trong hồ sơ của via
    st = bp.login_status("v1")
    assert st["logged_in_at"] and st["method"] == "cookie"
    assert any("BROWSER_COOKIE_OK via=v1" in x for x in LOG)
    no_leak()


def test_5_expired_cookie_restores_previous_login():
    reset(profile={"c_user": "999", "xs": "OLDxs"})
    db.set_state("browser_login:v2", "2026-12-01T10:00:00")
    r = bp.login_cookie("v2", PAGE, GOOD.replace(SECRET_XS, "41%3Aexpired"), S)
    assert not r["ok"] and r["code"] == bp.COOKIE_EXPIRED and "Cookie hết hạn hoặc không hợp lệ" in r["message"]
    assert FB["profile"] == {"c_user": "999", "xs": "OLDxs"}                              # trả lại cookie cũ
    assert db.get_state("browser_login:v2") == "2026-12-01T10:00:00"                     # không ghi đã đăng nhập mới
    no_leak()


def test_6_wrong_via_and_checkpoint():
    reset(access=False)
    r = bp.login_cookie("v3", PAGE, GOOD, S)
    assert not r["ok"] and r["code"] == bp.COOKIE_WRONG_VIA and "không đúng via" in r["message"]
    assert not db.get_state("browser_login:v3") and FB["profile"] == {}
    reset(checkpoint=True)
    r = bp.login_cookie("v3", PAGE, GOOD, S)
    assert not r["ok"] and r["code"] == bp.CHECKPOINT and "không vượt qua" in r["message"]
    no_leak()


def test_7_busy_profile_and_endpoint_never_echoes_cookie():
    reset()
    lk = bp._lock("v4"); lk.acquire()
    try:
        r = bp.login_cookie("v4", PAGE, GOOD, S)
        assert not r["ok"] and "đang bận" in r["message"]
    finally:
        lk.release()
    src = Path("app/main.py").read_text(encoding="utf-8")
    ep = src[src.index('@app.post("/api/browser/cookie")'):src.index('@app.get("/api/browser/status")')]
    assert 'return {"ok": r["ok"], "code": r["code"], "message": r["message"], "via": via["name"]}' in ep
    assert "log." not in ep and "set_state" not in ep
    bsrc = Path("app/browser_post.py").read_text(encoding="utf-8")
    fn = bsrc[bsrc.index("def login_cookie"):bsrc.index("class _Restore")]
    for line in fn.splitlines():
        if "log." in line:
            assert "text" not in line and "pc[\"cookies\"]" not in line.replace("len(pc[\"cookies\"])", "")


def test_8_ui_cookie_box():
    h = Path("app/static/index.html").read_text(encoding="utf-8")
    sec = h[h.index('data-sec="browser"'):h.index('<div class="pmFoot">')]
    assert 'id="pmBrCk"' in sec and 'id="pmBrCkSave"' in sec and 'id="pmBrLogin"' in sec
    assert "không hiện lại, không ghi log, không gửi đi đâu" in sec
    assert "-webkit-text-security:disc" in h                                             # che chữ khi dán
    js = h[h.index("$('#pmBrCkSave').onclick"):h.index("$('#pmBrLogin').onclick")]
    assert "/api/browser/cookie" in js and "$('#pmBrCk').value = ''" in js and "localStorage" not in js
    assert "Đã đăng nhập Facebook bằng cookie" in js
    assert "$('#pmBrCk').value = ''; }" in h                                             # đóng cửa sổ xóa ô cookie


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
