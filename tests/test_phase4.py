"""Nghiệm thu Phase 4 - Publisher (FR-13/14/15, FR-23..26, FR-28/29), Meta + rclone giả lập, không gọi mạng.
Chạy: .venv\\Scripts\\python.exe -m tests.test_phase4"""
import re
import shutil
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

from app import backup
from app import config as cfg
from app import db
from app import meta_client as meta
from app import publisher as pub
from app import rclone_client

TMP = Path(tempfile.mkdtemp(prefix="rap_p4_"))
db.DB_PATH = TMP / "app.db"
db._initialized = False
pub.TMP_DIR = TMP / "tmp"
backup.BACKUP_DIR = TMP / "backup"

# ---------------- môi trường giả ----------------
SETTINGS = {**cfg.DEFAULT_SETTINGS, "dry_run": False, "post_id_poll_times": 2, "post_id_poll_sec": 0}
PAGES = [{"drive_folder": "8.Chị Em Phối Đồ", "page_name": "Chị Em Phối Đồ", "page_id": "111", "enabled": True},
         {"drive_folder": "9.Tủ Đồ Có Gu", "page_name": "Tủ Đồ Có Gu", "page_id": "222", "enabled": True}]
TOKENS = {"111": "tok-111", "222": "tok-222"}
cfg.load_settings = lambda: dict(SETTINGS)
cfg.load_pages = lambda: [dict(p) for p in PAGES]
cfg.load_tokens = lambda: dict(TOKENS)
pub.revalidate = lambda job: {"ok": True, "caption": job["caption"], "comment": job["comment"],
                              "txt_hash": job["txt_hash"]}
SLEEPS: list[float] = []
pub._sleep = lambda s: SLEEPS.append(s)

CLOCK = [datetime(2026, 12, 7, 8, 0, 0, tzinfo=db.VN_TZ)]
pub._now = lambda: CLOCK[0]


def advance(minutes=0, seconds=0):
    CLOCK[0] += timedelta(minutes=minutes, seconds=seconds)


CALLS: list[tuple] = []
SCRIPT: dict[str, list] = {}  # tên hàm -> danh sách lỗi/kết quả lần lượt


def _next(name, default):
    q = SCRIPT.get(name) or []
    v = q.pop(0) if q else default
    if isinstance(v, Exception):
        raise v
    return v


def f_check(page_id, token, version="v27.0", timeout=30):
    CALLS.append(("check", page_id))
    if token == "BAD":
        reason, msg = meta.token_error_reason({"code": 190, "error_subcode": 460, "message": "password changed"})
        return {"ok": False, "code": "TOKEN_INVALID_190", "reason": reason, "message": msg}
    return _next("check", {"ok": True, "code": "TOKEN_OK", "message": "ok"})


def f_start(page_id, token, version, timeout):
    CALLS.append(("start", page_id))
    n = sum(1 for c in CALLS if c[0] == "start")
    return _next("start", {"video_id": f"9{page_id}{n}", "upload_url": ""})  # số như Meta thật


def f_upload(video_id, token, version, path, timeout, upload_url=""):
    CALLS.append(("upload", video_id, Path(path).stat().st_size))
    return _next("upload", None)


def f_finish(page_id, video_id, token, version, description, timeout, ai_label):
    CALLS.append(("finish", video_id, description, ai_label))
    return _next("finish", {"success": True})


def f_status(video_id, token, version, timeout):
    CALLS.append(("status", video_id))
    return _next("status", {"post_id": f"7{video_id}", "status": {"video_status": "ready"}})  # post_id TRẦN như Meta thật


def f_comment(object_id, token, version, message, timeout):
    CALLS.append(("comment", object_id, message))
    return _next("comment", "c_" + object_id)


def f_first(object_id, token, version, timeout):
    CALLS.append(("first", object_id))
    return _next("first", "c_" + object_id)  # mặc định: comment link là comment đầu tiên


def f_copy(src, dest_dir, timeout=120):
    CALLS.append(("copy", src))
    _next("copy", None)
    (Path(dest_dir) / "clip.mp4").write_bytes(b"x" * 2048)


meta.check_page_token, meta.reels_start, meta.reels_upload = f_check, f_start, f_upload
meta.reels_finish, meta.video_status, meta.post_comment = f_finish, f_status, f_comment
meta.first_comment = f_first
rclone_client.copy_file = f_copy

NET = lambda: meta.GraphError(meta.TRANSIENT, "META_NETWORK_ERROR", "Mất mạng.")
COMMENT = "🛍 Link các set trong video:\n\nSet 1\n1. A: https://s.shopee.vn/AAA111\n\nSet 2\n1. B: https://s.shopee.vn/B"
_seq = [0]


