"""Tự đẩy flow + keyword Botcake sau khi Reel có post_id (10/12/2026). HTTP giả lập, không gọi mạng.
Chạy: .venv\\Scripts\\python.exe -m tests.test_botcake_push"""
import io
import json
import shutil
import tempfile
import urllib.error
from pathlib import Path

from app import botcake as bcm
from app import botcake_api as api
from app import botcake_push as bp
from app import config as cfg
from app import db

TMP = Path(tempfile.mkdtemp(prefix="rap_bcp_"))
db.DB_PATH = TMP / "app.db"
db._initialized = False
api.TOKENS_FILE = TMP / "botcake_tokens.json"
PID = "1261999110338418"
KEY = "bc_test_key_123456"
FOLDER = "16. Test Page"
PAGE = {"drive_folder": FOLDER, "page_name": "Test Page", "page_id": PID, "botcake_enabled": True,
        "botcake_auto": True}
PAGES = [PAGE]
cfg.load_pages = lambda: PAGES
BASE = f"{api.BASE}/{PID}"
CALLS, REPLY = [], {}
MAIN = "https://s.shopee.vn/MAIN1"


class Resp(io.BytesIO):
    def __init__(self, status, body):
        super().__init__(json.dumps(body).encode())
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def fake_urlopen(req, timeout=0):
    CALLS.append((req.get_method(), req.full_url, dict(req.header_items()), req.data))
    status, body = REPLY[req.full_url]
    if status not in (200, 201):
        raise urllib.error.HTTPError(req.full_url, status, "x", {}, io.BytesIO(json.dumps(body).encode()))
    return Resp(status, body)


api.urllib.request.urlopen = fake_urlopen


def ok_replies():
    REPLY.clear()
    REPLY[f"{BASE}/flows"] = (201, {"success": True, "data": {"flow_id": 501}})
    REPLY[f"{BASE}/keywords"] = (201, {"success": True, "data": {"id": 9001, "active": False}})
    REPLY[f"{BASE}/keywords/9001/status"] = (200, {"success": True, "data": {"id": 9001, "active": True}})


def set_link(code, sets, product="Váy Dài Nữ 𝐍𝐀𝐓𝐓𝐈 𝐃𝐄𝐒𝐈𝐆𝐍𝐒"):
    db.set_link(FOLDER, code, MAIN, product, product, "", json.dumps(sets, ensure_ascii=False))


SETS = [{"set_no": 1, "links": [{"name": "👉Váy đỏ", "url": MAIN}, {"name": "👉Áo đen", "url": "https://s.shopee.vn/B2"}]}]


def setup():
    db.init_db() if hasattr(db, "init_db") else None
    api._save_keys({PID: KEY})
    api._save_user_token(PID, "bc_user_token_987654321")


def test_1_build_content_from_set_links_only():
    set_link("9.12.2", SETS)
    c = bp.build(PAGE, "9.12.2", db.get_link(FOLDER, "9.12.2"))
    assert c["name"] == "Váy Dài Nữ NATTI DESIGNS 9.12.2", c["name"]
    assert c["cards"] == [f"❤️ SET 1:\n👉 Váy đỏ: {MAIN}\n👉 Áo đen: https://s.shopee.vn/B2"], c["cards"]
    assert c["button_url"] == MAIN and c["phrases"] == ["váy dài nữ natti designs", "váy đỏ"]
    # nhiều link: mỗi thẻ <= 640 ký tự, mỗi link nguyên 1 dòng, không cắt link, không chữ nhắc thêm
    many = [{"set_no": n, "links": [{"name": f"Sản phẩm số {n}-{i} rất dài dài dài", "url": f"https://s.shopee.vn/L{n}x{i}xxxxxxxx"}
                                    for i in range(8)]} for n in (1, 2, 3)]
    set_link("9.12.3", many)
    c = bp.build(PAGE, "9.12.3", db.get_link(FOLDER, "9.12.3"))
    assert all(len(t) <= 640 for t in c["cards"]) and len(c["cards"]) <= 10 and bp.MORE_NOTE not in c["text"]
    urls = {lk["url"] for st in many for lk in st["links"]}
    got = [ln.split(": ", 1)[1] for ln in c["text"].splitlines() if ln.startswith("👉 ")]
    assert sorted(got) == sorted(urls)


