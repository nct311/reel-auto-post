import json
"""Lần chạy đầu tiên làm mẫu + mẫu chung cho mọi Page (prompt gộp 16/12/2026). Trình duyệt + Meta giả.
- Chưa có mẫu: lần chạy đầu tiên dừng ở bước caption (tool tải clip + caption 1 link chính, đưa cửa sổ ra trước),
  chủ shop tự Tùy chỉnh / đổi tên / Lưu, bấm Tiếp trong tool -> tool Đăng. Thành công -> tool tự lưu làm mẫu chung
  (ghi các bước chủ shop vừa làm; chỉ chữ / nhãn, caption / link là chỗ trống).
- Từ lần thứ 2 (mọi Page): tool tự làm hết theo mẫu, KHÔNG dừng (trừ khi Page bật "luôn dừng").
- Mỗi Page dùng clip / caption / link / via của chính Page đó.
- Mẫu hỏng ở 1 bước: chỉ bài đó dừng, Lịch sử ghi bước; lần chạy tiếp theo lại là "lần đầu" -> thành công thì thay mẫu.
Chạy: .venv\\Scripts\\python.exe -m tests.test_browser_shared"""
import threading

import tests.test_browser_post as T          # DB tạm + trình duyệt / Meta giả
from app import browser_post as bp
from app import browser_tpl as bt
from app import db
from app import publisher as pub

FB, LOG, PAGE, S = T.FB, T.LOG, T.PAGE, T.S
MAIN = "https://s.shopee.vn/X1"            # chế độ 2: link rút gọn s.shopee.vn = link đầu Set 1 (đúng như đã dán)
PAGE2 = {"drive_folder": "17. Nang Tho", "page_name": "NANG THO", "page_id": "222", "enabled": True, "browser_cart": True}
MAIN2 = "https://s.shopee.vn/Y2"
db.set_link(PAGE2["drive_folder"], "12.12.2", "https://s.shopee.vn/Y2", "Váy", "Váy", "", "[]")
db._q("UPDATE post_links SET caption_url=? WHERE page_folder=? AND code=?", ("https://shopee.vn/product/9/9?utm_source=x",
                                                                         PAGE2["drive_folder"], "12.12.2"))
VIAS = {"111": {"id": "v1", "name": "Via 1"}, "222": {"id": "v2", "name": "Via 2"}}
bp.via_for_page = lambda page: VIAS[str(page.get("page_id"))]
CALLS = []
_orig_post = bp.post_reel
# Meta giả: Reel mới xuất hiện sau khi trình duyệt bấm Đăng
T.meta.page_reel_ids = lambda *a, **k: (["r_new"] if ("click", "post") in LOG else []) + ["r_old"]

# ---- trình duyệt giả: ghi sự kiện (expose_binding) + chữ "Link giảm 20%" hiện trên khung đăng ----
T.Ctx.expose_binding = lambda self, name, cb: FB.__setitem__("rec_cb", cb)
T.Ctx.add_init_script = lambda self, js: LOG.append(("init_script",))
_txt = T.Page.get_by_text


def _get_by_text(self, pat):
    if "Link giảm 20%" in T._pat(pat):
        return T.Loc("named", 1 if FB.get("named") else 0)
    return _txt(self, pat)


T.Page.get_by_text = _get_by_text
_dph = T.Dialog.get_by_placeholder


def _dlg_placeholder(self, pat):
    if "Tên liên kết" in T._pat(pat) and not FB.get("new_ui"):
        return T.Loc("name", 1)
    return _dph(self, pat)


T.Dialog.get_by_placeholder = _dlg_placeholder
_role = T.Page.get_by_role


def _get_by_role(self, role, name=None):
    if FB.get("gone") and name is not None and any(w in T._pat(name) for w in ("Đăng", "Tiếp")):
        return T.Loc("gone", 0)          # cửa sổ đã về trang chủ: không còn nút Tiếp / Đăng
    return _role(self, role, name)


T.Page.get_by_role = _get_by_role
DLG = "Thêm liên kết sản phẩm"
USER = [   # chủ shop tự làm trên cửa sổ lúc dừng ở caption
    {"kind": "click", "role": "link", "text": "Tùy chỉnh", "tag": "span"},
    {"kind": "fill", "role": "textbox", "label": "URL", "tag": "input", "dialog": DLG, "value": MAIN},
    {"kind": "fill", "role": "textbox", "placeholder": "Tên liên kết (không bắt buộc)", "tag": "input", "dialog": DLG,
     "value": "Link giảm 20%"},
    {"kind": "click", "role": "button", "text": "Lưu", "tag": "div", "dialog": DLG},
]


