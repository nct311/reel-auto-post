"""Mẫu thao tác theo Page + dừng ở bước caption (16/12/2026). Trình duyệt giả - không mở Facebook thật.
- Ghi thao tác mẫu: bấm Thêm video -> chọn clip, dán caption, Tùy chỉnh, URL, Tên liên kết, Lưu, Tiếp, Đăng -> các bước
  (chữ / nhãn, không tọa độ); caption / link thành chỗ trống, không lưu link affiliate.
- Đăng theo mẫu: làm đúng các bước đã ghi theo thứ tự; thiếu nút -> dừng, báo bước.
- Dừng ở bước caption: tool tải clip + dán caption rồi chờ; KHÔNG bấm Tùy chỉnh / đổi tên; Tiếp -> tool bấm Đăng;
  Hủy -> bài bị giữ, không đăng qua API.
Chạy: .venv\\Scripts\\python.exe -m tests.test_browser_tpl"""
import json
import threading
from pathlib import Path

import tests.test_browser_post as T          # DB tạm + trình duyệt / Meta giả
from app import browser_post as bp
from app import browser_tpl as bt
from app import db
from app import publisher as pub

FB, LOG, PAGE, JOB, CAP, MAIN, S = T.FB, T.LOG, T.PAGE, T.JOB, T.CAP, T.MAIN, T.S

EVENTS = [   # như chủ shop thao tác thật trên khung đăng Reel 12/2026
    {"kind": "click", "role": "button", "text": "Thêm video", "tag": "div"},
    {"kind": "upload", "role": "file", "tag": "input"},
    {"kind": "fill", "role": "file", "tag": "input", "value": "C:\\fakepath\\12.12.1.mp4"},           # Chrome: bỏ
    {"kind": "click", "role": "textbox", "editable": True, "tag": "div"},                  # đặt con trỏ: bỏ
    {"kind": "fill", "role": "textbox", "editable": True, "tag": "div", "placeholder": "Cho người xem biết thước phim có nội dung là gì",
     "value": "Áo đẹp " + MAIN + " #a"},
    {"kind": "click", "role": "span", "text": "", "tag": "span"},                         # bấm chỗ trống: bỏ
    {"kind": "click", "role": "button", "text": "Tùy chỉnh", "tag": "div"},
    {"kind": "fill", "role": "textbox", "label": "URL", "tag": "input", "dialog": "Thêm liên kết sản phẩm", "value": MAIN},
    {"kind": "fill", "role": "textbox", "label": "Tên liên kết", "tag": "input", "dialog": "Thêm liên kết sản phẩm", "value": "Link"},
    {"kind": "fill", "role": "textbox", "label": "Tên liên kết", "tag": "input", "dialog": "Thêm liên kết sản phẩm",
     "value": "Link giảm 20%"},
    {"kind": "click", "role": "button", "text": "Lưu", "tag": "div", "dialog": "Thêm liên kết sản phẩm"},
    {"kind": "click", "role": "button", "text": "Đăng", "tag": "div"},
    {"kind": "click", "role": "button", "text": "Xong", "tag": "div"},                    # sau khi đăng: không thuộc mẫu
]


def _tpl():
    return {"steps": bt.compile_steps(EVENTS, "Link giảm 20%"), "saved_at": db.now_iso()}


def _start():
    FB.clear(); T._logged(); FB.update(logged_in=True, affil=True); LOG.clear()


def test_1_compile_steps_from_sample():
    steps = bt.compile_steps(EVENTS, "Link giảm 20%")
    kinds = [(s["kind"], s.get("text") or s.get("label") or s.get("placeholder")[:10], s.get("value")) for s in steps]
    assert kinds == [("upload", "Thêm video", None), ("caption", "Cho người ", "{caption}"),
                     ("click", "Tùy chỉnh", None), ("fill", "URL", "{main_link}"),
                     ("fill", "Tên liên kết", "{link_name}"), ("click", "Lưu", None), ("click", "Đăng", None)], kinds
    assert steps[-1].get("submit") and bt.check(steps) == ["bật nhãn AI"]      # ghi tay chưa bật nhãn AI -> báo thiếu
    raw = json.dumps(steps, ensure_ascii=False)
    assert MAIN not in raw and "Áo đẹp" not in raw                     # không lưu caption / link affiliate
    d = [bt.describe(x) for x in steps]
    assert d[0] == 'Bấm "Thêm video" rồi chọn clip' and "link Shopee chính" in d[3] and d[-1].endswith("bấm Đăng")
    assert bt.check(steps[:2]) == ["bấm Tùy chỉnh", "nhập link Shopee chính vào ô URL", "bật nhãn AI", "bấm Đăng"]
    assert "password" in bt.RECORDER_JS                                   # không ghi ô mật khẩu