def test_1b_message_format_three_sets_exactly_as_entered():
    """Tin nhắn riêng = đúng Set link đã nhập: ❤️ SET n:, mỗi sản phẩm 1 dòng 👉 tên: link, giữ dòng Mẫu phải,
    không giá, không chữ thừa, không lấy link nào ngoài dữ liệu đã nhập."""
    sets = [{"set_no": 1, "links": [{"name": "Áo mẫu trái", "url": MAIN}, {"name": "Áo mẫu phải", "url": "https://s.shopee.vn/R1"}]},
            {"set_no": 2, "links": [{"name": "Áo chấm bi", "url": "https://s.shopee.vn/S2a"}, {"name": "Mẫu phải", "url": "https://s.shopee.vn/S2b"}]},
            {"set_no": 3, "links": [{"name": "Chân váy", "url": "https://s.shopee.vn/S3a"}, {"name": "Mẫu phải", "url": "https://s.shopee.vn/S3b"}]}]
    set_link("9.12.20", sets)
    c = bp.build(PAGE, "9.12.20", db.get_link(FOLDER, "9.12.20"))
    assert c["cards"] == [
        f"❤️ SET 1:\n👉 Áo mẫu trái: {MAIN}\n👉 Áo mẫu phải: https://s.shopee.vn/R1",
        "❤️ SET 2:\n👉 Áo chấm bi: https://s.shopee.vn/S2a\n👉 Mẫu phải: https://s.shopee.vn/S2b",
        "❤️ SET 3:\n👉 Chân váy: https://s.shopee.vn/S3a\n👉 Mẫu phải: https://s.shopee.vn/S3b"], c["cards"]
    for bad in ("Dạ link", "giá", "Mua ngay", bp.MORE_NOTE, "₫", "000đ"):
        assert bad not in c["text"], bad
    ok_replies(); CALLS.clear()
    assert bp.push(FOLDER, "9.12.20")["ok"]
    body = json.loads(CALLS[0][3])
    cards = body["blocks"][0]["cards"]
    assert [x["text"] for x in cards] == c["cards"] and all("buttons" not in x for x in cards)   # không nút thừa


def test_2_three_steps_then_filled():
    ok_replies(); CALLS.clear()
    r = bp.push(FOLDER, "9.12.2")
    assert r["ok"] and r["status"] == bcm.FILLED and r["flow_id"] == "501" and r["keyword_id"] == "9001", r
    assert [c[1][len(BASE):] for c in CALLS] == ["/flows", "/keywords", "/keywords/9001/status"]
    assert all(c[2].get("Access-token") == KEY for c in CALLS)
    kw = json.loads(CALLS[1][3])
    assert kw["flow_id"] == 501 and kw["match_type"] == "contains" and kw["audience"] == "customer"
    assert json.loads(CALLS[2][3]) == {"active": True}
    row = db.get_pack(FOLDER, "9.12.2")
    assert row["status"] == bcm.FILLED and row["flow_id"] == "501" and row["keyword_id"] == "9001"
    CALLS.clear()
    assert bp.push(FOLDER, "9.12.2")["ok"] and not CALLS       # đã điền -> không tạo trùng


def test_3_error_keeps_pending_and_resumes_without_duplicate_flow():
    ok_replies(); CALLS.clear()
    set_link("9.12.4", SETS)
    REPLY[f"{BASE}/keywords"] = (422, {"success": False, "error_code": "keyword_limit_reached",
                                       "message": "Đã đủ 300 keyword", "llm_hint": "", "retryable": False})
    r = bp.push(FOLDER, "9.12.4")
    assert not r["ok"] and r["error_code"] == "keyword_limit_reached" and r["status"] == bcm.PENDING
    row = db.get_pack(FOLDER, "9.12.4")
    assert row["status"] == bcm.PENDING and row["flow_id"] == "501" and not row["keyword_id"]
    assert "tạo keyword" in row["push_error"] and "keyword_limit_reached" in row["push_error"]
    ok_replies(); CALLS.clear()
    r = bp.push(FOLDER, "9.12.4")                                # chạy lại: không tạo flow lần 2
    assert r["ok"] and [c[1][len(BASE):] for c in CALLS] == ["/keywords", "/keywords/9001/status"]
    # bật keyword lỗi -> vẫn Chờ điền, giữ keyword_id để lần sau chỉ bật
    set_link("9.12.5", SETS); ok_replies()
    REPLY[f"{BASE}/keywords/9001/status"] = (403, {"success": False, "error_code": "keyword_read_only",
                                                   "message": "ro", "llm_hint": "", "retryable": False})
    r = bp.push(FOLDER, "9.12.5")
    assert not r["ok"] and r["step"] == "bật keyword" and db.get_pack(FOLDER, "9.12.5")["status"] == bcm.PENDING
    # 201 khi tạo flow mới là thành công: 200 -> lỗi, không đánh dấu
    set_link("9.12.6", SETS); ok_replies()
    REPLY[f"{BASE}/flows"] = (200, {"success": True, "data": {"flow_id": 1}})
    r = bp.push(FOLDER, "9.12.6")
    assert not r["ok"] and r["step"] == "tạo flow" and db.get_pack(FOLDER, "9.12.6")["status"] == bcm.PENDING


