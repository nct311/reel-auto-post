"""Tool tự trả lời bình luận Reel (12/12/2026): quét comment 7 ngày, rep công khai + nhắn riêng đúng Set link,
bỏ comment của Page, không trùng, chỉ nhắn khi can_reply_privately, báo rõ quyền thiếu. Meta giả lập, không gọi mạng.
Chạy: .venv\\Scripts\\python.exe -m tests.test_comment_reply"""
import json
import shutil
import tempfile
from datetime import timedelta
from pathlib import Path

from app import comment_reply as cr
from app import config as cfg
from app import db
from app import meta_client as meta

TMP = Path(tempfile.mkdtemp(prefix="rap_cr_"))
db.DB_PATH = TMP / "app.db"
db._initialized = False
PID = "1261999110338418"
FOLDER = "16. Her Daily look"
PAGE = {"drive_folder": FOLDER, "page_name": "Her Daily look", "page_id": PID, "enabled": True, "comment_reply": True}
PAGES = [PAGE]
cfg.load_pages = lambda: PAGES
cfg.load_tokens = lambda: {PID: "tok"}
SETTINGS = {**cfg.DEFAULT_SETTINGS, "dry_run": False}
cfg.load_settings = lambda: dict(SETTINGS)
cr.missing_scopes = lambda page: []          # đủ quyền (test 5 đổi lại)
SETS = [{"set_no": 1, "links": [{"name": "Áo nâu", "url": "https://s.shopee.vn/A1"},
                                {"name": "Chân váy", "url": "https://s.shopee.vn/A2"}]},
        {"set_no": 2, "links": [{"name": "Mẫu phải: Áo trắng", "url": "https://s.shopee.vn/B1"}]}]
POST = f"{PID}_122129"
COMMENTS = []
CALLS = []
FAIL = {}


def fake_request(method, url, *, data=None, headers=None, timeout=0):
    assert "access_token=tok" in url or (data and b"access_token=tok" in data)
    CALLS.append((method, url.split("?")[0].replace(meta.GRAPH_HOST + "/v27.0/", ""), data))
    path = CALLS[-1][1]
    for k, err in FAIL.items():
        if path.endswith(k):
            raise err
    if method == "GET" and path == f"{POST}/comments":
        return {"data": list(COMMENTS)}
    if method == "POST" and path == f"{PID}/messages":
        return {"recipient_id": "u", "message_id": "m1"}
    if method == "POST" and path.endswith("/comments"):
        return {"id": "reply1"}
    raise AssertionError(f"endpoint lạ: {method} {path}")


meta._request = fake_request
meta._post_form = lambda path, params, timeout: fake_request(
    "POST", f"{meta.GRAPH_HOST}/{path}", data=f"access_token={params['access_token']}".encode(), timeout=timeout) \
    if CALLS.append(("PARAMS", path, params)) is None else None


def c(cid, uid, name, can=True):
    return {"id": f"122129_{cid}", "from": {"id": uid, "name": name}, "message": "giá sao shop",
            "created_time": "2026-12-12T03:00:00+0000", "can_reply_privately": can}


def job(jid="j1"):
    return {"id": jid, "page_folder": FOLDER, "code": "12.12.1", "post_id": POST, "video_id": "v", "dry_run": 0}


def scan():
    db._q("UPDATE comment_watch SET last_scan=NULL")
    return cr.tick(threaded=False)


def posts():
    return [x for x in CALLS if x[0] in ("POST", "PARAMS")]


def test_1_starts_only_for_real_post_on_enabled_page():
    db.set_link(FOLDER, "12.12.1", "https://s.shopee.vn/A1", "Áo nâu", "Áo nâu", "", json.dumps(SETS, ensure_ascii=False))
    cr.start_watch(job(), {"dry_run": True})                          # DRY_RUN: không theo dõi
    assert not db._q("SELECT 1 FROM comment_watch")
    PAGE["comment_reply"] = False
    cr.start_watch(job(), SETTINGS)                                   # công tắc tắt (mặc định tắt)
    assert not db._q("SELECT 1 FROM comment_watch")
    assert cr.status_for_job(job())["state"] == "off"
    del PAGE["comment_reply"]
    assert not cr.enabled(PAGE)
    PAGE["comment_reply"] = True
    cr.start_watch(job(), SETTINGS)
    w = dict(db._q("SELECT * FROM comment_watch")[0])
    assert w["post_id"] == POST and w["status"] == cr.WATCHING
    assert w["until"][:10] == (cr._now() + timedelta(days=7)).strftime("%Y-%m-%d")
    st = cr.status_for_job(job())
    assert st["state"] == "watching" and "Đang theo dõi" in st["text"] and "Đã rep 0 comment, đã nhắn riêng 0 khách" in st["text"]
    assert "Không gắn thẻ được người comment" in st["text"] and "đã gắn thẻ" not in st["text"].lower()


