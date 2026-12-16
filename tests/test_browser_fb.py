"""Đăng Reel qua facebook.com theo ảnh mẫu của chủ shop (16/12/2026). Trình duyệt giả - không mở Facebook thật.
- Via ở tư cách Page (trang chủ "<Page> ơi, bạn đang nghĩ gì thế?"); chưa thì vào Page bấm "Chuyển ngay".
- Mở "Tạo thước phim", tải clip, CHỜ hết "Đang tải lên NN%" mới dán caption / bấm Tiếp.
- Caption: caption chính, "Link mua giảm 20%: <link chính>", đủ Set 1/2/3 dạng "👉 tên: link", rồi hashtag.
- Dòng "Bạn đang chia sẻ liên kết tiếp thị? ... Tùy chỉnh" -> Tùy chỉnh -> URL đúng link chính (Facebook tự điền thì
  giữ) -> dấu tích xanh -> Tên liên kết "Link giảm 20%" -> Lưu -> Tiếp -> Đăng.
Chạy: .venv\\Scripts\\python.exe -m tests.test_browser_fb"""
import json

import tests.test_browser_post as T          # DB tạm + trình duyệt / Meta giả
from app import browser_post as bp
from app import caption as cap_mod
from app import db
from app import publisher as pub

FB, LOG, PAGE, JOB, CAP, MAIN = T.FB, T.LOG, T.PAGE, T.JOB, T.CAP, T.MAIN
S = {**T.S, "browser_entry": "facebook"}


def _loop(fn, seconds, step=1.0):          # chờ "thật" nhưng không ngủ: thử lại tối đa 40 lần
    for _ in range(40):
        got = fn()
        if got:
            return got
    return None


bp._wait_for = _loop

# ---- mở rộng trình duyệt giả cho facebook.com ----
_txt, _role, _goto, _dl, _lloc = T.Page.get_by_text, T.Page.get_by_role, T.Page.goto, T.Dialog.get_by_label, T.Loc.locator


def _progress():
    n = FB.get("progress", 0)
    if n and FB.get("uploaded", True):
        if not FB.get("stuck"):
            FB["progress"] = n - 1
        LOG.append(("progress", n))
        return 1
    return 0


def get_by_text(self, pat):
    p = T._pat(pat)
    if "bạn đang nghĩ gì" in p:
        return T.Loc("acting", 1 if FB.get("acting") and "facebook.com/" in self.url and "reels" not in self.url else 0)
    if "đang tải lên" in p and "\\d" in p:
        return T.Loc("progress", _progress)
    if "Tạo thước phim" in p:
        return T.Loc("composer", 1 if "reels/create" in self.url or "business" in self.url else 0)
    return _txt(self, pat)


def get_by_role(self, role, name=None):
    if role in ("navigation", "main"):
        return T.Loc(role, 1)
    if name is not None and "Chuyển ngay" in T._pat(name):
        return T.Loc("switch", 1 if FB.get("can_switch") and self.url.endswith("/111") else 0,
                     on_click=lambda: FB.__setitem__("acting", True))
    return _role(self, role, name)


def goto(self, url, **k):
    _goto(self, url, **k)


def dlg_label(self, pat):
    loc = _dl(self, pat)
    if loc.key == "url" and FB.get("prefill"):
        loc.val = FB["prefill"]; FB["url"] = FB["prefill"]   # Facebook tự điền URL từ caption
    if loc.key == "url":
        FB["url_loc"] = loc
    return loc


def loc_locator(self, sel):
    if self.key == "url" and (sel.startswith("xpath=ancestor::label") or sel.startswith("xpath=ancestor::div[.//input]")):
        box = T.Loc("url-field", 1)
        box.locator = lambda s2: T.Loc("tick-icon", 1 if FB.get("tick_icon") and FB.get("url") else 0)
        return box
    return _lloc(self, sel)


T.Page.get_by_text, T.Page.get_by_role, T.Page.goto = get_by_text, get_by_role, goto
T.Dialog.get_by_label, T.Loc.locator = dlg_label, loc_locator


def _run(**flags):
    FB.clear(); T._logged(); FB.update({"logged_in": True, "affil": True, "acting": True, **flags}); LOG.clear()
    return bp.post_reel(JOB, PAGE, "clip.mp4", CAP, S, on_submit=lambda: LOG.append(("submit-mark",)), main_link=MAIN)


def test_1_facebook_com_page_reel_composer_full_flow():
    r = _run(progress=3)
    assert r["ok"] and r["submitted"] and r["banner"], r
    gotos = [x[1] for x in LOG if x[0] == "goto"]
    assert gotos == [bp.FB_HOME, bp.FB_REEL_CREATE], gotos                # đã ở tư cách Page: không bấm Chuyển
    i_up = LOG.index(("file", "clip.mp4"))
    i_last_prog = max(i for i, x in enumerate(LOG) if x[0] == "progress")
    i_cap = LOG.index(("text", CAP))
    assert i_up < i_last_prog < i_cap, LOG                                # chờ tải xong 100% mới dán caption
    want = [("click", "custom"), ("fill", "url", MAIN), ("fill", "name", "Link giảm 20%"), ("click", "save"),
            ("submit-mark",), ("click", "post")]
    assert [x for x in LOG if x in want] == want


def test_2_not_acting_as_page_switches_then_posts():
    r = _run(acting=False, can_switch=True)
    assert r["ok"] and r["submitted"], r
    assert ("goto", "https://www.facebook.com/111") in LOG and ("click", "switch") in LOG
    assert LOG.index(("click", "switch")) < LOG.index(("goto", bp.FB_REEL_CREATE))