def test_4_auto_only_after_real_post_and_page_switch():
    set_link("9.12.7", SETS); ok_replies(); CALLS.clear()
    job = {"id": "j1", "page_folder": FOLDER, "code": "9.12.7", "post_id": f"{PID}_1", "dry_run": 0}
    bp.auto_after_post(job, {"dry_run": True}); assert not CALLS                    # DRY_RUN
    bp.auto_after_post({**job, "post_id": "video:1"}, {"dry_run": False}); assert not CALLS
    PAGE["botcake_auto"] = False
    bp.auto_after_post(job, {"dry_run": False}); assert not CALLS                   # Page chưa bật tự đẩy
    PAGE["botcake_auto"] = True
    bp.auto_after_post(job, {"dry_run": False})
    assert len(CALLS) == 3 and db.get_pack(FOLDER, "9.12.7")["status"] == bcm.FILLED
    REPLY.clear()                                                                  # mạng hỏng -> không ném lỗi
    set_link("9.12.8", SETS)
    bp.auto_after_post({**job, "code": "9.12.8"}, {"dry_run": False})
    assert db.get_pack(FOLDER, "9.12.8")["status"] == bcm.PENDING


def test_4b_comment_reply_not_faked():
    """Botcake API không có lệnh cấu hình Bình luận › Bài viết cụ thể: không gọi endpoint tự chế,
    Lịch sử báo rõ chưa làm được qua API; chủ shop bấm Đã cấu hình tay thì mới ghi đã cấu hình."""
    spec_ops = ["/flows", "/keywords", "/keywords/9001/status"]
    set_link("9.12.21", SETS); ok_replies(); CALLS.clear()
    bp.auto_after_post({"id": "j9", "page_folder": FOLDER, "code": "9.12.21", "post_id": f"{PID}_21", "dry_run": 0},
                       {"dry_run": False})
    assert [c[1][len(BASE):] for c in CALLS] == spec_ops                     # không gọi thêm lệnh nào
    cm = bp.status_for(FOLDER, "9.12.21")["comment"]
    assert not cm["done"] and "CHƯA làm được qua API" in cm["text"] and cm["reply"] == bp.COMMENT_REPLY
    assert db.get_pack(FOLDER, "9.12.21")["comment_cfg"] == bp.COMMENT_API_NOT_SUPPORTED
    bp.mark_comment_done(FOLDER, "9.12.21")
    cm = bp.status_for(FOLDER, "9.12.21")["comment"]
    assert cm["done"] and "đã cấu hình tay" in cm["text"]
    CALLS.clear()
    bp.auto_after_post({"id": "j9", "page_folder": FOLDER, "code": "9.12.21", "post_id": f"{PID}_21", "dry_run": 0},
                       {"dry_run": False})
    assert bp.status_for(FOLDER, "9.12.21")["comment"]["done"]              # chạy lại không xóa đánh dấu tay
    src = Path("app/botcake_api.py").read_text(encoding="utf-8").lower()
    for made_up in ("post_private_repl", "comment_settings", "/comments", "/posts"):
        assert made_up not in src, made_up
    html = Path("app/static/index.html").read_text(encoding="utf-8")
    assert "function cmGuide" in html and "data-hcm" in html and "/api/botcake/comment-done" in html