def test_2_save_get_summary_per_page():
    bt.save("16. Her Daily look", _tpl()["steps"], "v1")
    sm = bt.summary("16. Her Daily look")
    # mẫu cũ 7 bước chưa có nhãn AI -> tự cập nhật: thêm "Tiếp" + "Bật nhãn AI" trước Đăng
    assert sm["has"] and len(sm["steps"]) == 9 and not sm["missing"] and "nhãn AI" in sm["steps"][7] and not bt.summary("15. Khác")["has"]
    bt.delete("16. Her Daily look")
    assert not bt.summary("16. Her Daily look")["has"]


def test_3_replay_template_in_recorded_order():
    _start()
    r = bp.post_reel(JOB, PAGE, "clip.mp4", CAP, S, on_submit=lambda: LOG.append(("submit-mark",)), main_link=MAIN,
                     tpl=_tpl(), stop_caption=False)
    assert r["ok"] and r["submitted"] and r["banner"] and r["mode"] == "template", r
    want = [("click", "add_video"), ("file", "clip.mp4"), ("click", "caption"), ("text", CAP), ("click", "custom"),
            ("fill", "url", MAIN), ("fill", "name", "Link giảm 20%"), ("click", "save"), ("submit-mark",), ("click", "post")]
    assert [x for x in LOG if x in want] == want, LOG
    assert "theo mẫu thao tác" in r["message"]


def test_4_missing_step_stops_and_names_it():
    _start(); FB["affil"] = False        # Facebook không hiện Tùy chỉnh
    old = bp._wait_for
    r = bp.post_reel(JOB, PAGE, "clip.mp4", CAP, S, main_link=MAIN, tpl=_tpl(), stop_caption=False)
    # 16/12/2026: Facebook không hiện dòng tùy chỉnh = không nhận diện link (NO_AFFIL), KHÔNG phải mẫu hỏng
    assert not r["submitted"] and r["code"] == bp.NO_AFFIL and "mẫu bước 3/7" in r["message"], r
    assert "Bạn đang chia sẻ liên kết tiếp thị" in r["message"]
    assert ("click", "post") not in LOG and r.get("shot", "").endswith("_loi.png")
    assert bp._wait_for is old


def test_4b_template_never_clicks_tuy_chinh_elsewhere():
    _start(); FB.update(new_ui=True, custom_right=True)       # chỉ có nút Tùy chỉnh ở khung xem trước bên phải
    r = bp.post_reel(JOB, PAGE, "clip.mp4", CAP, S, main_link=MAIN, tpl=_tpl(), stop_caption=False)
    assert r["code"] == bp.TPL_STEP and "mẫu bước 3/7" in r["message"], r
    assert ("click", "custom-right") not in LOG and ("click", "post") not in LOG


def _run_bg(fn):
    box = {}
    th = threading.Thread(target=lambda: box.__setitem__("r", fn()), daemon=True)
    th.start()
    for _ in range(300):
        if bp.waiting_list():
            break
        threading.Event().wait(0.02)
    return th, box


