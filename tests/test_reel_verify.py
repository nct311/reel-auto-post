"""Đăng Reel đúng lệnh /video_reels (không /stories, không /videos) + kiểm tra sau khi đăng là Reel thật.
Graph API giả lập, không gọi mạng. Chạy: .venv\\Scripts\\python.exe -m tests.test_reel_verify"""
import re
import shutil
import tempfile
import time
from pathlib import Path

from app import db
from app import meta_client as meta
from app import publisher as pub

TMP = Path(tempfile.mkdtemp(prefix="rap_reel_"))
db.DB_PATH = TMP / "app.db"
db._initialized = False
PID, VID = "1261999110338418", "29381533341499741"
S = {"graph_version": "v27.0", "command_timeout_sec": 5}
STATE = {}
PUB = [True, "EVERYONE"]
SLEEPS = []
pub._sleep = lambda sec: SLEEPS.append(sec)  # không chờ thật


def make_job():
    job = {"id": "jr1", "page_folder": "16. Her Daily look", "page_name": "Her Daily Look", "page_id": PID,
           "code": "10.12.2", "session": 2, "clip_id": "c1", "clip_name": "10.12.2.mp4", "clip_path": "x",
           "clip_size": 1, "txt_hash": "", "caption": "", "comment": "", "status": pub.POSTED, "step": "HISTORY_SAVED",
           "run_at": "2026-12-10 14:20:00", "attempts": 1, "dry_run": 0, "video_id": VID,
           "post_id": f"{PID}_122128985541487480", "created_at": db.now_iso(), "updated_at": db.now_iso()}
    db.insert_job(job)
    return job


def fake(permalink, reel_ids, stories):
    meta.video_status = lambda vid, tok, ver, to: {"permalink_url": permalink, "post_id": "1", "published": PUB[0],
                                                   "privacy": {"value": PUB[1]}, "status": {"video_status": "ready"}}
    meta.page_reel_ids = lambda pid, tok, ver, to, limit=25: reel_ids
    meta.page_stories = lambda pid, tok, ver, to, limit=10: stories


def test_1_only_video_reels_endpoint_in_code():
    src = Path("app/meta_client.py").read_text(encoding="utf-8")
    posts = re.findall(r'_post_form\(f"\{version\}/\{page_id\}/(\w+)"', src)
    assert posts and set(posts) == {"video_reels"}, posts            # start + finish đều /video_reels
    for p in Path("app").glob("*.py"):
        t = p.read_text(encoding="utf-8")
        assert not re.search(r'_post_form\([^)]*/(stories|videos|photo_stories|video_stories)', t), p
        assert "/feed" not in t or p.name == "meta_client.py" and "_post_form" not in t.split("/feed")[0][-80:], p


def test_2_verified_reel_recorded():
    db.init_db() if hasattr(db, "init_db") else None
    job = make_job()
    fake(f"/reel/{VID}/", ["1", VID], [])
    pub._verify_reel(job, S, "tok", None)
    j = db.get_job("jr1")
    assert j["reel_check"].startswith("REEL_OK https://www.facebook.com/reel/") and "chia sẻ sang Tin" not in j["reel_check"]


def test_3_not_in_reels_tab_is_flagged():
    fake(f"/{PID}/videos/{VID}/", ["1"], [])
    job = db.get_job("jr1")
    pub._verify_reel(job, S, "tok", None)
    assert db.get_job("jr1")["reel_check"].startswith("REEL_NOT_VERIFIED")


def test_3b_processing_is_rechecked_not_false_alarm():
    """Lỗi thật 11/12 (bài 11.12.1): kiểm ngay lúc video còn processing, chưa có trong danh sách Reels ->
    báo nhầm. Phải chờ rồi kiểm lại tới khi Reel xuất hiện."""
    calls = {"n": 0}

    def status(vid, tok, ver, to):
        calls["n"] += 1
        return {"permalink_url": f"/reel/{VID}/", "published": True, "privacy": {"value": "EVERYONE"},
                "status": {"video_status": "processing" if calls["n"] < 3 else "ready"}}
    meta.video_status = status
    meta.page_reel_ids = lambda pid, tok, ver, to, limit=25: [VID] if calls["n"] >= 3 else []
    meta.page_stories = lambda pid, tok, ver, to, limit=10: []
    SLEEPS.clear()
    pub._verify_reel(db.get_job("jr1"), S, "tok", None)
    assert db.get_job("jr1")["reel_check"].startswith("REEL_OK"), db.get_job("jr1")["reel_check"]
    assert len(SLEEPS) == 2 and calls["n"] == 3
    SLEEPS.clear()                                          # không bao giờ xuất hiện -> chỉ chờ hữu hạn rồi báo
    meta.page_reel_ids = lambda pid, tok, ver, to, limit=25: []
    calls["n"] = -100
    pub._verify_reel(db.get_job("jr1"), {**S, "reel_verify_tries": 4}, "tok", None)
    assert db.get_job("jr1")["reel_check"].startswith("REEL_NOT_VERIFIED") and len(SLEEPS) == 3