def row(code="7.12.1", clip_id=None, name=None, size=2048):
    _seq[0] += 1
    cid = clip_id or f"drive{_seq[0]}"
    return {"status": "READY", "code": code, "session": int(code[-1]),
            "clip": {"id": cid, "name": name or f"{code}_{_seq[0]}.mp4", "path": f".done/{code}.mp4", "size": size},
            "caption": {"ok": True, "text": f"Cap {code}\nhttps://s.shopee.vn/AAA111"}, "comment": COMMENT,
            "doc": {"txt_hash": "h1"}}


def reset():
    global CALLS
    CALLS.clear()
    SCRIPT.clear()
    SLEEPS.clear()
    SETTINGS["dry_run"] = False
    TOKENS.update({"111": "tok-111", "222": "tok-222"})
    db._q("DELETE FROM post_jobs")
    db._q("DELETE FROM job_events")
    db._q("DELETE FROM post_history")
    db._q("DELETE FROM app_state")
    db.set_state("first_run_completed", "true")
    # mỗi Page 1 via riêng: lỗi token của via này không dừng Page via kia
    import json
    db.set_state("vias", json.dumps([{"id": "va", "name": "Via A", "page_ids": ["111"]},
                                     {"id": "vb", "name": "Via B", "page_ids": ["222"]}]))


def new_job(page=0, **kw):
    r = pub.enqueue(PAGES[page], row(**kw))
    assert r["ok"], r
    return r["job"]["id"]


def run():
    return pub.publisher.run_due_once()


def job(jid):
    return db.get_job(jid)


def names():
    return [c[0] for c in CALLS]


# ---------------- tests ----------------
def test_dry_run_simulates_without_meta_or_download():
    reset()
    SETTINGS["dry_run"] = True
    jid = new_job()
    run()
    j = job(jid)
    assert j["status"] == pub.SIMULATED and j["dry_run"] == 1
    assert CALLS == []  # không tải clip, không gọi Meta
    assert not db.history_exists(j["clip_id"])


def test_real_post_full_flow():
    reset()
    jid = new_job()
    run()
    j = job(jid)
    assert j["status"] == pub.PIN_AUTO_DONE, (j["status"], j["error_message"])
    assert names() == ["check", "copy", "start", "upload", "finish", "status", "comment", "first"]
    fin = [c for c in CALLS if c[0] == "finish"][0]
    assert fin[2] == j["caption"] and fin[3] is True  # caption + is_ai_generated
    cm = [c for c in CALLS if c[0] == "comment"][0]
    assert cm[2] == COMMENT and cm[1] == j["post_id"]  # comment đủ link, đúng bài
    assert j["post_id"] == "111_791111" and db.history_map()[j["clip_id"]]["post_id"] == j["post_id"]
    assert db.history_map()[j["clip_id"]]["src"] == "POSTED"
    assert j["ai_label_status"] == "NEEDS_MANUAL_AI_LABEL" and j["pin_status"] == pub.PIN_AUTO_FIRST
    assert not j["cart_status"]  # không có bước gắn giỏ: thay bằng dòng "Link mua giảm 20%" (không gọi API gắn sản phẩm)
    assert not any("product" in str(c).lower() for c in CALLS)
    assert not any((pub.TMP_DIR).glob("*/*")), "còn file tạm"
    gap = pub._parse(db.get_state("next_real_post_at")) - CLOCK[0]
    assert timedelta(minutes=10) <= gap <= timedelta(minutes=25)
    steps = [e["step"] for e in db.job_events(jid)]
    for s in ("DOWNLOADED", "STARTED", "UPLOADED", "FINISH_SENT", "FINISHED", "HISTORY_SAVED", "DONE"):
        assert s in steps, (s, steps)
    # comment đăng 5-10 giây sau khi có post_id
    assert any(5 <= x <= 10 for x in SLEEPS), SLEEPS
    fc = [c for c in CALLS if c[0] == "first"][0]
    assert fc[1] == j["post_id"] and j["comment_id"] == "c_" + j["post_id"]
    # không còn bước tay nào: không có hàng chờ ghim / gắn giỏ, không có nút ghim
    v = pub.view()
    assert "pin_pending" not in v and "cart_pending" not in v
    assert not pub.job_action(jid, "pinned")["ok"] and not pub.job_action(jid, "cart_done")["ok"]
    assert job(jid)["status"] == pub.PIN_AUTO_DONE
    assert pub.job_action(jid, "ai_confirm")["ok"] and job(jid)["ai_label_status"] == "CONFIRMED"
    assert job(jid)["status"] == pub.PIN_AUTO_DONE