def test_4c_auto_and_manual_at_same_time_no_duplicate():
    """Lỗi thật 11/12 (11.12.2): tự đẩy sau khi đăng + bấm Đẩy Botcake cùng lúc -> 2 flow, 2 keyword.
    Có khóa theo bài: chỉ 1 flow + 1 keyword; trong lúc đang đẩy Lịch sử báo Đang tự đẩy, không Chưa đẩy."""
    import threading
    import time
    set_link("9.12.30", SETS); ok_replies(); CALLS.clear()
    real, seen = api.urllib.request.urlopen, []

    def slow(req, timeout=0):
        time.sleep(0.3)
        if not seen:
            seen.append(bp.status_for(FOLDER, "9.12.30"))
        return real(req, timeout)
    api.urllib.request.urlopen = slow
    try:
        job = {"id": "j30", "page_folder": FOLDER, "code": "9.12.30", "post_id": f"{PID}_30", "dry_run": 0}
        th = [threading.Thread(target=bp.auto_after_post, args=(job, {"dry_run": False})),
              threading.Thread(target=bp.push, args=(FOLDER, "9.12.30"))]
        for t in th:
            t.start()
        for t in th:
            t.join()
    finally:
        api.urllib.request.urlopen = real
    paths = [c[1][len(BASE):] for c in CALLS]
    assert paths.count("/flows") == 1 and paths.count("/keywords") == 1, paths
    assert seen and seen[0]["result"] == "running" and "Đang tự đẩy" in seen[0]["text"], seen
    assert bp.status_for(FOLDER, "9.12.30")["result"] == "ok"


def test_4d_push_runs_right_after_post_id_before_reel_check():
    src = Path("app/publisher.py").read_text(encoding="utf-8")
    i = src.index("def _after_finish")
    body = src[i:src.index("def _verify_reel", i)]
    assert body.index("botcake_push.auto_after_post(job, s)") < body.index("_verify_reel(job, s, token")
    html = Path("app/static/index.html").read_text(encoding="utf-8")
    assert "['fail','none'].includes(j.botcake.result)" in html and "Đẩy lại Botcake" in html
    main = Path("app/main.py").read_text(encoding="utf-8")
    assert "botcake_push.is_running(folder, code)" in main


def test_5_publisher_and_ui_wired():
    src = Path("app/publisher.py").read_text(encoding="utf-8")
    assert "botcake_push.auto_after_post(job, s)" in src
    html = Path("app/static/index.html").read_text(encoding="utf-8")
    assert 'id="pmBcAuto"' in html and "data-hbc" in html and "/api/botcake/push" in html
    assert KEY not in json.dumps(bp.status_for(FOLDER, "9.12.2"))


def test_6_auto_default_on_and_history_message():
    """Mặc định tự đẩy (Page chưa chỉnh gì); Lịch sử luôn có dòng Đã đẩy thành công / Đẩy lỗi + mã."""
    PAGE.pop("botcake_auto", None)
    assert bp.auto_enabled(PAGE)
    set_link("9.12.9", SETS); ok_replies(); CALLS.clear()
    job = {"id": "j2", "page_folder": FOLDER, "code": "9.12.9", "post_id": f"{PID}_9", "dry_run": 0}
    bp.auto_after_post(job, {"dry_run": False})
    assert len(CALLS) == 3
    st = bp.status_for(FOLDER, "9.12.9")
    assert st["result"] == "ok" and st["text"].startswith("Đã đẩy Botcake thành công"), st
    assert "Váy Dài Nữ NATTI DESIGNS 9.12.9" in st["text"] and "váy dài nữ natti designs, váy đỏ" in st["text"]
    assert st["push_at"]
    # lỗi API -> "Đẩy Botcake lỗi · mã ..."
    set_link("9.12.10", SETS); ok_replies()
    REPLY[f"{BASE}/flows"] = (401, {"success": False, "error_code": "user_token_required", "message": "cần user token",
                                    "llm_hint": "", "retryable": False})
    bp.auto_after_post({**job, "code": "9.12.10"}, {"dry_run": False})
    st = bp.status_for(FOLDER, "9.12.10")
    assert st["result"] == "fail" and st["text"].startswith("Đẩy Botcake lỗi") and "user_token_required" in st["text"], st
    # Page chưa có key -> vẫn ghi lỗi để Lịch sử báo, không im lặng
    api._save_keys({})
    set_link("9.12.11", SETS); CALLS.clear()
    bp.auto_after_post({**job, "code": "9.12.11"}, {"dry_run": False})
    st = bp.status_for(FOLDER, "9.12.11")
    assert not CALLS and st["result"] == "fail" and "mã BOTCAKE_NO_KEY" in st["text"], st
    api._save_keys({PID: KEY})
    PAGE["botcake_auto"] = False
    assert not bp.auto_enabled(PAGE)
    PAGE["botcake_auto"] = True


if __name__ == "__main__":
    n = 0
    setup()
    try:
        for name, fn in [(k, v) for k, v in globals().items() if k.startswith("test_")]:
            fn()
            n += 1
            print("PASS", name)
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    print(f"{n} test PASS")