def test_2_new_comment_public_reply_then_private_sets():
    COMMENTS[:] = [c("1", "u1", "Lan Anh"), c("2", PID, "Her Daily look")]   # comment 2 là của chính Page
    CALLS.clear()
    assert scan() == 1
    assert [x[1] for x in posts() if x[0] == "PARAMS"] == ["v27.0/122129_1/comments"]
    params = next(x[2] for x in posts() if x[0] == "PARAMS")
    assert "@" not in params["message"]                       # không gõ "@tên" giả làm gắn thẻ
    assert params["message"] == ("Mình đã gửi đủ link vào inbox cho bạn rồi nhé ❤️ Chưa thấy tin nhắn thì bạn "
                                 "kiểm tra mục Tin nhắn chờ nhé.\n❤️ SET 1:\n"
                                 "👉 Áo nâu: https://s.shopee.vn/A1\n👉 Chân váy: https://s.shopee.vn/A2\n"
                                 "❤️ SET 2:\n👉 Mẫu phải: Áo trắng: https://s.shopee.vn/B1")   # rep công khai đủ Set
    msg = next(x for x in CALLS if x[0] == "POST" and x[1] == f"{PID}/messages")
    body = json.loads(msg[2].decode("utf-8"))
    assert body["recipient"] == {"comment_id": "122129_1"}
    assert body["message"]["text"] == ("Lan Anh\n❤️ SET 1:\n👉 Áo nâu: https://s.shopee.vn/A1\n👉 Chân váy: https://s.shopee.vn/A2\n"
                                       "❤️ SET 2:\n👉 Mẫu phải: Áo trắng: https://s.shopee.vn/B1")
    st = cr.status_for_job(job())
    assert "Đã rep 1 comment, đã nhắn riêng 1 khách" in st["text"]


def test_2b_long_reply_split_one_set_per_comment_no_link_lost():
    big = [{"set_no": n, "links": [{"name": f"Món {n}.{i}", "url": f"https://s.shopee.vn/S{n}x{i}"} for i in range(5)]}
           for n in (1, 2, 3)]
    link = {"sets_json": json.dumps(big, ensure_ascii=False)}
    one = cr.public_parts(link)
    assert len(one) == 1 and one[0].startswith(cr.PUBLIC_REPLY) and cr.INBOX_HINT in one[0]
    parts = cr.public_parts(link, limit=340)
    assert len(parts) == 3 and parts[0].startswith(cr.opening() + "\n❤️ SET 1:")
    assert parts[1].startswith("❤️ SET 2:") and parts[2].startswith("❤️ SET 3:")
    urls = [f"https://s.shopee.vn/S{n}x{i}" for n in (1, 2, 3) for i in range(5)]
    assert all(sum(u in p for p in parts) == 1 for u in urls)            # đủ link, không link nào bị cắt / lặp
    tiny = cr.public_parts(link, limit=120)                               # 1 Set vẫn quá dài -> tách theo dòng
    assert all(len(p) <= 120 for p in tiny) and all(sum(u in p for p in tiny) == 1 for u in urls)


def test_3_never_twice_and_only_when_can_reply_privately():
    COMMENTS.append(c("3", "u3", "Minh", can=False))
    CALLS.clear()
    scan()
    scan()                                                            # quét lại: không rep trùng
    assert [x[1] for x in posts() if x[0] == "PARAMS"] == ["v27.0/122129_3/comments"]
    assert not [x for x in CALLS if x[1] == f"{PID}/messages"]       # can_reply_privately = false -> không nhắn
    row = dict(db._q("SELECT * FROM comment_seen WHERE comment_id='122129_3'")[0])
    assert row["message_error"] == "CANNOT_REPLY_PRIVATELY"
    st = cr.status_for_job(job())
    assert "Đã rep 2 comment, đã nhắn riêng 1 khách" in st["text"]


def test_4_permission_error_names_permission_and_page():
    COMMENTS.append(c("4", "u4", "Hoa"))
    FAIL[f"{PID}/messages"] = meta.GraphError(meta.PERMANENT, "META_PERMISSION", "x", 403, 10)
    scan()
    FAIL.clear()
    st = cr.status_for_job(job())
    assert st["state"] == "error" and "pages_messaging" in st["text"] and "Her Daily look" in st["text"]
    assert "Lỗi mã COMMENT_MESSAGE_META_PERMISSION_10" in st["text"]
    FAIL[f"{POST}/comments"] = meta.GraphError(meta.PERMANENT, "META_PERMISSION", "x", 403, 10)
    scan()
    FAIL.clear()
    st = cr.status_for_job(job())
    assert "pages_read_user_content" in st["text"] and "COMMENT_READ_" in st["text"]
    scan()                                                            # đọc lại được -> bỏ lỗi đọc
    assert cr.status_for_job(job())["state"] == "watching"


def test_5_missing_scopes_reported_at_start_not_marked_done():
    cr.missing_scopes = lambda page: ["pages_manage_engagement", "pages_messaging"]
    cr.start_watch(job("j2"), SETTINGS)
    st = cr.status_for_job(job("j2"))
    assert st["state"] == "error" and "pages_manage_engagement, pages_messaging" in st["text"]
    r = cr.check_page(FOLDER)
    assert not r["ok"] and r["missing"] == ["pages_manage_engagement", "pages_messaging"]
    cr.missing_scopes = lambda page: []