def test_comment_not_first_or_unchecked_needs_no_manual_step():
    reset()
    a = new_job()
    SCRIPT["first"] = ["c_someone_else"]  # đã có comment khác đứng trước
    run()
    j = job(a)
    assert j["status"] == pub.POSTED and j["pin_status"] == pub.PIN_AUTO_NOT_FIRST and j["comment_status"] == "OK"
    assert names().count("comment") == 1  # không đăng lại comment
    reset()
    b = new_job()
    SCRIPT["first"] = [NET(), None, NET()]  # Meta lỗi / chưa liệt kê comment
    run()
    j = job(b)
    assert j["status"] == pub.POSTED and j["pin_status"] == pub.PIN_AUTO_UNCHECKED and not j["error_code"]
    assert names().count("first") == 3 and names().count("comment") == 1
    # Không chặn lịch: bài kế tiếp vẫn đăng bình thường
    advance(minutes=30)
    c = new_job()
    run()
    assert job(c)["status"] == pub.PIN_AUTO_DONE


def test_comment_id_formats_match():
    assert meta.same_comment("123_456", "456") and meta.same_comment("456", "123_456")
    assert not meta.same_comment("123_456", "123_457") and not meta.same_comment(None, "1")


def test_no_duplicate_enqueue_or_post():
    reset()
    r1 = row(clip_id="same")
    assert pub.enqueue(PAGES[0], r1)["ok"]
    assert pub.enqueue(PAGES[0], r1)["code"] == "JOB_EXISTS"
    run()
    assert pub.enqueue(PAGES[0], r1)["code"] == "SKIP_ALREADY_POSTED"
    # kiểm tra lần 2 ngay trước đăng: clip được đánh dấu đã đăng sau khi tạo bài
    reset()
    jid = new_job(clip_id="x2")
    db.mark_manual([{"drive_id": "x2", "page_folder": PAGES[0]["drive_folder"], "name": "a"}], db.SRC_MANUAL)
    run()
    assert job(jid)["status"] == pub.SKIPPED and "start" not in names()


def test_same_video_two_pages_same_day_blocked():
    reset()
    new_job(0, name="7.12.1_hook.mp4", size=999)
    r = pub.enqueue(PAGES[1], row(name="7.12.1_hook.mp4", size=999))
    assert not r["ok"] and r["code"] == "SAME_VIDEO_OTHER_PAGE"


def test_retry_3_times_then_failed_no_4th():
    reset()
    SCRIPT["upload"] = [NET(), NET(), NET(), NET(), NET()]
    jid = new_job()
    expected = [(60, 120), (300, 360), (900, 960)]
    for lo, hi in expected:
        t0 = CLOCK[0]
        run()
        j = job(jid)
        assert j["status"] == pub.RETRY_WAIT, j
        wait = (pub._parse(j["run_at"]) - t0).total_seconds()
        assert lo <= wait <= hi, (wait, lo, hi)
        run()  # chưa tới giờ -> không thử (không vòng lặp nóng)
        assert names().count("upload") == expected.index((lo, hi)) + 1
        CLOCK[0] = pub._parse(j["run_at"])
    run()
    j = job(jid)
    assert j["status"] == pub.FAILED and j["attempts"] == 4
    assert names().count("upload") == 4  # lần đầu + 3 lần thử lại
    advance(minutes=60)
    run()
    assert names().count("upload") == 4  # không có lần thử nào nữa
    assert "finish" not in names() and not db.history_exists(j["clip_id"])


def test_token_190_stops_only_that_page():
    reset()
    TOKENS["111"] = "BAD"
    a = new_job(0)
    b = new_job(1)
    run()
    assert job(a)["status"] == pub.FAILED and job(a)["error_code"] == "TOKEN_INVALID_190"
    prob = pub.page_token_problem(PAGES[0]["drive_folder"])
    assert "đổi mật khẩu" in prob and "làm lại bước đổi token" in prob  # báo đúng lý do, không chung chung
    run()
    assert job(b)["status"] == pub.PIN_AUTO_DONE  # Page khác vẫn đăng
    assert names().count("start") == 1