def spy(job, page, clip, cap, s, **k):
    CALLS.append({"page": page["page_name"], "clip": clip, "cap": cap, "main": k.get("main_link"), "tpl": bool(k.get("tpl")),
                  "stop": k.get("stop_caption"), "first": k.get("record_first"), "via": bp.via_for_page(page)["id"]})
    return _orig_post(job, page, clip, cap, s, **k)


def _job(jid, page):
    j = T._job(jid)
    db._q("UPDATE post_jobs SET page_folder=?, page_name=?, page_id=? WHERE id=?",
          (page["drive_folder"], page["page_name"], page["page_id"], jid))
    return {**j, "page_folder": page["drive_folder"], "page_name": page["page_name"], "page_id": page["page_id"]}


def _start(**flags):
    FB.clear(); FB.update({"logged_in": True, "affil": True, **flags}); LOG.clear(); CALLS.clear()
    db.set_state("browser_login:v1", db.now_iso()); db.set_state("browser_login:v2", db.now_iso())
    T.REELS[0] = ["r_old"]
    pub._after_finish = _after


def _after(job, s, token):
    """Meta giả: có post_id (bài đăng thành công) trừ khi FB["no_post_id"]."""
    if not FB.get("no_post_id"):
        db.update_job(job["id"], post_id="111_" + job["id"])
        job = {**job, "post_id": "111_" + job["id"]}
    return job


def _call(jid, page):
    j = _job(jid, page)
    bp.post_reel = spy
    try:
        return pub._browser_try(j, page, f"clip_{page['page_id']}.mp4", j["caption"], S, "tok", "v27.0", 30)
    finally:
        bp.post_reel = _orig_post


def _go(jid, page, **flags):
    _start(**flags)
    return _call(jid, page)


def _first(jid, page, user=USER, named=True, answer="next", gone=False, **flags):
    """Lần chạy đầu: chạy nền, chờ tool dừng ở caption, giả lập chủ shop thao tác, rồi bấm Tiếp / Hủy trong tool."""
    _start(**flags)
    th = threading.Thread(target=lambda: _call(jid, page), daemon=True)
    th.start()
    for _ in range(500):
        if bp.waiting_list():
            break
        threading.Event().wait(0.02)
    assert bp.waiting_list(), "lần chạy đầu phải dừng ở bước caption"
    assert not [x for x in LOG if x[0] in ("click", "fill") and x[1] in ("custom", "url", "name", "save", "post")]
    for ev in user:
        FB["rec_cb"](None, dict(ev))
    FB["named"] = named
    FB["gone"] = gone
    bp.answer_wait(jid, answer)
    th.join(15)


def _events(jid):
    return " | ".join(e["message"] for e in db.job_events(jid))


def test_1_first_run_stops_at_caption_user_banner_then_saved_as_template():
    bt.delete(bt.SHARED)
    _first("s1", PAGE)
    c = CALLS[0]
    assert c["stop"] and c["first"] and not c["tpl"]
    assert ("click", "post") in LOG and ("init_script",) in LOG
    t = bt.shared()
    assert t and t["page"] == "Her Daily look" and bt.learned_ok(t["steps"]), t
    kinds = [x["kind"] for x in t["steps"]]
    assert kinds[:2] == ["upload", "caption"] and t["steps"][-1].get("submit"), t["steps"]
    assert [x.get("value") for x in t["steps"] if x["kind"] == "fill"] == ["{main_link}", "{link_name}"]
    i_c = next(i for i, x in enumerate(t["steps"]) if bt._name(x) == "Tùy chỉnh")
    i_s = next(i for i, x in enumerate(t["steps"]) if bt._name(x) == "Lưu")
    assert 1 < i_c < i_s < len(t["steps"]) - 1
    raw = db.get_state("browser_tpl:_shared")
    assert "shopee" not in raw and MAIN not in raw                      # không lưu link affiliate trong mẫu
    ev = _events("s1")
    assert "lần chạy đầu tiên" in ev and "làm mẫu chung" in ev, ev


def test_2_second_run_same_page_follows_template_no_stop():
    _go("s2", PAGE)
    c = CALLS[0]
    assert c["tpl"] and not c["stop"] and not c["first"] and not bp.waiting_list()
    want = [("click", "custom"), ("fill", "url", MAIN), ("fill", "name", "Link giảm 20%"), ("click", "save"), ("click", "ai"),
            ("click", "post")]
    assert [x for x in LOG if x in want] == want, LOG                   # tool tự Tùy chỉnh + đổi tên theo mẫu
    assert db.get_job("s2")["cart_status"] == pub.CART_TPL


