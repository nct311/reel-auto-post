"""Comment kích hoạt giỏ hàng (13/12/2026): Page tự đăng 1 comment Set link ngay khi Reel có post_id.
Meta giả lập - không gọi mạng. Chạy: .venv\\Scripts\\python.exe -m tests.test_cart_comment"""
import json
import shutil
import tempfile
from pathlib import Path

from app import config as cfg
from app import db
from app import meta_client as meta

TMP = Path(tempfile.mkdtemp(prefix="rap_cc_"))
db.DB_PATH = TMP / "app.db"
db._initialized = False
from app import cart_comment as cc          # noqa: E402
from app import comment_reply as cr         # noqa: E402

PID = "1261999110338418"
FOLDER = "16. Her Daily look"
PAGE = {"drive_folder": FOLDER, "page_name": "Her Daily look", "page_id": PID, "enabled": True, "comment_reply": True}
cfg.load_pages = lambda: [PAGE]
cfg.load_tokens = lambda: {PID: "tok"}
S = {**cfg.DEFAULT_SETTINGS, "dry_run": False}
cfg.load_settings = lambda: dict(S)
SETS = [{"set_no": 1, "links": [{"name": "Áo nâu", "url": "https://s.shopee.vn/A1"}]},
        {"set_no": 2, "links": [{"name": "Mẫu phải: Áo trắng", "url": "https://s.shopee.vn/B1"}]}]
db.set_link(FOLDER, "13.12.1", "https://s.shopee.vn/A1", "Áo nâu", "Áo nâu", "", json.dumps(SETS, ensure_ascii=False))
SENT = []
PLAN = []


def fake_comment(object_id, token, version, message, timeout):
    SENT.append((object_id, message))
    if PLAN:
        err = PLAN.pop(0)
        if err:
            raise err
    return f"{object_id}_c{len(SENT)}"


meta.post_comment = fake_comment


def job(post="1261999110338418_900", jid="j1"):
    return {"id": jid, "page_folder": FOLDER, "code": "13.12.1", "page_id": PID, "post_id": post}


def test_1_message_is_exact_sets_and_posted_once():
    st = cc.post_after_reel(job(), "tok", S, sleep=lambda s: None)
    assert st["status"] == cc.POSTED and len(SENT) == 1
    assert SENT[0] == ("1261999110338418_900", "❤️ SET 1:\n👉 Áo nâu: https://s.shopee.vn/A1\n❤️ SET 2:\n"
                                               "👉 Mẫu phải: Áo trắng: https://s.shopee.vn/B1")
    cc.post_after_reel(job(), "tok", S)                       # gọi lại (khởi động lại / đối chiếu): không trùng
    cc.post_after_reel(job(jid="j2"), "tok", S)               # bài đăng lại nhưng cùng Reel: không trùng
    assert len(SENT) == 1
    t = cc.status_text(job())
    assert t["state"] == "posted" and t["text"].startswith("Comment link đầu tiên: Đã đăng lúc")
    assert "API không ghim được comment" in t["text"] and "ghim tay trên Facebook" in t["text"]
    assert "đã ghim" not in t["text"].lower() and "tool không đọc được giỏ qua API" in t["text"]


def test_2_not_ready_waits_then_posts():
    SENT.clear()
    PLAN[:] = [meta.GraphError(meta.PERMANENT, "META_ERROR_100", "Object with ID does not exist", 400, 100, 33), None]
    waits = []
    st = cc.post_after_reel(job("1261999110338418_901"), "tok", S, sleep=waits.append)
    assert st["status"] == cc.POSTED and len(SENT) == 2 and waits == [cc.NOT_READY_WAIT]


def test_3_error_shows_code_and_says_not_activated_then_retry():
    SENT.clear()
    PLAN[:] = [meta.GraphError(meta.PERMANENT, "META_ERROR_200", "Permissions error", 403, 200)]
    j = job("1261999110338418_902")
    st = cc.post_after_reel(j, "tok", S, sleep=lambda s: None)
    assert st["status"] == cc.FAILED
    t = cc.status_text(j)
    assert t["state"] == "error" and "Lỗi mã META_ERROR_200_200" in t["text"] and "Chưa kích hoạt được giỏ hàng" in t["text"]
    assert t["can_retry"]
    r = cc.retry(j)
    assert r["ok"] and len(SENT) == 2 and cc.status_text(j)["state"] == "posted"


def test_4_interrupted_while_sending_never_resent():
    SENT.clear()
    j = job("1261999110338418_903")
    cc._put(j["post_id"], status=cc.SENDING, at="2026-12-13 08:00:00", sent=0, total=1)
    st = cc.post_after_reel(j, "tok", S)
    assert st["status"] == cc.SENDING and not SENT
    assert cc.status_text(j)["state"] == "unsure" and "không gửi lại" in cc.status_text(j)["text"]


def test_5_no_link_no_comment():
    SENT.clear()
    j = {**job("1261999110338418_904"), "code": "14.12.1"}
    assert cc.post_after_reel(j, "tok", S)["status"] == cc.NO_LINK and not SENT


def test_6_reply_bot_skips_page_cart_comment_even_without_from():
    """Token không trả 'from' -> comment kích hoạt giỏ của Page vẫn KHÔNG bị coi là comment khách."""
    calls = []

    def fake_req(method, url, *, data=None, headers=None, timeout=0):
        calls.append((method, url.split("?")[0]))
        if method == "GET":
            return {"data": [{"id": "1261999110338418_900_c1", "message": "❤️ SET 1:", "can_reply_privately": False}]}
        raise AssertionError("không được rep / nhắn riêng comment của chính Page")

    old = meta._request
    meta._request = fake_req
    try:
        db._q("INSERT INTO comment_watch(job_id, page_folder, code, page_id, post_id, started_at, until, status, replied,"
              " messaged) VALUES ('j1',?,?,?,?,?,?,?,0,0)", (FOLDER, "13.12.1", PID, "1261999110338418_900",
                                                            "2026-12-13 08:00:00", "2099-01-01 00:00:00", cr.WATCHING))
        got = cr.scan_one(dict(db._q("SELECT * FROM comment_watch")[0]), PAGE, "tok", S)
        assert got == {"new": 0, "replied": 0, "messaged": 0} and all(m == "GET" for m, _ in calls)
    finally:
        meta._request = old


def test_7_ui_and_history_line():
    h = Path("app/static/index.html").read_text(encoding="utf-8")
    assert "j.cart_comment" in h and "data-ccretry" in h and "/api/cart-comment/retry" in h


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