def test_rate_limit_pauses_page_60_min():
    reset()
    SCRIPT["start"] = [meta.GraphError(meta.RATE_LIMIT, "META_RATE_LIMIT", "429")]
    jid = new_job()
    run()
    j = job(jid)
    assert j["status"] == pub.RETRY_WAIT and j["attempts"] == 0
    assert pub._parse(j["run_at"]) - CLOCK[0] >= timedelta(minutes=60)
    n = len(CALLS)
    for _ in range(5):
        advance(minutes=11)
        run()
    assert len(CALLS) == n  # im lặng trong lúc tạm dừng
    advance(minutes=10)
    run()
    assert job(jid)["status"] == pub.PIN_AUTO_DONE


def test_network_lost_right_after_finish_gives_exactly_one_reel():
    reset()
    SCRIPT["finish"] = [NET()]  # Meta có thể đã nhận finish nhưng app không nhận được phản hồi
    jid = new_job()
    run()
    j = job(jid)
    assert j["status"] == pub.RETRY_WAIT and j["step"] == "FINISH_SENT"
    CLOCK[0] = pub._parse(j["run_at"])
    run()
    j = job(jid)
    assert j["status"] == pub.PIN_AUTO_DONE
    assert names().count("start") == 1 and names().count("finish") == 1  # không đăng lại
    assert db.history_exists(j["clip_id"])


def test_crash_while_posting_recovers_and_unsure_goes_to_manual_check():
    reset()
    jid = new_job()
    db.update_job(jid, status=pub.POSTING, step="FINISH_SENT", video_id="v999")
    assert pub.recover_on_start() == 1
    SCRIPT["status"] = [{"status": {"video_status": "processing", "publishing_phase": {"status": "not_started"}}}]
    run()
    j = job(jid)
    assert j["status"] == pub.NEEDS_CHECK and "start" not in names() and "finish" not in names()
    assert not pub.job_action(jid, "retry")["ok"]  # không cho Thử lại mù
    assert pub.job_action(jid, "checked_posted")["ok"]
    assert db.history_exists(j["clip_id"]) and job(jid)["status"] == pub.COMMENT_FAILED
    assert pub.job_action(jid, "retry_comment")["ok"]
    run()
    assert job(jid)["status"] == pub.PIN_AUTO_DONE and names().count("comment") == 1


def test_crash_before_finish_restarts_safely():
    reset()
    jid = new_job()
    db.update_job(jid, status=pub.POSTING, step="UPLOADED", video_id="vold")
    pub.recover_on_start()
    run()
    assert job(jid)["status"] == pub.PIN_AUTO_DONE and names().count("finish") == 1


def test_finish_rejected_is_retryable():
    reset()
    SCRIPT["finish"] = [meta.GraphError(meta.PERMANENT, "META_ERROR", "Invalid parameter is_ai_generated")]
    jid = new_job()
    run()
    j = job(jid)
    assert j["status"] == pub.FAILED and j["step"] == "FINISH_REJECTED" and "tắt 'Gửi nhãn AI'" in j["error_message"]
    assert pub.job_action(jid, "retry")["ok"]
    SETTINGS["ai_label_param"] = False
    run()
    SETTINGS["ai_label_param"] = True
    assert job(jid)["status"] == pub.PIN_AUTO_DONE
    assert [c[3] for c in CALLS if c[0] == "finish"] == [True, False]


def test_gap_between_real_posts():
    reset()
    a = new_job(0)
    b = new_job(1)
    run()
    run()
    assert job(a)["status"] == pub.PIN_AUTO_DONE and job(b)["status"] == pub.RETRY_WAIT
    assert job(b)["run_at"] == db.get_state("next_real_post_at")
    CLOCK[0] = pub._parse(job(b)["run_at"])
    run()
    assert job(b)["status"] == pub.PIN_AUTO_DONE


def test_comment_transient_retry_does_not_repost_reel():
    reset()
    SCRIPT["comment"] = [NET()]
    jid = new_job()
    run()
    assert job(jid)["status"] == pub.RETRY_WAIT and db.history_exists(job(jid)["clip_id"])
    CLOCK[0] = pub._parse(job(jid)["run_at"])
    run()
    assert job(jid)["status"] == pub.PIN_AUTO_DONE
    assert names().count("start") == 1 and names().count("comment") == 2