def test_3_other_page_uses_her_daily_look_template_with_own_data():
    before = db.get_state("browser_tpl:_shared")
    _go("s3", PAGE2)
    c = CALLS[0]
    assert c["tpl"] and not c["stop"] and c["page"] == "NANG THO" and c["via"] == "v2" and c["clip"] == "clip_222.mp4"
    assert c["main"] == MAIN2 and MAIN2 in c["cap"] and MAIN not in c["cap"] and c["cap"].count("shopee.vn") == 1
    assert "shopee.vn/product" not in c["cap"] and "utm_" not in c["cap"]          # không dùng link dài
    assert ("fill", "url", MAIN2) in LOG and ("click", "post") in LOG
    assert "theo mẫu chung" in _events("s3") and "Her Daily look" in _events("s3")
    assert db.get_state("browser_tpl:_shared") == before


def test_4_page_always_stop_setting_still_stops():
    _start()
    th = threading.Thread(target=lambda: _call("s4", {**PAGE2, "browser_stop_caption": True}), daemon=True)
    th.start()
    for _ in range(500):
        if bp.waiting_list():
            break
        threading.Event().wait(0.02)
    assert bp.waiting_list() and CALLS[0]["tpl"] and not CALLS[0]["first"]
    bp.answer_wait("s4", "next"); th.join(15)


def test_5_broken_template_stops_only_that_post_next_run_is_first_again_and_replaces():
    old = bt.shared()
    _go("s5", PAGE2, new_ui=True, no_custom=True)          # Facebook đổi giao diện: bước Tùy chỉnh không chạy
    ev = _events("s5")
    assert "Mẫu chung (từ Page Her Daily look) hỏng" in ev and "mẫu bước" in ev, ev
    assert ("click", "post") not in LOG
    assert bt.shared()["broken"]["page"] == "NANG THO" and bt.shared_usable() is None
    _first("s6", PAGE)                                     # lần chạy tiếp theo là "lần đầu" mới -> mẫu mới
    assert CALLS[0]["first"] and CALLS[0]["stop"]
    t = bt.shared()
    assert not t.get("broken") and t["saved_at"] >= old["saved_at"] and "mẫu chung cũ hỏng" in _events("s6")


def test_6_affiliate_not_recognized_is_not_template_breakage():
    _go("s7", PAGE2, affil=False)
    assert bt.shared_usable() is not None and "hỏng" not in _events("s7") and ("click", "post") not in LOG


def test_7_first_run_not_saved_without_success_or_post_id():
    bt.delete(bt.SHARED)
    _first("s8", PAGE, answer="cancel")
    assert bt.shared() is None and db.get_job("s8")["status"] == pub.HELD
    assert "Chưa lưu mẫu chung: bài chưa đăng thành công" in _events("s8")
    _first("s9", PAGE, no_post_id=True)                    # đăng xong nhưng không nhận được post_id
    assert bt.shared() is None and "Chưa lưu mẫu chung" in _events("s9") and "post_id" in _events("s9")
    assert "Đã lưu" not in _events("s9")
    _first("s9b", PAGE, named=False)                       # không thấy đúng chữ tên liên kết: vẫn lưu khi có post_id
    assert bt.shared() is not None
    bt.delete(bt.SHARED)
    _first("s10", PAGE, user=[x for x in USER if x.get("label") != "URL"])    # Facebook tự điền URL: chủ shop không gõ
    t = bt.shared()
    assert t and [x.get("value") for x in t["steps"] if x["kind"] == "fill"] == ["{main_link}", "{link_name}"]


def test_7b_user_posted_on_facebook_never_posts_again_via_api():
    bt.delete(bt.SHARED)
    api = []
    old = pub.meta.reels_start
    pub.meta.reels_start = lambda *a, **k: api.append(1) or {"video_id": "x"}
    try:
        FB_new = {"gone": True}
        _start()
        LOG.append(("click", "post"))                    # Reel bạn tự đăng đã xuất hiện trên Page
        th = threading.Thread(target=lambda: _call("s12", PAGE), daemon=True)
        th.start()
        for _ in range(500):
            if bp.waiting_list():
                break
            threading.Event().wait(0.02)
        FB.update(FB_new)
        bp.answer_wait("s12", "next"); th.join(15)
    finally:
        pub.meta.reels_start = old
    acted = [x for x in LOG if x[0] == "click" and x[1] in ("post", "next", "ai")]
    assert acted == [("click", "post")], acted                      # tool không bấm gì thêm
    assert not api                                                   # KHÔNG đăng lại qua API
    ev = _events("s12")
    assert "có thể bạn đã tự bấm Đăng trên Facebook" in ev and "không đăng lại qua API" in ev, ev


