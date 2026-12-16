"""Đăng qua trình duyệt + biểu ngữ sản phẩm (13/12/2026). Trình duyệt + Meta giả lập - không mở Facebook thật.
- Thấy dòng "liên kết tiếp thị": bấm Tùy chỉnh -> nhập link chính vào URL -> chờ dấu tích xanh -> Tên liên kết
  "Link giảm 20%" -> Lưu -> rồi mới Đăng.
- Không thấy dòng / link không có tích xanh: mặc định vẫn đăng + Lịch sử báo CHƯA gắn; Page đặt "dừng" thì không đăng.
- Chưa đăng nhập / checkpoint: KHÔNG bấm Đăng, publisher đăng qua API, Lịch sử ghi lý do.
- Đã bấm Đăng mà chưa xác nhận: không bao giờ đăng lại qua API.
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
S = {**cfg.DEFAULT_SETTINGS, "dry_run": False, "browser_entry": "business"}   # giả lập khung đăng business (cách cũ)
FB = {}
LOG = []
MAIN = "https://shopee.vn/product/1/2"


def _pat(x):
    p = x.pattern if isinstance(x, re.Pattern) else str(x)
    return p.replace("\\s+", " ").replace("\\ ", " ")


class Loc:
    def __init__(self, key, items=1, on_click=None, on_fill=None):
        self.key, self.items, self.on_click, self.on_fill = key, items, on_click, on_fill

    def count(self):
        return self.items() if callable(self.items) else self.items

    def nth(self, i):
        return self

    @property
    def first(self):
        return self

    def is_visible(self):
        return self.count() > 0

    def is_enabled(self):
        return True

    def click(self):
        LOG.append(("click", self.key))
        if self.on_click:
            self.on_click()

    def input_value(self):
        return getattr(self, "val", "")

    def get_attribute(self, name):
        if self.key == "ai" and name == "aria-checked":     # công tắc "Thêm nhãn AI" (màn hình Cài đặt trước Đăng)
            return "true" if FB.get("ai_on") else "false"
        return None

    def fill(self, v):
        self.val = v
        LOG.append(("fill", self.key, v))
        if self.on_fill:
            self.on_fill(v)

    def set_input_files(self, f):
        LOG.append(("file", f))

    def filter(self, has_text=None):
        return self

    def locator(self, sel):
        if sel.startswith("xpath=ancestor") and ("Chi tiết về thước phim" in sel or "Tùy chỉnh" in sel):   # cột nhập bên trái
            return Form()
        return Loc(sel, 0)


class Form(Loc):
    """Cột nhập bên trái khung đăng Reel. FB["custom_right"]: nút Tùy chỉnh chỉ có ở chỗ khác (khung xem trước)."""
    def __init__(self):
        super().__init__("form", 1)

    def _left(self, pat):
        return "Tùy chỉnh" in _pat(pat) and FB.get("custom_right")

    def get_by_role(self, role, name=None):
        return Loc("custom-right", 0) if self._left(name) else Page().get_by_role(role, name)

    def get_by_text(self, pat):
        return Loc("custom-right", 0) if self._left(pat) else Page().get_by_text(pat)

    def get_by_label(self, pat):
        return Loc(_pat(pat), 0)


class Dialog(Loc):
    """Cửa sổ Thêm liên kết sản phẩm."""

    def get_by_label(self, pat):
        p = _pat(pat)
        if FB.get("new_ui") and ("URL" in p or "Tên liên kết" in p or "Lưu" in p):
            return Loc(p, 0)                 # giao diện mới: ô không có nhãn gắn kèm
        if "URL" in p:
            return Loc("url", 1, on_fill=lambda v: FB.__setitem__("url", v))
        if "Tên liên kết" in p:
            return Loc("name", 1)
        if "hợp lệ" in p:   # dấu tích xanh: chỉ khi đã nhập link và Facebook nhận link
            return Loc("valid", lambda: 1 if FB.get("url") and FB.get("link_ok", True) else 0)
        return Loc(p, 0)

    def get_by_text(self, pat):
        if "không hợp lệ" in _pat(pat):
            return Loc("invalid", lambda: 1 if FB.get("url") and FB.get("link_bad") else 0)
        if FB.get("new_ui") and "Lưu" in _pat(pat):
            return Loc("save", 1, on_click=lambda: FB.__setitem__("dialog", False))
        return Loc(_pat(pat), 0)

    def get_by_role(self, role, name=None):
        p = _pat(name)
        if FB.get("new_ui") and role in ("button", "textbox", "link", "menuitem"):
            return Loc(p, 0)                 # giao diện mới: không có vai trò / tên truy cập
        if role == "button" and "Lưu" in p:
            return Loc("save", 1, on_click=lambda: FB.__setitem__("dialog", False))
        if role == "img":
            return Loc("img", 0)
        return Loc("textbox", 1)

    def get_by_placeholder(self, pat):
        if FB.get("new_ui") and "URL" in _pat(pat):
            return Boxes().nth(0)
        return Loc(_pat(pat), 0)

    def locator(self, sel):
        if FB.get("new_ui") and sel.startswith("input:not"):   # 2 ô: URL + Tên liên kết
            return Boxes()
        return Loc(sel, 0)


class Boxes(Loc):
    def __init__(self):
        super().__init__("boxes", 2)
        if "boxes" not in FB:   # cùng 2 ô cho mọi lần tìm (như trang thật)
            FB["boxes"] = [Loc("url", 1, on_fill=lambda v: FB.__setitem__("url", v)), Loc("name", 1)]
        self.items_ = FB["boxes"]

    def nth(self, i):
        return self.items_[i]


class Chooser:
    """page.expect_file_chooser(): Facebook mở hộp chọn file khi bấm Thêm video; tool giao file thẳng cho hộp đó."""
    def __enter__(self):
        return self

    def __exit__(self, *a):
        if not FB.get("chooser_open"):
            raise TimeoutError("no file chooser")
        return False

    @property
    def value(self):
        return self

    def set_files(self, f):
        LOG.append(("file", f)); FB["uploaded"] = True


class Kb:
    def insert_text(self, t):
        LOG.append(("text", t))


class Page:
    keyboard = Kb()

    def __init__(self):
        self.url = ""

    def goto(self, url, **k):
        LOG.append(("goto", url))
        self.url = "https://www.facebook.com/login" if not FB.get("logged_in") or FB.get("relogin") else url

    def screenshot(self, path):
        Path(path).write_bytes(b"png")

    def is_closed(self):
        return bool(FB.get("closed"))

    def wait_for_timeout(self, ms):
        import threading as _t
        _t.Event().wait(0.02)

    def bring_to_front(self):
        LOG.append(("front",))

    def inner_text(self, sel):
        return "Facebook yêu cầu xác minh danh tính" if FB.get("checkpoint") else "Tạo thước phim"

    def locator(self, sel):
        if sel in ("input[name=email]", "input[name=pass]"):
            return Loc("email", 0 if FB.get("logged_in") and not FB.get("relogin") else 1)
        if sel == "input[type=file]":
            return Loc(sel, 0 if FB.get("new_ui") else 1)      # giao diện mới: không có ô chọn file sẵn
        if sel == "[aria-modal=true]":
            return Dialog("dialog", lambda: 1 if FB.get("dialog") else 0)
        if "contenteditable" in sel or sel in ("textarea", "video"):
            return Loc(sel, 0 if FB.get("new_ui") and "contenteditable" in sel else 1)
        return Loc(sel, 0)

    def get_by_placeholder(self, pat):
        if "Cho người xem biết" in _pat(pat):
            return Loc("caption", 1)
        return Loc(_pat(pat), 0)

    def get_by_label(self, pat):
        if "Thêm video" in _pat(pat):
            return Loc("add_video_aria", 0)
        return Loc(_pat(pat), 0)

    def expect_file_chooser(self, timeout=None):
        return Chooser()

    def get_by_role(self, role, name=None):
        p = _pat(name)
        if role == "switch" and "nhãn AI" in p:
            return Loc("ai", 0 if FB.get("no_ai_switch") else 1, on_click=lambda: FB.__setitem__("ai_on", True))
        if role == "dialog":
            return Dialog("dialog", lambda: 0 if FB.get("new_ui") else (1 if FB.get("dialog") else 0))
        if "Thêm video" in p:
            return Loc("add_video", 0 if FB.get("uploaded") or FB.get("no_add_btn") else 1,
                       on_click=lambda: FB.__setitem__("chooser_open", True))
        if FB.get("new_ui") and "Tùy chỉnh" in p:
            return Loc("custom-role", 0)        # giao diện mới: Tùy chỉnh không phải nút có tên
        if "Tùy chỉnh" in p:
            return Loc("custom", 1 if FB.get("affil") else 0, on_click=lambda: FB.__setitem__("dialog", True))
        if "Tiếp" in p:
            return Loc("next", 0)
        if "Đăng" in p:
            return Loc("post", 1)
        return Loc(p, 0)

    def get_by_text(self, pat):
        p = _pat(pat)
        if "Đã thêm sản phẩm" in p:       # màn hình Cài đặt: "Đã thêm sản phẩm liên kết tiếp thị"
            return Loc("added", 1 if FB.get("added") else 0)
        if "liên kết tiếp thị" in p:
            return Loc("affil", 1 if FB.get("affil") else 0)
        if "Tùy chỉnh" in p and FB.get("custom_right"):
            return Loc("custom-right", 1)          # nút Tùy chỉnh ở chỗ khác trên trang: tool không được bấm
        if "Tùy chỉnh" in p and FB.get("new_ui"):
            return Loc("custom", 1 if FB.get("affil") and not FB.get("no_custom") else 0,
                       on_click=lambda: FB.__setitem__("dialog", True))
        if "đã đăng" in p:
            return Loc("done", 1 if FB.get("done", True) else 0)
        return Loc(p, 0)


class Ctx:
    def __init__(self):
        self.pages = [Page()]

    def close(self):
        LOG.append(("close",))

    def cookies(self, url):
        ex = 1000.0 if FB.get("expired") else -1
        return [{"name": "c_user", "value": "1", "expires": -1}, {"name": "xs", "value": "x", "expires": ex}] \
            if FB.get("logged_in") else []

    def clear_cookies(self):
        LOG.append(("clear_cookies",)); FB["logged_in"] = False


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
CAP = f"Áo đẹp\n{MAIN}\n💬 Nhắn tin Page để nhận đủ link\n#a"


def _logged():
    db.set_state("browser_login:v1", db.now_iso())    # via đã đăng nhập trong tool


def acts():
    return [x for x in LOG if x[0] in ("file", "text", "click", "fill", "submit-mark")]


def test_1_banner_customized_saved_before_post():
    FB.clear(); _logged(); FB.update(logged_in=True, affil=True); LOG.clear()
    r = bp.post_reel(JOB, PAGE, "clip.mp4", CAP, S, on_submit=lambda: LOG.append(("submit-mark",)), main_link=MAIN)
    assert r["ok"] and r["submitted"] and r["banner"] and r["cart"]
    a = acts()
    want = [("click", "custom"), ("fill", "url", MAIN), ("fill", "name", "Link giảm 20%"), ("click", "save"),
            ("submit-mark",), ("click", "post")]
    assert [x for x in a if x in want] == want, a                       # Lưu biểu ngữ xong mới bấm Đăng
    assert ("text", CAP) in a and a.index(("text", CAP)) < a.index(("click", "custom"))
    assert ("goto", "https://business.facebook.com/latest/reels_composer/?asset_id=111") in LOG
    assert "biểu ngữ sản phẩm \"Link giảm 20%\"" in r["message"]
    assert len(r["shots"]) >= 6 and all(Path(x).exists() for x in r["shots"])


def test_2_banner_problems_stop_browser_never_click_post():
    """Không hiện Tùy chỉnh / link không tích xanh: dừng phần trình duyệt, KHÔNG bấm Đăng (publisher đăng API thay thế)."""
    for flags, code in (({"affil": False}, bp.NO_AFFIL), ({"affil": True, "link_ok": False}, bp.LINK_NOT_OK),
                        ({"affil": True, "link_bad": True, "link_ok": False}, bp.LINK_NOT_OK)):
        FB.clear(); _logged(); FB.update(logged_in=True, **flags); LOG.clear()
        r = bp.post_reel(JOB, PAGE, "clip.mp4", CAP, S, main_link=MAIN)
        assert not r["submitted"] and not r["ok"] and not r["banner"] and r["banner_code"] == code == r["code"], (flags, r)
        assert ("click", "save") not in LOG and ("click", "post") not in LOG and r["banner_message"]


def test_2b_banner_fail_page_stops_never_posts():
    FB.clear(); _logged(); FB.update(logged_in=True, affil=False); LOG.clear()
    r = bp.post_reel(JOB, PAGE, "clip.mp4", CAP, S, main_link=MAIN, on_banner_fail="stop")
    assert not r["submitted"] and r["code"] == bp.BANNER_STOP and ("click", "post") not in LOG


def test_2c_not_logged_in_or_checkpoint_never_click_post():
    for flags, code in (({"logged_in": False}, bp.NOT_LOGGED_IN),
                        ({"logged_in": True, "affil": True, "checkpoint": True}, bp.CHECKPOINT)):
        FB.clear(); _logged(); FB.update(flags); LOG.clear()
        r = bp.post_reel(JOB, PAGE, "clip.mp4", CAP, S, main_link=MAIN)
        assert not r["ok"] and not r["submitted"] and r["code"] == code, (flags, r)
        assert ("click", "post") not in LOG and ("close",) in LOG


def test_2d_missing_library_falls_back_with_clear_reason():
    _logged()
    old_f, old_a = bp.playwright_factory, bp.available
    bp.playwright_factory, bp.available = bp._playwright, lambda: False
    try:
        r = bp.post_reel(JOB, PAGE, "clip.mp4", CAP, S)
        assert not r["submitted"] and r["code"] == bp.NO_LIB and "Setup mới" in r["message"]
        assert not bp.open_login("v1")["ok"]
    finally:
        bp.playwright_factory, bp.available = old_f, old_a


def test_3_submitted_but_unconfirmed():
    FB.clear(); _logged(); FB.update(logged_in=True, affil=True, done=False); LOG.clear()
    r = bp.post_reel(JOB, PAGE, "clip.mp4", CAP, S, main_link=MAIN)
    assert r["submitted"] and not r["ok"] and r["code"] == bp.UNCONFIRMED


# ---------------- publisher: dùng kết quả trình duyệt ----------------
def _job(jid):
    j = {"id": jid, "page_folder": PAGE["drive_folder"], "page_name": "Her Daily look", "page_id": "111", "code": "12.12.2",
         "session": 2, "clip_id": jid + "c", "clip_name": "12.12.2.mp4", "clip_path": ".done/12.12.2.mp4", "clip_size": 1,
         "txt_hash": "", "caption": "Áo đẹp\n💬 Nhắn tin Page để nhận đủ link\n#a", "comment": "", "status": pub.POSTING,
         "step": "DOWNLOADED", "run_at": db.now_iso(), "attempts": 0, "dry_run": 0, "video_id": None, "post_id": None,
         "created_at": db.now_iso(), "updated_at": db.now_iso()}
    db.insert_job(j)
    return db.get_job(jid)


db.set_link(PAGE["drive_folder"], "12.12.2", "https://s.shopee.vn/X1", "Áo", "Áo", "", "[]")
db._q("UPDATE post_links SET caption_url=? WHERE page_folder=? AND code=?", (MAIN, PAGE["drive_folder"], "12.12.2"))
REELS = [["r_old"]]
meta.page_reel_ids = lambda *a, **k: list(REELS[0])
pub._sleep = lambda *_: None
AFTER = []
pub._after_finish = lambda job, s, token: AFTER.append(job["video_id"]) or job
SEEN = {}


def _res(**k):
    return {"ok": True, "submitted": True, "cart": True, "banner": True, "banner_code": "", "banner_message": "",
            "code": "BROWSER_POSTED", "message": "", "shots": [], **k}


def test_4_publisher_browser_caption_has_main_link_and_banner_marked():
    bp_post = bp.post_reel

    def fake(job, page, clip, cap, s, on_submit=None, main_link="", link_name="", on_banner_fail="post", **k):
        SEEN.update(cap=cap, main_link=main_link, link_name=link_name, on_fail=on_banner_fail)
        on_submit(); REELS[0] = ["r_new", "r_old"]
        return _res()
    bp.post_reel = fake
    try:
        j = _job("p1")
        pub._browser_try(j, PAGE, "clip.mp4", j["caption"], S, "tok", "v27.0", 30)
        assert AFTER == ["r_new"]
        # 16/12/2026: link chính trên caption = link đầu Set 1 đúng như đã dán (s.shopee.vn), không đổi sang link dài
        # 16/12/2026 (lần 2): link chính trên caption = link ĐẦY ĐỦ shopee.vn/product/... của link đầu Set 1
        assert SEEN["main_link"] == MAIN and SEEN["cap"].split("\n")[1] == "Link mua giảm 20%: " + MAIN
        assert "s.shopee.vn" not in SEEN["cap"]
        assert SEEN["link_name"] == "Link giảm 20%" and SEEN["on_fail"] == "post"      # mặc định vẫn đăng
        j = db.get_job("p1")
        info = pub.cart_info(j)
        assert j["cart_status"] == pub.CART_BROWSER and info["state"] == "browser" and "\"Link giảm 20%\"" in info["text"]
    finally:
        bp.post_reel = bp_post


def test_5_posted_without_banner_reports_not_attached():
    bp_post = bp.post_reel
    REELS[0] = ["r_old"]

    def fake(job, page, clip, cap, s, on_submit=None, **k):
        on_submit(); REELS[0] = ["r_new2", "r_old"]
        return _res(banner=False, cart=False, banner_code=bp.NO_AFFIL, banner_message=bp.REASON[bp.NO_AFFIL])
    bp.post_reel = fake
    try:
        j = _job("p5")
        pub._browser_try(j, PAGE, "clip.mp4", j["caption"], S, "tok", "v27.0", 30)
        info = pub.cart_info(db.get_job("p5"))
        assert info["state"] == "fallback" and "CHƯA gắn được" in info["text"] and "không hiện nút Tùy chỉnh" in info["text"]
        assert "đã gắn" not in info["text"].replace("CHƯA gắn", "")
    finally:
        bp.post_reel = bp_post


def test_5b_page_stop_holds_job_not_api():
    bp_post = bp.post_reel
    bp.post_reel = lambda *a, **k: {**_res(ok=False, submitted=False, banner=False, banner_code=bp.NO_AFFIL,
                                           banner_message=bp.REASON[bp.NO_AFFIL]), "code": bp.BANNER_STOP, "message": "x"}
    try:
        j = _job("p6")
        r = pub._browser_try(j, {**PAGE, "browser_banner_fail": "stop"}, "clip.mp4", j["caption"], S, "tok", "v27.0", 30)
        assert r is not None and r["status"] == pub.HELD and r["error_code"] == bp.BANNER_STOP
        assert "KHÔNG đăng" in r["error_message"]
    finally:
        bp.post_reel = bp_post


def test_5d_page_stop_applies_to_any_browser_failure():
    bp_post = bp.post_reel
    bp.post_reel = lambda *a, **k: {**_res(ok=False, submitted=False, banner=False), "code": bp.CHECKPOINT,
                                    "message": bp.REASON[bp.CHECKPOINT]}
    try:
        j = _job("p7")
        r = pub._browser_try(j, {**PAGE, "browser_banner_fail": "stop"}, "clip.mp4", j["caption"], S, "tok", "v27.0", 30)
        assert r is not None and r["status"] == pub.HELD and r["error_code"] == bp.CHECKPOINT   # không đăng qua API
        assert "dừng hẳn" in r["error_message"] and "kiểm tra tài khoản" in r["error_message"]
    finally:
        bp.post_reel = bp_post


def test_5c_not_logged_in_falls_back_to_api_with_reason():
    bp_post = bp.post_reel
    bp.post_reel = lambda *a, **k: {**_res(ok=False, submitted=False, banner=False), "code": bp.NOT_LOGGED_IN,
                                    "message": bp.REASON[bp.NOT_LOGGED_IN]}
    try:
        j = _job("p2")
        assert pub._browser_try(j, PAGE, "clip.mp4", j["caption"], S, "tok", "v27.0", 30) is None   # -> đăng qua API
        info = pub.cart_info(db.get_job("p2"))
        assert info["state"] == "fallback" and "CHƯA gắn" in info["text"] and "chưa đăng nhập" in info["text"]
        ev = [e["message"] for e in db.get_job_events("p2")] if hasattr(db, "get_job_events") else []
        assert not ev or any("đăng qua API thay thế" in m for m in ev)
    finally:
        bp.post_reel = bp_post


def test_6_submitted_unconfirmed_never_reposts():
    bp_post = bp.post_reel
    bp.post_reel = lambda job, page, clip, cap, s, on_submit=None, **k: (on_submit(), _res(
        ok=False, code=bp.UNCONFIRMED, message="x"))[1]
    REELS[0] = ["r_old"]
    try:
        j = _job("p3")
        r = pub._browser_try(j, PAGE, "clip.mp4", j["caption"], S, "tok", "v27.0", 30)
        assert r["status"] == pub.NEEDS_CHECK and "không tự đăng lại" in r["error_message"]
        db.update_job("p3", status=pub.RETRY_WAIT, step="BROWSER_SUBMITTED")       # giả lập tắt app giữa chừng
        r2 = pub.publish(db.get_job("p3"))
        assert r2["status"] == pub.NEEDS_CHECK and r2["error_code"] == bp.UNCONFIRMED
    finally:
        bp.post_reel = bp_post


def test_7_ui_switch_fail_choice_and_no_password():
    h = Path("app/static/index.html").read_text(encoding="utf-8")
    assert 'id="pmBr"' in h and "dễ bị Facebook kiểm tra tài khoản" in h.replace("Dễ", "dễ")
    assert 'id="pmBrFail"' in h and "browser_banner_fail: $('#pmBrFail').value" in h and "Tùy chỉnh" in h
    assert not bp.enabled({"page_id": "1"})                                          # mặc định tắt
    src = Path("app/browser_post.py").read_text(encoding="utf-8")
    assert "password" not in src.lower().replace("mật khẩu", "")                   # không gõ / lưu mật khẩu


def _launched():
    return [x for x in LOG if x[0] == "launch"]


def test_8_logged_out_via_never_opens_browser():
    """Đã đăng xuất / chưa đăng nhập: không mở trình duyệt để đăng, lý do rõ."""
    FB.clear(); FB.update(logged_in=True, affil=True); LOG.clear()
    bp.mark_logged_out("v1", bp.R_USER)
    r = bp.post_reel(JOB, PAGE, "clip.mp4", CAP, S, main_link=MAIN)
    assert r["code"] == bp.NOT_LOGGED_IN and not r["submitted"] and not _launched()
    assert "đã đăng xuất Facebook" in r["message"] and bp.R_USER in r["message"]
    db.set_state("browser_login:v1", "")
    db.set_state("browser_logout_reason:v1", "")
    r = bp.post_reel(JOB, PAGE, "clip.mp4", CAP, S, main_link=MAIN)
    assert r["code"] == bp.NOT_LOGGED_IN and "chưa đăng nhập Facebook" in r["message"] and not _launched()


def test_8b_session_lost_while_posting_marks_logged_out():
    """Cookie hết hạn / Facebook bắt đăng nhập lại / bắt xác minh: dừng, không bấm Đăng, trạng thái -> Đã đăng xuất."""
    for flags, code, why in (({"expired": True}, bp.NOT_LOGGED_IN, bp.R_EXPIRED),
                             ({"relogin": True}, bp.NOT_LOGGED_IN, bp.R_RELOGIN),
                             ({"checkpoint": True}, bp.CHECKPOINT, bp.R_VERIFY)):
        FB.clear(); _logged(); FB.update(logged_in=True, affil=True, **flags); LOG.clear()
        r = bp.post_reel(JOB, PAGE, "clip.mp4", CAP, S, main_link=MAIN)
        assert r["code"] == code and not r["submitted"] and ("click", "post") not in LOG, (flags, r)
        st = bp.login_status("v1")
        assert not st["logged_in_at"] and st["logout_reason"] == why and st["logged_out_at"] and why in r["message"]
        LOG.clear()
        assert bp.post_reel(JOB, PAGE, "clip.mp4", CAP, S, main_link=MAIN)["code"] == bp.NOT_LOGGED_IN and not _launched()


def test_8c_history_says_why_not_posted_by_browser():
    FB.clear(); FB.update(logged_in=True); LOG.clear()
    bp.mark_logged_out("v1", bp.R_RELOGIN)
    j = _job("p8")
    assert pub._browser_try(j, PAGE, "clip.mp4", j["caption"], S, "tok", "v27.0", 30) is None   # API thay thế (mặc định)
    ev = " | ".join(e["message"] for e in db.job_events("p8"))
    assert "Không đăng qua trình duyệt vì via chưa đăng nhập / đã đăng xuất Facebook" in ev and bp.R_RELOGIN in ev, ev
    j = _job("p8s")
    r = pub._browser_try(j, {**PAGE, "browser_banner_fail": "stop"}, "clip.mp4", j["caption"], S, "tok", "v27.0", 30)
    assert r["status"] == pub.HELD and bp.R_RELOGIN in r["error_message"] and not _launched()


def test_9_check_session_offline_and_online():
    FB.clear(); _logged(); FB.update(logged_in=True); LOG.clear()
    at = bp.login_status("v1")["logged_in_at"]
    r = bp.check_session("v1")                                   # mở Cài đặt Page: chỉ đọc cookie, không vào Facebook
    assert r["ok"] and r["logged_in_at"] == at and not [x for x in LOG if x[0] == "goto"] and r["checked_at"]
    r = bp.check_session("v1", online=True)                      # Kiểm tra lại: mở facebook.com, chỉ đọc
    assert r["ok"] and r["logged_in_at"] == at and r["message"] == "Via đã đăng nhập Facebook."
    assert not [x for x in LOG if x[0] in ("click", "fill", "text")]
    FB["relogin"] = True
    r = bp.check_session("v1", online=True)
    assert not r["logged_in_at"] and r["logout_reason"] == bp.R_RELOGIN and "đã đăng xuất" in r["message"]
    FB.clear(); _logged(); FB.update(logged_in=True, expired=True)
    r = bp.check_session("v1")
    assert not r["logged_in_at"] and r["logout_reason"] == bp.R_EXPIRED
    LOG.clear()
    assert bp.check_session("v1")["logout_reason"] == bp.R_EXPIRED and not _launched()   # đã đăng xuất: không mở hồ sơ


def test_9b_logout_clears_profile_and_persists():
    FB.clear(); _logged(); FB.update(logged_in=True); LOG.clear()
    r = bp.logout("v1")
    assert r["ok"] and ("clear_cookies",) in LOG and not r["logged_in_at"] and r["logout_reason"] == bp.R_USER
    st = bp.login_status("v1")                                   # mở lại Cài đặt: vẫn Đã đăng xuất (lưu trong DB)
    assert not st["logged_in_at"] and st["logged_out_at"] and st["logout_reason"] == bp.R_USER
    bp._login["v1"] = {"open": True}
    try:
        assert not bp.logout("v1")["ok"]                         # cửa sổ đăng nhập đang mở: không đăng xuất
    finally:
        bp._login.pop("v1", None)
    bp._mark_login("v1", "window")                               # đăng nhập lại: xóa lý do đăng xuất
    st = bp.login_status("v1")
    assert st["logged_in_at"] and not st["logout_reason"] and not st["logged_out_at"]


def test_10_ui_status_line_buttons_and_endpoints():
    html = Path("app/static/index.html").read_text(encoding="utf-8")
    for x in ('id="pmBrState"', 'id="pmBrRecheck"', 'id="pmBrLogout"', 'id="pmBrLoginBox"', "Đã đăng nhập Facebook",
              "Chưa đăng nhập Facebook", "Đã đăng xuất", "/api/browser/check", "/api/browser/logout"):
        assert x in html, x
    i_state, i_login = html.index('id="pmBrState"'), html.index('id="pmBrLoginBox"')
    assert html.index("Đăng nhập Facebook cho via") < i_state < i_login        # ngay dưới tiêu đề, trên các cách đăng nhập
    main = Path("app/main.py").read_text(encoding="utf-8")
    assert '"/api/browser/check"' in main and '"/api/browser/logout"' in main


def test_11_new_composer_found_by_visible_text():
    """Khung đăng Reel 12/2026 (ảnh lỗi thật): không có ô chọn file sẵn, chỉ có nút "Thêm video"; Tùy chỉnh / ô URL /
    ô Tên liên kết / Lưu không có vai trò - tool vẫn tìm theo chữ hiển thị, gắn "Link giảm 20%", Lưu rồi mới Đăng."""
    FB.clear(); _logged(); FB.update(logged_in=True, affil=True, new_ui=True); LOG.clear()
    r = bp.post_reel(JOB, PAGE, "clip.mp4", CAP, S, on_submit=lambda: LOG.append(("submit-mark",)), main_link=MAIN)
    assert r["ok"] and r["submitted"] and r["banner"], r
    a = acts()
    want = [("click", "add_video"), ("file", "clip.mp4"), ("click", "caption"), ("text", CAP), ("click", "custom"),
            ("fill", "url", MAIN), ("fill", "name", "Link giảm 20%"), ("click", "save"), ("submit-mark",), ("click", "post")]
    assert [x for x in LOG if x in want] == want, LOG


def test_11b_missing_element_names_step_and_keeps_screenshot():
    """Không thấy nút: dừng phần trình duyệt, KHÔNG bấm Đăng, nói rõ bước + nút không thấy, có ảnh chụp khung đăng."""
    for flags, code, step in (({"no_add_btn": True}, bp.UI_CHANGED, "bước mở khung đăng Reel"),
                              ({"no_custom": True}, bp.NO_AFFIL, "không thấy nút \"Tùy chỉnh\" ở dòng đó"),
                              ({"custom_right": True}, bp.NO_AFFIL, "không thấy nút \"Tùy chỉnh\" ở dòng đó"),
                              ({"affil": False}, bp.NO_AFFIL, "không hiện dòng \"Bạn đang chia sẻ liên kết tiếp thị?")):
        FB.clear(); _logged(); FB.update({"logged_in": True, "affil": True, "new_ui": True, **flags}); LOG.clear()
        r = bp.post_reel(JOB, PAGE, "clip.mp4", CAP, S, main_link=MAIN)
        assert not r["submitted"] and not r["banner"] and r["code"] == code, (flags, r)
        assert step in r["message"] and ("click", "post") not in LOG and ("click", "custom-right") not in LOG, r["message"]
        assert r.get("shot", "").endswith("_loi.png") and Path(r["shot"]).exists()


def test_11c_history_names_step_and_screenshot_then_api():
    FB.clear(); _logged(); FB.update(logged_in=True, affil=True, new_ui=True, no_custom=True); LOG.clear()
    j = _job("p11")
    # chưa có mẫu thì lần đầu dừng ở caption; ở đây Page tắt dừng -> tool tự tìm nút (đường tự động)
    pg_ = {**PAGE, "browser_mode": "template", "browser_stop_caption": False}
    assert pub._browser_try(j, pg_, "clip.mp4", j["caption"], S, "tok", "v27.0", 30) is None   # -> API thay thế
    ev = " | ".join(e["message"] for e in db.job_events("p11"))
    assert "đã dán link" in ev and "không nhận diện" in ev and "\"Tùy chỉnh\" ở dòng đó" in ev and "_loi.png" in ev, ev
    assert "đăng qua API thay thế" in ev
    info = pub.cart_info(db.get_job("p11"))
    assert info["state"] == "fallback" and "CHƯA gắn" in info["text"]


def test_11d_no_fixed_positions():
    src = Path("app/browser_post.py").read_text(encoding="utf-8")
    assert "nth-child" not in src and "mouse.click" not in src and "bounding_box" not in src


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