def test_4_auto_story_by_facebook_is_reported():
    now = int(time.time())
    fake(f"/reel/{VID}/", [VID], [{"post_id": "177", "media_type": "photo", "creation_time": str(now - 3)},
                                  {"post_id": "114", "media_type": "photo", "creation_time": str(now - 90000)}])
    pub._verify_reel(db.get_job("jr1"), S, "tok", None)
    rc = db.get_job("jr1")["reel_check"]
    assert rc.startswith("REEL_OK") and "Facebook tự chia sẻ sang Tin (1 Tin" in rc, rc


def test_4b_not_public_or_unpublished_is_flagged():
    fake(f"/reel/{VID}/", [VID], [])
    for pub_state in ([True, "SELF"], [False, "EVERYONE"]):
        PUB[:] = pub_state
        pub._verify_reel(db.get_job("jr1"), S, "tok", None)
        rc = db.get_job("jr1")["reel_check"]
        assert rc.startswith("REEL_NOT_VERIFIED") and "quyền xem" in rc, rc
    PUB[:] = [True, "EVERYONE"]
    pub._verify_reel(db.get_job("jr1"), S, "tok", None)
    assert "công khai (EVERYONE), đã xuất bản" in db.get_job("jr1")["reel_check"]


def test_4c_broken_video_never_sent_to_meta():
    from tests.mp4util import fake_mp4
    from app import video_check
    d = TMP / "v"
    d.mkdir(exist_ok=True)
    cases = {"VIDEO_NOT_MP4": b"x" * 4096, "VIDEO_CORRUPT": fake_mp4(4096)[:3000],
             "VIDEO_NO_PICTURE": fake_mp4(4096, video=False), "VIDEO_BAD_LENGTH": fake_mp4(4096, seconds=1.0)}
    for code, data in cases.items():
        p = d / f"{code}.mp4"
        p.write_bytes(data)
        try:
            video_check.inspect(str(p))
            raise AssertionError(code)
        except video_check.VideoInvalid as e:
            assert e.code == code, (code, e.code)
    src = Path("app/publisher.py").read_text(encoding="utf-8")
    assert src.index("video_check.inspect(clip_file)") < src.index("meta.reels_start(")


def test_5_graph_error_never_breaks_posted_job():
    def boom(*a, **k):
        raise meta.GraphError(meta.TRANSIENT, "META_NETWORK_ERROR", "x")
    meta.video_status = boom
    pub._verify_reel(db.get_job("jr1"), S, "tok", None)
    j = db.get_job("jr1")
    assert j["reel_check"] == "REEL_CHECK_ERROR META_NETWORK_ERROR" and j["status"] == pub.POSTED


def test_6_wired_after_post_and_shown_in_history():
    src = Path("app/publisher.py").read_text(encoding="utf-8")
    body = src[src.index("def _after_finish"):src.index("def _verify_reel(")]
    # 11/12/2026: đẩy Botcake ngay khi có post_id, rồi mới kiểm Reel (kiểm Reel có thể mất 1-2 phút)
    assert body.index("botcake_push.auto_after_post(job, s)") < body.index("_verify_reel(job, s, token")
    assert "post_comment(" not in src and "first_comment(" not in src     # 10/12/2026: không đăng comment ghim
    html = Path("app/static/index.html").read_text(encoding="utf-8")
    assert "reelLine(j)" in html and "có trong tab Reels" in html


if __name__ == "__main__":
    n = 0
    try:
        for name, fn in [(k, v) for k, v in globals().items() if k.startswith("test_")]:
            fn()
            n += 1
            print("PASS", name)
        print(f"{n} test PASS")
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
