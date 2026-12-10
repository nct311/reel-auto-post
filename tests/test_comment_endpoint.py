"""Comment link sau Reel: đúng endpoint POST /v27.0/{page_id}_{post_id}/comments, không còn lỗi (#12).
Chặn request ở tầng urllib để xem chính xác URL / body tool gửi đi (không gọi mạng).
Chạy: .venv\\Scripts\\python.exe -m tests.test_comment_endpoint"""
import io
import json
import shutil
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from app import meta_client as meta

SENT = []


class _Resp(io.BytesIO):
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def fake_urlopen(req, timeout=0):
    SENT.append({"method": req.get_method(), "url": req.full_url, "body": (req.data or b"").decode("utf-8")})
    path = urllib.parse.urlparse(req.full_url).path
    if path.endswith("/comments") and req.get_method() == "POST":
        obj = path.split("/")[2]
        if "_" not in obj:  # cách Meta thật phản ứng với post_id trần
            body = {"error": {"message": "(#12) singular statuses API is deprecated for versions v2.4 and higher",
                              "type": "OAuthException", "code": 12}}
            raise urllib.error.HTTPError(req.full_url, 400, "Bad Request", {}, io.BytesIO(json.dumps(body).encode()))
        return _Resp(json.dumps({"id": obj + "_c1"}).encode())
    if path.endswith("/comments"):
        return _Resp(json.dumps({"data": [{"id": "c1"}]}).encode())
    return _Resp(b"{}")


urllib.request.urlopen = fake_urlopen


def test_1_full_post_id_built_from_bare_post_id():
    F = meta.full_post_id
    assert F("1261999110338418", "122128550799487480") == "1261999110338418_122128550799487480"  # ca lỗi thật
    assert F("111", "111_999") == "111_999"
    assert F("111", "222_999") == "111_999"            # tiền tố sai Page -> ghép lại đúng Page
    assert F("111", "video:555", "555") == "111_555"    # Meta chưa trả post_id
    assert F("111", None, "555") == "111_555"
    assert F("111", None, None) == ""


def test_2_post_comment_uses_comments_edge_v27_and_message_body():
    SENT.clear()
    cid = meta.post_comment("1261999110338418_122128550799487480", "EAAtoken", "v27.0", "Link mua giảm 20%: https://s.shopee.vn/A", 30)
    assert cid.endswith("_c1")
    r = SENT[-1]
    assert r["method"] == "POST"
    assert r["url"] == "https://graph.facebook.com/v27.0/1261999110338418_122128550799487480/comments"
    body = urllib.parse.parse_qs(r["body"])
    assert body["message"] == ["Link mua giảm 20%: https://s.shopee.vn/A"] and body["access_token"] == ["EAAtoken"]
    assert "statuses" not in r["url"]


def test_3_bare_id_never_sent():
    SENT.clear()
    for bad in ("122128550799487480", "1512681150788201", "video:1", ""):
        try:
            meta.post_comment(bad, "EAAtoken", "v27.0", "x", 30)
            raise AssertionError("phải từ chối " + bad)
        except meta.GraphError as e:
            assert e.code == "COMMENT_BAD_TARGET"
    assert not SENT  # không gửi request nào với ID trần


def test_4_old_version_forced_to_v27():
    SENT.clear()
    meta.post_comment("111_222", "t", "v2.3", "x", 30)
    meta.first_comment("111_222", "t", "v19.0", 30)
    assert all("/v27.0/111_222/comments" in r["url"] for r in SENT)
    assert meta.graph_version_at_least("v28.0") == "v28.0"


def test_5_code_12_message_is_clear():
    e = meta._classify(400, {"error": {"code": 12, "message": "(#12) singular statuses API is deprecated"}})
    assert e.code == "META_DEPRECATED_ENDPOINT" and "{page_id}_{post_id}" in e.message


