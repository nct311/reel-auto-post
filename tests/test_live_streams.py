"""Luồng "Đang đăng" ở đầu trang (11/12/2026): bấm Đăng ngay 1 hay nhiều clip thì thấy ngay từng luồng
(clip, Page, mã bài, bước), luồng xong tự thành Đã đăng có link Reel, luồng lỗi báo rõ lỗi.
Không gọi mạng. Chạy: .venv\\Scripts\\python.exe -m tests.test_live_streams"""
from datetime import timedelta
from pathlib import Path

from app import publisher as pub

NOW = pub._now()


def t(minutes=0):
    return pub._fmt(NOW + timedelta(minutes=minutes))


def job(jid, code, status, step="NEW", run_at=None, updated=None, events=(), **kw):
    j = {"id": jid, "page_name": "Her Daily Look", "page_folder": "16. Her Daily look", "code": code,
         "clip_path": f"11.12/{code}.mp4", "status": status, "step": step, "run_at": run_at or t(-1),
         "updated_at": updated or t(), "post_id": None, "reel_check": None, "error_code": None,
         "error_message": None, "events": [{"at": a, "status": s, "step": None, "message": m} for a, s, m in events]}
    j.update(kw)
    return j


def by_code(rows):
    return {r["code"]: r for r in rows}


def test_1_single_post_now_shows_clip_page_code_immediately():
    # vừa bấm Đăng ngay: bài QUEUED, run_at = bây giờ, chưa chạy
    rows = pub.live_streams([job("a", "11.12.1", pub.QUEUED, run_at=t())])
    assert len(rows) == 1
    r = rows[0]
    assert (r["code"], r["page_name"], r["clip"]) == ("11.12.1", "Her Daily Look", "11.12.1.mp4")
    assert r["kind"] == "wait" and "Chờ tới lượt" in r["text"]


def test_2_each_step_has_clear_text():
    want = {"NEW": "tải clip từ Drive", "STARTED": "tải clip lên Facebook", "FINISHED": "đang xử lý video"}
    for step, txt in want.items():
        r = pub.live_streams([job("a", "11.12.1", pub.POSTING, step=step, events=[(t(), pub.POSTING, "x")])])[0]
        assert r["kind"] == "run" and txt in r["text"], (step, r["text"])


def test_3_many_streams_all_listed_not_just_one():
    rows = pub.live_streams([
        job("a", "11.12.1", pub.POSTING, step="STARTED", events=[(t(-2), pub.POSTING, "Bắt đầu đăng")]),
        job("b", "11.12.2", pub.QUEUED, run_at=t(-1)),
        job("c", "10.12.2", pub.RETRY_WAIT, run_at=t(9), events=[(t(-1), pub.RETRY_WAIT, "Giãn cách giữa 2 Reel - đăng lúc 09:10.")]),
        job("d", "9.12.2", pub.QUEUED, run_at=t(240)),        # lịch hẹn chiều nay - chưa phải luồng đang đăng
    ])
    rs = by_code(rows)
    assert set(rs) == {"11.12.1", "11.12.2", "10.12.2"}, rs.keys()
    assert rows[0]["code"] == "11.12.1" and rows[0]["kind"] == "run"   # luồng đang chạy đứng đầu
    assert "Giãn cách" in rs["10.12.2"]["text"] and t(9)[11:16] in rs["10.12.2"]["text"]


def test_4_finished_becomes_posted_with_link_and_time():
    posted = job("a", "11.12.1", pub.POSTED, step="DONE", post_id="1261999110338418_1221",
                 reel_check="REEL_OK https://www.facebook.com/reel/1811087126633611/ · có trong tab Reels",
                 events=[(t(-3), pub.POSTING, "Bắt đầu đăng"), (t(-1), pub.POSTED, "Reel đã lên")])
    r = pub.live_streams([posted])[0]
    assert r["kind"] == "ok" and "Đã đăng xong" in r["text"] and "1261999110338418_1221" in r["text"]
    assert r["reel_url"] == "https://www.facebook.com/reel/1811087126633611/"
    assert r["posted_at"] == t(-1)
    # vừa có post_id, chưa kiểm xong: vẫn báo đã đăng + đang kiểm tra, link theo post_id
    posted2 = dict(posted, reel_check=None)
    r2 = pub.live_streams([posted2])[0]
    assert "đang kiểm tra" in r2["text"] and r2["reel_url"] == "https://www.facebook.com/1261999110338418_1221"


def test_5_error_is_explicit():
    f = job("a", "11.12.1", pub.FAILED, error_code="VIDEO_NO_PICTURE",
            error_message="Không đăng: clip không có hình.", events=[(t(-1), pub.POSTING, "Bắt đầu đăng")])
    r = pub.live_streams([f])[0]
    assert r["kind"] == "fail" and "VIDEO_NO_PICTURE" in r["text"] and "không có hình" in r["text"]


def test_6_old_finished_leaves_banner():
    old = job("a", "10.12.2", pub.POSTED, updated=t(-60), events=[(t(-62), pub.POSTING, ""), (t(-60), pub.POSTED, "")])
    marked = job("b", "9.12.2", pub.POSTED, updated=t(-1), events=[(t(-1), pub.POSTED, "Đánh dấu đã đăng")])  # không qua đăng
    assert pub.live_streams([old, marked]) == []


def test_7_reel_url_from_checks():
    assert pub.reel_url({"reel_check": "REEL_NOT_VERIFIED permalink=/reel/55/ · có trong tab Reels: KHÔNG"}) \
        == "https://www.facebook.com/reel/55/"
    assert pub.reel_url({"reel_check": "REEL_CHECK_ERROR 190", "post_id": "video:9"}) == ""


def test_8_ui_has_live_panel_on_every_screen():
    h = Path("app/static/index.html").read_text(encoding="utf-8")
    main = h.split("<main>", 1)[1]
    assert main.index('id="liveCard"') < main.index('id="todayCard"') < main.index('<section')   # đầu trang, mọi màn
    assert "function renderLive" in h and "renderLive(v.live" in h
    assert "<th>Clip</th>" in h and "Link Reel" in h and "Giờ đăng" in h



def test_9_saved_box_hides_post_now_once_posted():
    """Khối Đã lưu link: bài đã đăng / đang đăng thì KHÔNG còn nút Đăng ngay; tự cập nhật theo danh sách bài
    (5 giây, 2 giây khi đang đăng) - không cần làm mới hay chuyển tab."""
    h = Path("app/static/index.html").read_text(encoding="utf-8")
    fn = h[h.index("function lkSavedRender"):h.index("const openJobs = new Set();")]
    posted_branch = fn[fn.index("POSTED_ST.includes(j.status)"):fn.index("} else if(j && ['POSTING'")]
    assert "lkSavedNow" not in posted_branch and "Mở Reel" in posted_branch and "b.text" in posted_branch
    assert "lkSavedNow" not in fn[fn.index("} else if(j && ['POSTING'"):fn.index("} else if(box.dataset.cap")]
    assert "lkSavedRender();" in h[h.index("async function loadJobs"):h.index("$('#btnStop').onclick")]
    assert '<button class="btn-primary" id="lkSavedNow">' not in h.split("function lkSavedRender")[0]   # không vẽ cứng nữa

if __name__ == "__main__":
    n = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            n += 1
            print("PASS", name)
    print(f"OK {n}/{n}")
