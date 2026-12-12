"""Đăng qua trình duyệt để có giỏ hàng (12/12/2026). Trình duyệt + Meta giả lập - không mở Facebook thật.
- Có gợi ý giỏ: chọn giỏ rồi mới bấm Đăng; Lịch sử ghi đã chọn giỏ.
- Không thấy giỏ / chưa đăng nhập / checkpoint: KHÔNG bấm Đăng, publisher đăng qua API, Lịch sử ghi rõ lý do.
- Đã bấm Đăng mà chưa xác nhận: không bao giờ đăng lại qua API.
- Page không bật: Lịch sử nói rõ API không gắn được giỏ hàng.
Chạy: .venv\\Scripts\\python.exe -m tests.test_browser_post"""
import re
import shutil
import tempfile
from pathlib import Path

from app import browser_post as bp
from app import config as cfg
from app import db
from app import meta_client as meta
from app import publisher as pub

TMP = Path(tempfile.mkdtemp(prefix="rap_bp_"))
db.DB_PATH = TMP / "app.db"
db._initialized = False
cfg.LOG_DIR = TMP / "logs"
PAGE = {"drive_folder": "16. Her Daily look", "page_name": "Her Daily look", "page_id": "111", "enabled": True,
        "browser_cart": True}
bp.via_for_page = lambda page: {"id": "v1", "name": "Via 1"}
bp._wait_for = lambda fn, seconds, step=1.0: fn()          # không chờ thật
bp.time.sleep = lambda *_: None
S = {**cfg.DEFAULT_SETTINGS, "dry_run": False}
FB = {}
LOG = []


class Loc:
    def __init__(self, key, items=1):
        self.key, self.items = key, items

    def count(self):
        return self.items

    def nth(self, i):
        return self

    @property
    def first(self):
        return self

    def is_visible(self):
        return self.items > 0

    def is_enabled(self):
        return True

    def click(self):
        LOG.append(("click", self.key))

    def set_input_files(self, f):
        LOG.append(("file", f))


class Kb:
    def insert_text(self, t):
        LOG.append(("text", t))


class Page:
    keyboard = Kb()

    def __init__(self):
        self.url = ""

    def goto(self, url, **k):
        LOG.append(("goto", url))
        self.url = "https://www.facebook.com/login" if not FB.get("logged_in") else url

    def screenshot(self, path):
        Path(path).write_bytes(b"png")

    def inner_text(self, sel):
        return "Facebook yêu cầu xác minh danh tính" if FB.get("checkpoint") else "Tạo thước phim"

    def locator(self, sel):
        if sel == "input[name=email]":
            return Loc("email", 0 if FB.get("logged_in") else 1)
        return Loc(sel)

    def get_by_role(self, role, name=None):
        pat = name.pattern if isinstance(name, re.Pattern) else str(name)
        if "giỏ hàng" in pat:
            return Loc("cart", 1 if FB.get("cart") else 0)
        if "Tiếp" in pat:
            return Loc("next", 0)
        if "Đăng" in pat:
            return Loc("post", 1)
        return Loc(pat, 0)

    def get_by_text(self, pat):
        p = pat.pattern if isinstance(pat, re.Pattern) else str(pat)
        if "giỏ hàng" in p:
            return Loc("cart", 1 if FB.get("cart") else 0)
        if "đã đăng" in p:
            return Loc("done", 1 if FB.get("done", True) else 0)
        return Loc(p, 0)


class Ctx:
    def __init__(self):
        self.pages = [Page()]

    def close(self):
        LOG.append(("close",))

    def cookies(self, url):
        return [{"name": "c_user"}] if FB.get("logged_in") else []


class Chromium:
    def launch_persistent_context(self, d, **k):
        LOG.append(("launch", k.get("channel")))
        return Ctx()


class PW:
    chromium = Chromium()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


bp.playwright_factory = PW
JOB = {"id": "j1", "page_folder": PAGE["drive_folder"], "code": "12.12.2", "page_id": "111"}
CAP = "Áo đẹp\nLink mua giảm 20%: https://shopee.vn/product/1/2\n#a"


def test_1_cart_chosen_before_post():
    FB.clear(); FB.update(logged_in=True, cart=True); LOG.clear()
    r = bp.post_reel(JOB, PAGE, "clip.mp4", CAP, S, on_submit=lambda: LOG.append(("submit-mark",)))
    assert r["ok"] and r["submitted"] and r["cart"]
    acts = [x for x in LOG if x[0] in ("file", "text", "click", "submit-mark")]
    assert acts == [("file", "clip.mp4"), ("click", "[contenteditable=true][role=textbox], div[contenteditable=true], textarea"),
                    ("text", CAP), ("click", "cart"), ("submit-mark",), ("click", "post")]   # chọn giỏ TRƯỚC khi Đăng
    assert ("goto", "https://business.facebook.com/latest/reels_composer/?asset_id=111") in LOG
    assert len(r["shots"]) >= 5 and all(Path(x).exists() for x in r["shots"])


def test_2_no_cart_not_logged_in_checkpoint_never_click_post():
    for flags, code in (({"logged_in": True, "cart": False}, bp.NO_CART), ({"logged_in": False}, bp.NOT_LOGGED_IN),
                        ({"logged_in": True, "cart": True, "checkpoint": True}, bp.CHECKPOINT)):
        FB.clear(); FB.update(flags); LOG.clear()
        r = bp.post_reel(JOB, PAGE, "clip.mp4", CAP, S)
        assert not r["ok"] and not r["submitted"] and r["code"] == code, (flags, r)
        assert ("click", "post") not in LOG and ("close",) in LOG