def test_6_old_job_stuck_at_comment_step_finishes_without_comment():
    """10/12/2026 bỏ comment ghim: bài cũ đang dừng ở bước comment (HISTORY_SAVED) -> chốt Đã đăng, KHÔNG gửi comment."""
    from app import config as cfg, db, publisher as pub
    tmp = Path(tempfile.mkdtemp(prefix="rap_cmt_"))
    try:
        db.DB_PATH, db._initialized = tmp / "app.db", False
        pub._sleep = lambda s: None
        settings = {**cfg.DEFAULT_SETTINGS, "dry_run": False, "first_comment_check_sec": 0}
        cfg.load_settings = lambda: dict(settings)
        cfg.load_tokens = lambda: {"1261999110338418": "EAAtoken"}
        job = {"id": "j1", "page_folder": "p", "page_name": "Tủ Đồ Nàng Thơ", "page_id": "1261999110338418",
               "post_id": "122128550799487480", "video_id": "1512681150788201", "comment": "Link mua giảm 20%: x",
               "attempts": 0, "status": pub.COMMENT_FAILED, "step": "HISTORY_SAVED"}
        db._q("INSERT INTO post_jobs (id, page_folder, page_name, page_id, code, clip_id, clip_name, clip_path, caption, "
              "comment, status, step, run_at, dry_run, created_at, updated_at, post_id, video_id) "
              "VALUES ('j1','p','Tủ Đồ Nàng Thơ','1261999110338418','8.12.2','c','x.mp4','/x','cap','Link mua giảm 20%: x',"
              "'COMMENT_FAILED','HISTORY_SAVED','2026-12-08 16:00:00',0,'t','t','122128550799487480','1512681150788201')")
        SENT.clear()
        delays = []
        pub._sleep = lambda s: delays.append(s)
        pushed = []
        old_auto = pub.botcake_push.auto_after_post
        pub.botcake_push.auto_after_post = lambda jb, s: pushed.append(jb["id"])
        try:
            pub.publish(db.get_job("j1"))
        finally:
            pub.botcake_push.auto_after_post = old_auto
        j = db.get_job("j1")
        assert not [r for r in SENT if r["method"] == "POST"]          # không gửi comment
        assert j["status"] == pub.POSTED and j["comment_status"] == "OFF" and not j["error_code"], j
        assert pushed == ["j1"]                                         # vẫn đẩy Botcake
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_7_stale_code_banner_and_restart():
    """App mở trước khi sửa code vẫn chạy bản cũ -> phải báo và cho Khởi động lại (không khi đang đăng dở)."""
    from fastapi import HTTPException
    from app import db, main, updater
    tmp = Path(tempfile.mkdtemp(prefix="rap_rst_"))
    old_restart, old_stamp = updater.restart_soon, main._CODE_STAMP
    try:
        db.DB_PATH, db._initialized = tmp / "app.db", False
        calls = []
        updater.restart_soon = lambda *a, **k: calls.append(1)
        assert main.code_stale() is False
        main._CODE_STAMP = 0.0
        assert main.code_stale() is True
        db._q("INSERT INTO post_jobs (id, page_folder, page_name, page_id, code, clip_id, clip_name, clip_path, caption, "
              "comment, status, step, run_at, dry_run, created_at, updated_at) VALUES "
              "('r1','p','P','1','1.1.1','c','x.mp4','/x','cap','cmt','POSTING','UPLOADED','t',0,'t','t')")
        try:
            main.restart_app()
            raise AssertionError("phải từ chối khi đang đăng dở")
        except HTTPException as e:
            assert e.status_code == 409 and "đang đăng" in e.detail and not calls
        db._q("UPDATE post_jobs SET status='POSTED'")
        assert main.restart_app() == {"ok": True} and calls == [1]
        html = (Path(main.__file__).parent / "static" / "index.html").read_text(encoding="utf-8")
        assert 'id="staleBanner"' in html and "/api/restart" in html and "s.code_stale" in html
    finally:
        updater.restart_soon, main._CODE_STAMP = old_restart, old_stamp
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    n = 0
    for name, fn in [(k, v) for k, v in globals().items() if k.startswith("test_")]:
        fn()
        n += 1
        print("PASS", name)
    print(f"{n} test PASS")