def test_comment_waits_when_reel_not_ready_100_33():
    """Lỗi thật 09/12: comment gửi 8 giây sau khi Reel lên -> Meta (#100/33) "Object ... does not exist".
    Tool phải tự chờ rồi thử lại comment (không đăng lại Reel), không bắt chủ shop bấm tay."""
    reset()
    nr = lambda: meta._classify(400, {"error": {"code": 100, "error_subcode": 33, "message":  # noqa: E731
                                                "Unsupported post request. Object with ID '1_2' does not exist"}})
    assert meta.object_not_ready(nr()) and not meta.object_not_ready(NET())
    SCRIPT["comment"] = [nr(), nr()]
    jid = new_job()
    run()
    j = job(jid)
    assert j["status"] == pub.RETRY_WAIT and j["error_code"] == "COMMENT_NOT_READY" and j["step"] == "HISTORY_SAVED"
    assert j["comment_wait_tries"] == 1 and db.history_exists(j["clip_id"])
    assert pub._parse(j["run_at"]) - CLOCK[0] >= timedelta(seconds=29)
    CLOCK[0] = pub._parse(j["run_at"])
    run()
    assert job(jid)["comment_wait_tries"] == 2 and job(jid)["status"] == pub.RETRY_WAIT
    CLOCK[0] = pub._parse(job(jid)["run_at"])
    run()
    assert job(jid)["status"] == pub.PIN_AUTO_DONE and job(jid)["comment_status"] == "OK"
    assert names().count("start") == 1 and names().count("finish") == 1 and names().count("comment") == 3
    # hết lượt chờ -> mới báo Đã đăng - comment lỗi
    reset()
    SETTINGS["comment_not_ready_delays_sec"] = [30]
    try:
        SCRIPT["comment"] = [nr(), nr()]
        jid = new_job()
        run()
        CLOCK[0] = pub._parse(job(jid)["run_at"])
        run()
        assert job(jid)["status"] == pub.COMMENT_FAILED and names().count("start") == 1
        assert pub.job_action(jid, "retry_comment")["ok"] and job(jid)["comment_wait_tries"] == 0
    finally:
        SETTINGS.pop("comment_not_ready_delays_sec", None)


def test_emergency_stop_and_first_run_lock():
    reset()
    jid = new_job()
    pub.set_stopped(True)
    run()
    assert job(jid)["status"] == pub.QUEUED and CALLS == []
    pub.set_stopped(False)
    db.set_state("first_run_completed", "false")
    r = pub.enqueue(PAGES[0], row())
    assert not r["ok"] and r["code"] == "FIRST_RUN_LOCK"
    run()
    assert job(jid)["status"] == pub.HELD and job(jid)["error_code"] == "FIRST_RUN_LOCK"


def test_no_invented_pin_or_browser_automation():
    src = "\n".join(p.read_text(encoding="utf-8") for p in Path("app").glob("*.py"))
    assert not re.search(r"is_pinned\s*[\"']?\s*[:=]\s*[\"']?true|/pin\b|pin_comment", src, re.I)
    assert not re.search(r"selenium|playwright|pyppeteer|webdriver", src, re.I)  # cấm mô phỏng trình duyệt
    assert "/video_reels" in src and "upload_phase" in src


def test_link_label_last_in_caption_first_in_comment_sent_to_meta():
    """Bài cũ (dòng 'Link mua giảm 20%' ở ĐẦU caption) -> lúc đăng, caption gửi Meta có dòng đó ở CUỐI (sau hashtag),
    comment vẫn có dòng đó ĐẦU TIÊN; log ghi rõ chỉ là dòng chữ, không nói đã đổi tên thẻ xem trước của Shopee."""
    import logging
    reset()
    jid = new_job()
    old_cap = "Link mua giảm 20%: https://s.shopee.vn/AAA111\nCap 7.12.1\n👇 Đủ link ở bình luận\n#a #b"
    old_cmt = COMMENT + "\nLink mua giảm 20%: https://s.shopee.vn/AAA111"
    db.update_job(jid, caption=old_cap, comment=old_cmt)
    seen = []
    h = logging.Handler()
    h.emit = lambda rec: seen.append(rec.getMessage())
    from app.logs import log as applog
    applog.addHandler(h)
    try:
        run()
    finally:
        applog.removeHandler(h)
    fin = [c for c in CALLS if c[0] == "finish"][0]
    cm = [c for c in CALLS if c[0] == "comment"][0]
    assert fin[2] == "Cap 7.12.1\n👇 Đủ link ở bình luận\n#a #b\nLink mua giảm 20%: https://s.shopee.vn/AAA111", fin[2]
    assert cm[2].split("\n")[0] == "Link mua giảm 20%: https://s.shopee.vn/AAA111", cm[2]
    lab = [m for m in seen if m.startswith("LINK_LABEL")]
    assert lab and "thẻ link KHÔNG đổi được tên" in lab[0] and "đã đổi tên" not in " ".join(seen).lower()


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