def test_2b_missing_library_falls_back_with_clear_reason():
    old_f, old_a = bp.playwright_factory, bp.available
    bp.playwright_factory, bp.available = bp._playwright, lambda: False
    try:
        r = bp.post_reel(JOB, PAGE, "clip.mp4", CAP, S)
        assert not r["submitted"] and r["code"] == bp.NO_LIB and "Setup mới" in r["message"]
        assert not bp.open_login("v1")["ok"]
    finally:
        bp.playwright_factory, bp.available = old_f, old_a


def test_3_submitted_but_unconfirmed():
    FB.clear(); FB.update(logged_in=True, cart=True, done=False); LOG.clear()
    r = bp.post_reel(JOB, PAGE, "clip.mp4", CAP, S)
    assert r["submitted"] and not r["ok"] and r["code"] == bp.UNCONFIRMED


# ---------------- publisher: dùng kết quả trình duyệt ----------------
def _job(jid):
    j = {"id": jid, "page_folder": PAGE["drive_folder"], "page_name": "Her Daily look", "page_id": "111", "code": "12.12.2",
         "session": 2, "clip_id": jid + "c", "clip_name": "12.12.2.mp4", "clip_path": ".done/12.12.2.mp4", "clip_size": 1,
         "txt_hash": "", "caption": CAP, "comment": "", "status": pub.POSTING, "step": "DOWNLOADED", "run_at": db.now_iso(),
         "attempts": 0, "dry_run": 0, "video_id": None, "post_id": None, "created_at": db.now_iso(),
         "updated_at": db.now_iso()}
    db.insert_job(j)
    return db.get_job(jid)


REELS = [["r_old"]]
meta.page_reel_ids = lambda *a, **k: list(REELS[0])
pub._sleep = lambda *_: None
AFTER = []
pub._after_finish = lambda job, s, token: AFTER.append(job["video_id"]) or job


def test_4_publisher_browser_ok_finds_new_reel_and_marks_cart():
    bp_post = bp.post_reel
    def fake(job, page, clip, cap, s, on_submit=None):
        on_submit(); REELS[0] = ["r_new", "r_old"]
        return {"ok": True, "submitted": True, "cart": True, "code": "BROWSER_POSTED", "message": "", "shots": []}
    bp.post_reel = fake
    try:
        j = _job("p1")
        pub._browser_try(j, PAGE, "clip.mp4", CAP, S, "tok", "v27.0", 30)
        assert AFTER == ["r_new"]
        j = db.get_job("p1")
        assert j["cart_status"] == pub.CART_BROWSER and pub.cart_info(j)["state"] == "browser"
        assert "đã bấm chọn gợi ý giỏ hàng" in pub.cart_info(j)["text"]
    finally:
        bp.post_reel = bp_post


def test_5_publisher_not_submitted_falls_back_to_api_with_reason():
    bp_post = bp.post_reel
    bp.post_reel = lambda *a, **k: {"ok": False, "submitted": False, "cart": False, "code": bp.NO_CART,
                                    "message": bp.REASON[bp.NO_CART], "shots": []}
    try:
        j = _job("p2")
        assert pub._browser_try(j, PAGE, "clip.mp4", CAP, S, "tok", "v27.0", 30) is None     # -> đăng tiếp qua API
        info = pub.cart_info(db.get_job("p2"))
        assert info["state"] == "fallback" and "CHƯA gắn" in info["text"] and "không hiện gợi ý giỏ hàng" in info["text"]
    finally:
        bp.post_reel = bp_post


def test_6_submitted_unconfirmed_never_reposts():
    bp_post = bp.post_reel
    bp.post_reel = lambda job, page, clip, cap, s, on_submit=None: (on_submit(), {
        "ok": False, "submitted": True, "cart": True, "code": bp.UNCONFIRMED, "message": "x", "shots": []})[1]
    REELS[0] = ["r_old"]
    try:
        j = _job("p3")
        r = pub._browser_try(j, PAGE, "clip.mp4", CAP, S, "tok", "v27.0", 30)
        assert r["status"] == pub.NEEDS_CHECK and "không tự đăng lại" in r["error_message"]
        j = db.get_job("p3")
        db.update_job("p3", status=pub.RETRY_WAIT, step="BROWSER_SUBMITTED")       # giả lập tắt app giữa chừng
        r2 = pub.publish(db.get_job("p3"))
        assert r2["status"] == pub.NEEDS_CHECK and r2["error_code"] == bp.UNCONFIRMED
    finally:
        bp.post_reel = bp_post


def test_7_api_post_says_no_cart_and_ui_has_switch_warning():
    j = _job("p4")
    info = pub.cart_info(j)
    assert info["state"] == "api_no_cart" and "đăng qua API nên không gắn được giỏ hàng" in info["text"]
    assert "chỉ là link bấm được" in info["text"]
    h = Path("app/static/index.html").read_text(encoding="utf-8")
    assert 'id="pmBr"' in h and "dễ bị Facebook kiểm tra tài khoản" in h.replace("Dễ", "dễ") and "browser_cart: $('#pmBr').checked" in h
    assert "j.cart" in h
    assert not bp.enabled({"page_id": "1"})                                          # mặc định tắt
    src = Path("app/browser_post.py").read_text(encoding="utf-8")
    assert "password" not in src.lower().replace("mật khẩu", "")                   # không gõ / lưu mật khẩu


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