def test_7c_ai_label_turned_on_before_post_missing_switch_blocks_post():
    bt.delete(bt.SHARED)
    _first("s14", PAGE)                                              # lần đầu -> có mẫu
    assert bt.shared_usable() is not None
    _go("s15", PAGE)
    acts = [x for x in LOG if x[0] == "click"]
    assert ("click", "ai") in acts and acts.index(("click", "ai")) < acts.index(("click", "post"))
    t = bt.shared()
    i_ai = next(i for i, x in enumerate(t["steps"]) if x["kind"] == "ai_label")
    i_save = max(i for i, x in enumerate(t["steps"]) if bp.SAVE_RE.search(bt._name(x) or ""))
    # Lưu -> (Tiếp, khung giả này không có nút Tiếp - Chrome thật kiểm riêng) -> nhãn AI -> Đăng
    assert i_save < i_ai == len(t["steps"]) - 2 and t["steps"][-1].get("submit")
    api = []
    old = pub.meta.reels_start
    pub.meta.reels_start = lambda *a, **k: api.append(1) or {"video_id": "x"}
    try:
        _go("s16", PAGE, no_ai_switch=True)
    finally:
        pub.meta.reels_start = old
    j = db.get_job("s16")
    assert ("click", "post") not in LOG and not api and j["status"] == pub.HELD and j["error_code"] == bp.AI_MISSING
    assert "Không thấy công tắc nhãn AI" in (j["error_message"] or "") and "KHÔNG đăng" in j["error_message"]
    assert "đã bật nhãn AI" not in _events("s16")
    assert bt.shared_usable() is not None                                # không phải mẫu hỏng


def test_7d_old_shared_template_without_ai_step_is_upgraded():
    from app import browser_post as bpm
    t = bt.shared()
    old = [x for x in t["steps"] if x["kind"] != "ai_label" and not bpm.NEXT_RE.search(bt._name(x) or "")]
    bt.save_shared(old, "Her Daily look")                                # mẫu cũ: Lưu -> Đăng (thiếu Tiếp + nhãn AI)
    raw_before = json.loads(db.get_state("browser_tpl:_shared"))
    assert not any(x["kind"] == "ai_label" for x in raw_before["steps"])
    t2 = bt.shared()
    kinds = [("ai" if x["kind"] == "ai_label" else bt._name(x)) for x in t2["steps"]][-3:]
    assert kinds[1:] == ["ai", t2["steps"][-1]["text"] or t2["steps"][-1]["label"]] and kinds[0] == "Tiếp", kinds
    assert bt.learned_ok(t2["steps"]) and t2.get("upgraded_ai")
    saved = json.loads(db.get_state("browser_tpl:_shared"))
    assert any(x["kind"] == "ai_label" for x in saved["steps"])          # đã ghi đè mẫu cũ, không giữ mẫu thiếu bước
    assert any("nhãn AI" in d for d in bt.shared_summary()["steps"])


def test_8_page_own_recorded_template_still_wins():
    from tests.test_browser_tpl import _tpl
    bt.save(PAGE2["drive_folder"], _tpl()["steps"])
    _go("s11", {**PAGE2, "browser_mode": "template", "browser_stop_caption": False})
    assert "theo mẫu thao tác của Page" in _events("s11") and not CALLS[0]["first"]
    bt.delete(PAGE2["drive_folder"])


def test_9_ui_and_endpoint():
    h = open("app/static/index.html", encoding="utf-8").read()
    assert 'id="pmShared"' in h and 'id="pmSharedDel"' in h and "Mẫu chung hỏng" in h
    assert "lần chạy đầu tiên khi chưa có mẫu thì luôn dừng" in h
    assert "browser_tpl.delete(browser_tpl.SHARED)" in open("app/main.py", encoding="utf-8").read()
    assert bt.record_status(PAGE["drive_folder"])["shared"]["has"]


if __name__ == "__main__":
    n = 0
    for k, fn in list(globals().items()):
        if k.startswith("test_") and callable(fn):
            fn(); n += 1; print("PASS", k)
    print(f"OK {n}/{n}")