def test_6_ends_after_7_days_and_stops_when_switched_off_or_emergency():
    from app import publisher as pub
    PAGE["comment_reply"] = False
    CALLS.clear()
    scan()
    assert not CALLS and cr.status_for_job(job())["state"] == "paused"
    PAGE["comment_reply"] = True
    pub.is_stopped, real = (lambda: True), pub.is_stopped
    scan()
    pub.is_stopped = real
    assert not CALLS
    db._q("UPDATE comment_watch SET until=?", (cr._fmt(cr._now() - timedelta(minutes=1)),))
    scan()
    assert not [x for x in CALLS if "122129" in x[1]] and cr.status_for_job(job())["state"] == "ended"


def test_6b_fast_scan_steps_and_rate_limit_backs_off_only_that_page():
    now = cr._now()
    w = {"started_at": cr._fmt(now - timedelta(hours=2))}
    assert cr.interval_sec(w, now) == 30                                    # 24 giờ đầu: 30 giây
    assert cr.interval_sec({"started_at": cr._fmt(now - timedelta(hours=30))}, now) == 120
    assert cr.interval_sec({"started_at": cr._fmt(now - timedelta(days=4))}, now) == 300
    assert cr.LOOP_SEC <= 10
    # 2 Page cùng theo dõi; Page A bị Meta giới hạn tần suất khi đọc comment
    page_b = {**PAGE, "drive_folder": "B", "page_name": "Page B", "page_id": PID}
    PAGES.append(page_b)
    try:
        db._q("UPDATE comment_watch SET status=?", (cr.WATCHING,))
        db._q("UPDATE comment_watch SET until=?, started_at=?, error_code=NULL", (cr._fmt(now + timedelta(days=3)),
                                                                                cr._fmt(now - timedelta(hours=1))))
        db._q("DELETE FROM comment_watch WHERE job_id<>'j1'")
        db._q("INSERT INTO comment_watch(job_id, page_folder, code, page_id, post_id, started_at, until, status, replied,"
              " messaged) VALUES ('jb','B','12.12.1',?,?,?,?,?,0,0)", (PID, "B_post", cr._fmt(now),
                                                                      cr._fmt(now + timedelta(days=7)), cr.WATCHING))
        FAIL[f"{POST}/comments"] = meta.GraphError(meta.RATE_LIMIT, "META_RATE_LIMIT", "rate", 400, 80001)
        COMMENTS[:] = []
        CALLS.clear()
        def fake_b(method, url, **k):
            path = url.split("?")[0].replace(meta.GRAPH_HOST + "/v27.0/", "")
            if path == "B_post/comments":
                CALLS.append(("GET", path, None))
                return {"data": []}
            return fake_request(method, url, **k)
        meta._request = fake_b
        scan()
        st = cr.status_for_job(job())
        assert st["state"] == "error" and st["code"] == "COMMENT_RATE_LIMIT" and "giãn quét" in st["text"]
        assert "các Page khác vẫn chạy" in st["text"]
        assert ("GET", "B_post/comments", None) in CALLS                   # Page B vẫn quét
        CALLS.clear()
        scan()                                                              # Page A đang giãn -> không gọi Meta
        assert not [x for x in CALLS if x[1] == f"{POST}/comments"] and ("GET", "B_post/comments", None) in CALLS
        assert cr.rate_state(FOLDER)["level"] == 0
        # hết giờ giãn + Meta đọc lại được -> bỏ lỗi, quét bình thường
        FAIL.clear()
        db.set_state(f"comment_rl:{FOLDER}", json.dumps({"level": 0, "until": cr._fmt(now - timedelta(minutes=1))}))
        scan()
        assert not cr.rate_state(FOLDER) and cr.status_for_job(job())["state"] == "watching"
        assert "quét mỗi 30 giây" in cr.status_for_job(job())["text"] and "chưa dùng webhook" in cr.status_for_job(job())["text"]
    finally:
        meta._request = fake_request
        PAGES.remove(page_b)
        FAIL.clear()
        db._q("DELETE FROM comment_watch WHERE job_id='jb'")


def test_7_ui_has_switch_and_no_manual_modal():
    html = Path("app/static/index.html").read_text(encoding="utf-8")
    assert 'id="pmCr"' in html and "comment_reply: $('#pmCr').checked" in html and "j.comment_reply" in html
    assert "cmGuide" not in html and "Đã cấu hình tay" not in html
    src = Path("app/comment_reply.py").read_text(encoding="utf-8")
    import re
    logs = [ln for ln in src.splitlines() if re.search(r"\blog\.(info|warning|exception|error)\(", ln)]
    assert logs and not [ln for ln in logs if re.search(r"\btoken\b(?!\.)", ln.split("\"", 2)[-1])]  # token không vào log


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