def test_3_cannot_switch_stops_before_upload_names_step():
    r = _run(acting=False, can_switch=False)
    assert not r["ok"] and not r["submitted"] and r["code"] == bp.UI_CHANGED
    assert "bước chuyển sang Page" in r["message"] and "Chuyển ngay" in r["message"]
    assert ("file", "clip.mp4") not in LOG and r["shot"].endswith("_loi.png")


def test_4_upload_never_finishes_never_types_or_clicks_next():
    r = _run(progress=5, stuck=True)
    assert not r["ok"] and not r["submitted"] and r["code"] == bp.UI_CHANGED, r
    assert "chưa tải lên xong" in r["message"] and "bước tải clip" in r["message"]
    assert not any(x[0] == "text" for x in LOG) and ("click", "next") not in LOG and ("click", "post") not in LOG


def test_5_url_prefilled_by_facebook_kept_wrong_one_replaced():
    r = _run(prefill=MAIN)
    assert r["ok"] and r["banner"] and ("fill", "url", MAIN) not in LOG       # đúng link chính: giữ nguyên
    r = _run(prefill="https://s.shopee.vn/KHAC")
    assert r["ok"] and r["banner"] and ("fill", "url", MAIN) in LOG           # link khác: nhập lại link chính


def test_6_green_tick_icon_in_url_field_without_label():
    r = _run(link_ok=False, tick_icon=True)                                     # tích xanh chỉ là biểu tượng
    assert r["ok"] and r["banner"], r
    r = _run(link_ok=False, tick_icon=False)                                    # không có tích xanh: dừng
    assert not r["submitted"] and r["code"] == bp.LINK_NOT_OK and "dấu tích xanh" in r["message"]
    assert ("click", "save") not in LOG and ("click", "post") not in LOG


def test_7_link_name_percent_never_read_as_upload_progress():
    assert not bp.PROGRESS_RE.search("Link mua giảm 20%: https://shopee.vn/x")
    assert not bp.PROGRESS_RE.search("Link giảm 20%")
    assert bp.PROGRESS_RE.search("Đang tải lên 95%") and bp.PROGRESS_RE.search("Uploading 7 %")


def test_8_caption_only_one_main_link_sets_stay_in_comment():
    """Caption chỉ 1 link Shopee (link chính) ngay sau caption chính; đủ Set link chỉ ở comment đầu tiên."""
    sets = [{"set_no": 1, "links": [{"name": "len xanh tiffany", "url": "https://s.shopee.vn/AAA"}]},
            {"set_no": 2, "links": [{"name": "áo len đỏ", "url": "https://s.shopee.vn/BBB"},
                                    {"name": "chân váy kẻ", "url": "https://s.shopee.vn/CCC"}]},
            {"set_no": 3, "links": [{"name": "quần trắng", "url": "https://s.shopee.vn/DDD"}]}]
    db.set_link(PAGE["drive_folder"], "16.12.1", "https://s.shopee.vn/AAA", "len xanh tiffany", "len xanh tiffany", "",
                json.dumps(sets, ensure_ascii=False))
    seen = {}
    old = bp.post_reel

    def fake(job, page, clip, cap, s, on_submit=None, main_link="", **k):
        seen.update(cap=cap, main=main_link)
        return {"ok": False, "submitted": False, "code": bp.NOT_LOGGED_IN, "message": "x", "shots": []}
    bp.post_reel = fake
    try:
        j = {**T._job("fb8"), "code": "16.12.1"}
        pub._browser_try(j, PAGE, "clip.mp4", "Áo len xinh đi chơi\n💬 Nhắn tin Page để nhận đủ link\n#ShopeeVN #a",
                         S, "tok", "v27.0", 30)
    finally:
        bp.post_reel = old
    lines = seen["cap"].split("\n")
    assert lines[0] == "Áo len xinh đi chơi"
    assert lines[1] == "Link mua giảm 20%: https://s.shopee.vn/AAA" == "Link mua giảm 20%: " + seen["main"]
    assert seen["cap"].count("shopee.vn") == 1, seen["cap"]                   # đúng 1 link Shopee
    for other in ("BBB", "CCC", "DDD", "Set 1", "Set 2", "👉"):
        assert other not in seen["cap"], other
    assert lines[-1].startswith("#")
    from app import linkdoc
    com = cap_mod.build_comment(linkdoc.from_stored(db.get_link(PAGE["drive_folder"], "16.12.1"), code="16.12.1"))
    assert all(x in com for x in ("AAA", "BBB", "CCC", "DDD", "Set 1", "Set 2", "Set 3"))   # đủ Set ở comment


def test_9_api_caption_link_line_2_once_and_comment_unchanged():
    c = cap_mod.post_caption("Áo xinh\n💬 Nhắn tin Page để nhận đủ link\n#a #b", "https://shopee.vn/x")
    assert c.split("\n") == ["Áo xinh", "Link mua giảm 20%: https://shopee.vn/x", cap_mod.POINTER, "#a #b"]
    again = cap_mod.post_caption(c, "https://shopee.vn/x")                     # đăng lại: không nhân đôi dòng link
    assert again == c
    src = open("app/publisher.py", encoding="utf-8").read()
    assert "cap = caption_mod.api_caption(job[\"caption\"])" in src                 # chế độ 1 - API: không có link
    a = cap_mod.api_caption(c)
    assert "shopee" not in a and a.split("\n") == ["Áo xinh", cap_mod.POINTER, "#a #b"]
    assert cap_mod.api_caption("Áo xinh\n#a") == "Áo xinh\n#a"                       # caption sửa tay: giữ đúng chữ
    assert "cart_comment" in src and "botcake_push" in src                       # comment Set + Botcake giữ nguyên


if __name__ == "__main__":
    n = 0
    for k, fn in list(globals().items()):
        if k.startswith("test_") and callable(fn):
            fn(); n += 1; print("PASS", k)
    print(f"OK {n}/{n}")
