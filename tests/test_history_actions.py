"""Màn Lịch sử: nút Xóa / Đăng lại / Xóa tất cả. Dùng môi trường giả của Phase 4 (Meta + rclone giả, DB tạm).
Chạy: .venv\\Scripts\\python.exe -m tests.test_history_actions"""
from pathlib import Path

from tests import test_phase4 as h  # dựng DB tạm + Meta/rclone giả (không gọi mạng, không đụng DB thật)
from app import db, match_service, report
from app import meta_client as meta
from app import publisher as pub

ROWS: dict[str, dict] = {}


def f_match(folder, day, month):
    return {"rows": [r for k, r in ROWS.items() if k.startswith(folder + "|")]}


match_service.match_one_page = f_match


def make(code="7.12.1", page=0, **kw):
    r = h.row(code=code, **kw)
    res = pub.enqueue(h.PAGES[page], r)
    assert res["ok"], res
    ROWS[h.PAGES[page]["drive_folder"] + "|" + code] = r  # txt + clip hiện tại trên Drive cho mã này
    return res["job"]["id"]


def setup():
    h.reset()
    ROWS.clear()


def ids():
    return {j["id"] for j in db.list_jobs(limit=1000)}


def test_1_delete_posted_row_keeps_reel_and_no_repost():
    setup()
    jid = make()
    h.run()
    j = h.job(jid)
    assert j["status"] == pub.POSTED
    day = j["run_at"][:10]
    assert report.daily(day)["posted"] == 1
    calls_before = len(h.CALLS)
    r = pub.delete_job(jid)
    assert r["ok"] and "không bị xóa" in r["message"]
    assert jid not in ids() and db.job_events(jid) == []
    assert report.daily(day)["posted"] == 0                       # số liệu Báo cáo ngày cập nhật ngay
    assert len(h.CALLS) == calls_before                           # không gọi Meta (không xóa Reel)
    assert db.history_exists(j["clip_id"])                        # bảng chống trùng giữ nguyên
    again = pub.enqueue(h.PAGES[0], ROWS["8.Chị Em Phối Đồ|7.12.1"])
    assert not again["ok"] and again["code"] == "SKIP_ALREADY_POSTED"  # xóa log không mở đường đăng trùng


def test_2_delete_blocked_for_queued():
    setup()
    jid = make()
    r = pub.delete_job(jid)
    assert not r["ok"] and "không xóa" in r["message"] and jid in ids()


def test_3_delete_all_filtered_skips_waiting():
    setup()
    a = make("7.12.1", page=0)
    h.run()                                                       # a đã đăng
    b = make("7.12.2", page=0)                                    # b đang chờ
    c = make("7.12.1", page=1, size=4096)
    pub.job_action(c, "cancel")                                   # c đã hủy, Page khác
    r = report.delete_filtered(page="8.Chị Em Phối Đồ")
    assert r["deleted"] == 1 and r["skipped"] == 1 and "Đang chờ" in r["message"]
    assert a not in ids() and b in ids() and c in ids()          # chỉ xóa dòng đang lọc, giữ bài đang chờ
    r = report.delete_filtered()
    assert r["deleted"] == 1 and b in ids() and c not in ids()


def test_4_repost_failed_job_creates_new_job_and_posts():
    setup()
    h.SCRIPT["start"] = [meta.GraphError(meta.PERMANENT, "META_PERMISSION", "Thiếu quyền.")]
    old = make()
    h.run()
    assert h.job(old)["status"] == pub.FAILED
    r = pub.repost_job(old)
    assert r["ok"] and r["mode"] == "new_job", r
    new = r["job"]["id"]
    assert new != old and h.job(new)["clip_id"] == h.job(old)["clip_id"] and h.job(new)["code"] == "7.12.1"
    h.run()
    n = h.job(new)
    assert n["status"] == pub.POSTED and n["post_id"], n
    assert h.job(old)["status"] == pub.FAILED                     # dòng cũ giữ nguyên, có dòng mới
    assert len([c for c in h.CALLS if c[0] == "finish"]) == 1     # đúng 1 Reel lên
    # bấm Đăng lại lần nữa ở dòng lỗi cũ: clip đã đăng thành công -> từ chối, không trùng
    r2 = pub.repost_job(old)
    assert not r2["ok"] and "không đăng trùng" in r2["message"]
    assert len(db.list_jobs(limit=100)) == 2
    hist = report.history()["rows"]
    assert {x["id"] for x in hist} == {old, new}


def test_5_posted_row_has_no_comment_repost():
    """10/12/2026: không còn comment ghim -> bài đã đăng không có Đăng lại / Đăng lại comment; bài cũ COMMENT_FAILED cũng vậy."""
    setup()
    jid = make()
    h.run()
    assert h.job(jid)["status"] == pub.POSTED and "comment" not in [c[0] for c in h.CALLS]
    assert not pub.repost_job(jid)["ok"]
    db.update_job(jid, status=pub.COMMENT_FAILED)                  # bài cũ trước bản này
    assert not pub.repost_job(jid)["ok"] and not pub.job_action(jid, "retry_comment")["ok"]
    assert pub.STATUS_LABEL[pub.COMMENT_FAILED] == "Đã đăng"


def test_6_repost_cancelled_and_refused_states():
    setup()
    jid = make()
    pub.job_action(jid, "cancel")
    r = pub.repost_job(jid)
    assert r["ok"] and r["mode"] == "new_job"
    assert not pub.repost_job(r["job"]["id"])["ok"]               # bài Sẵn sàng: không có Đăng lại
    # bài lỗi SAU khi đã gửi lệnh đăng: có thể đã lên -> không đăng lại
    setup()
    jid = make()
    db.update_job(jid, status=pub.FAILED, step="FINISH_SENT")
    r = pub.repost_job(jid)
    assert not r["ok"] and "có thể đã lên" in r["message"]


def test_7_ui_buttons():
    html = (Path(pub.__file__).parent / "static" / "index.html").read_text(encoding="utf-8")
    assert 'id="hDelAll"' in html and "data-hdel" in html and "data-hre" in html
    assert "Xóa dòng này khỏi Lịch sử?" in html and "Reel trên Facebook vẫn còn nguyên, KHÔNG bị xóa" in html
    assert "Chỉ xóa dòng hiển thị trong app, không xóa gì trên Facebook" in html
    assert "REPOST_ST = ['CANCELLED','FAILED']" in html
    assert "/api/history/delete-filtered" in html and "/api/history/repost" in html


if __name__ == "__main__":
    n = 0
    try:
        for name, fn in [(k, v) for k, v in list(globals().items()) if k.startswith("test_")]:
            fn()
            print("PASS", name)
            n += 1
        print(f"{n} test PASS")
    finally:
        import shutil
        shutil.rmtree(h.TMP, ignore_errors=True)