def test_5_stop_at_caption_then_next_posts_without_touching_banner():
    for tpl in (_tpl(), None):                         # theo mẫu / tool tự tìm nút
        _start()
        th, box = _run_bg(lambda: bp.post_reel(JOB, PAGE, "clip.mp4", CAP, S, on_submit=lambda: LOG.append(("submit-mark",)),
                                               main_link=MAIN, tpl=tpl, stop_caption=True,
                                               on_wait=lambda: LOG.append(("waiting",))))
        w = bp.waiting_list()
        assert len(w) == 1 and w[0]["job"] == JOB["id"] and "Đã nhập xong caption - chờ bạn thao tác tiếp" in w[0]["message"]
        assert ("text", CAP) in LOG and ("waiting",) in LOG and ("front",) in LOG
        assert not [x for x in LOG if x[0] in ("click", "fill") and x[1] in ("custom", "url", "name", "save", "post")]
        FB["dialog"] = True                              # chưa bấm Lưu trên Facebook
        bp.answer_wait(JOB["id"], "next")
        for _ in range(200):
            if "còn mở" in (bp.waiting_list() or [{}])[0].get("message", ""):
                break
            threading.Event().wait(0.02)
        assert "còn mở" in bp.waiting_list()[0]["message"] and ("click", "post") not in LOG
        FB["dialog"] = False
        bp.answer_wait(JOB["id"], "next")
        th.join(10)
        r = box["r"]
        assert r["ok"] and r["submitted"] and r["manual"] and not r["banner"], r
        assert ("click", "custom") not in LOG and not [x for x in LOG if x[0] == "fill"]   # tool không tự gắn biểu ngữ
        assert LOG.index(("submit-mark",)) < LOG.index(("click", "post")) and not bp.waiting_list()


def test_6_cancel_holds_job_no_api():
    _start()
    db.set_state(bt.KEY.format(folder=PAGE["drive_folder"]), json.dumps(_tpl()))
    page = {**PAGE, "browser_mode": "template"}         # chế độ mẫu: Dừng ở bước caption bật mặc định
    j = T._job("t6")
    th, box = _run_bg(lambda: pub._browser_try(j, page, "clip.mp4", j["caption"], S, "tok", "v27.0", 30))
    assert bp.waiting_list()
    bp.answer_wait("t6", "cancel")
    th.join(10)
    res = box["r"]
    assert res["status"] == pub.HELD and res["error_code"] == bp.USER_CANCEL and "KHÔNG đăng" in res["error_message"]
    ev = " | ".join(e["message"] for e in db.job_events("t6"))
    assert "theo mẫu thao tác của Page (9 bước" in ev and "Đã nhập xong caption - chờ bạn thao tác tiếp" in ev, ev
    assert ("click", "post") not in LOG


def test_7_history_and_cart_after_manual_post():
    _start()
    page = {**PAGE, "browser_mode": "template", "browser_stop_caption": True}
    T.REELS[0] = set()
    j = T._job("t7")
    old = T.meta.page_reel_ids
    calls = [0]

    def reels(*a, **k):
        calls[0] += 1
        return [] if calls[0] == 1 else ["r_new"]
    T.meta.page_reel_ids = reels
    try:
        th, box = _run_bg(lambda: pub._browser_try(j, page, "clip.mp4", j["caption"], S, "tok", "v27.0", 30))
        bp.answer_wait("t7", "next")
        th.join(20)
    finally:
        T.meta.page_reel_ids = old
    job = db.get_job("t7")
    ev = " | ".join(e["message"] for e in db.job_events("t7"))
    assert "Bạn bấm Tiếp trong tool" in ev and "chờ bạn thao tác tiếp" in ev, ev
    info = pub.cart_info(job)
    assert info["state"] == "manual" and "bạn tự gắn" in info["text"] and "KHÔNG thấy" in info["text"], info


def test_8_ui_and_endpoints():
    html = Path("app/static/index.html").read_text(encoding="utf-8")
    for x in ('id="pmTplRec"', "Mở cửa sổ Facebook và thao tác mẫu", 'id="pmTplSave"', "Làm lại thao tác mẫu",
              'id="pmBrStop"', "Luôn dừng ở bước caption để tôi thao tác tiếp", 'id="pmBrMode"', 'id="waitBar"',
              "Đã nhập xong caption - chờ bạn thao tác tiếp", 'data-wait="next"', 'data-wait="cancel"',
              "browser_stop_caption: $('#pmBrStop').checked"):
        assert x in html, x
    main = Path("app/main.py").read_text(encoding="utf-8")
    for x in ('"/api/browser/template/record"', '"/api/browser/template/save"', '"/api/browser/template/delete"',
              '"/api/browser/waiting"', 'page["browser_stop_caption"]', 'page["browser_mode"]'):
        assert x in main, x


if __name__ == "__main__":
    n = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("PASS", name)
            n += 1
    print(f"OK {n}/{n}")
