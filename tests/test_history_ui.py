"""Màn Lịch sử / Báo cáo ngày không nhấp nháy: dấu thay đổi, kẹp số trang, không bị loadJobs ghi đè.
Chạy: .venv\\Scripts\\python.exe -m tests.test_history_ui"""
import re
import shutil
import tempfile
from pathlib import Path

from app import config as cfg
from app import db, report

TMP = Path(tempfile.mkdtemp(prefix="rap_hist_"))
cfg.PAGES_FILE = TMP / "pages.yaml"
db.DB_PATH = TMP / "app.db"
db._initialized = False
UI = Path("app/static/index.html").read_text(encoding="utf-8")
DAY = "2026-12-08"


def add_job(i, status="SIMULATED", at="2026-12-08 08:00:00"):
    db._q("INSERT INTO post_jobs (id, page_folder, page_name, code, clip_id, clip_name, clip_path, caption, comment, "
          "status, run_at, dry_run, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
          (f"j{i}", "8.P", "P", "8.12.1", f"c{i}", "x.mp4", "/x", "cap", "cmt", status, at, 1, at, at))


def test_1_stamp_changes_only_when_data_changes():
    s0 = report.stamp(DAY)
    assert report.stamp(DAY) == s0  # không đổi gì -> giao diện không tải lại
    add_job(1)
    s1 = report.stamp(DAY)
    assert s1 != s0
    db._q("UPDATE post_jobs SET status='POSTED', updated_at='2026-12-08 08:05:00' WHERE id='j1'")
    s2 = report.stamp(DAY)
    assert s2 != s1 and report.stamp(DAY) == s2
    assert report.stamp("2026-12-09") != s2  # đổi ngày báo cáo -> dấu khác


def test_2_page_number_is_clamped():
    for i in range(2, 60):
        add_job(i)
    h = report.history(page_no=5)
    assert h["pages"] == 2 and h["page_no"] == 2 and h["rows"]  # không trả "Trang 5/2" rỗng
    h = report.history(page_no=0)
    assert h["page_no"] == 1 and len(h["rows"]) == 50
    h = report.history(page=("không có"), page_no=3)
    assert h["page_no"] == 1 and h["pages"] == 1 and h["rows"] == []


def test_3_ui_no_full_rerender_or_overwrite():
    body = UI[UI.index("async function loadJobs(){"):UI.index("$('#btnStop').onclick")]
    assert "histRows" not in body.replace("bảng Lịch sử", "")  # loadJobs không ghi đè bảng Lịch sử nữa
    hist = UI[UI.index("async function loadHistory(){"):UI.index("let debT = null;")]
    assert "patchRows($('#histRows')" in hist and "innerHTML" not in hist
    assert "j => j.id" in hist  # key ổn định theo mã bài, không theo index
    assert "/api/history/stamp" in UI and "setInterval(() => refreshHistory(false), 5000)" in UI
    assert re.search(r"\.histWrap\{height:\d+px;overflow:auto", UI)   # chiều cao cố định, cuộn riêng
    assert "skeleton($('#histRows'), 6)" in UI and "tr[data-k]" in UI



def test_4_posted_block_only_real_posts_with_post_id():
    from app import publisher as pub
    db._q("DELETE FROM post_jobs")
    def job(i, status, post_id, dry=0, page="8.P", video="555", comment="OK", ai=None):
        db._q("INSERT INTO post_jobs (id, page_folder, page_name, page_id, code, clip_id, clip_name, clip_path, caption, "
              "comment, status, run_at, dry_run, created_at, updated_at, post_id, video_id, comment_status, ai_label_status) "
              "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
              (f"k{i}", page, "P", "111", "8.12.2", f"c{i}", "x.mp4", "/x", "cap", "cmt", status,
               "2026-12-08 19:00:00", dry, "t", f"2026-12-08 19:0{i}:00", post_id, video, comment, ai))
    job(1, pub.PIN_AUTO_DONE, "111_999", ai=pub.AI_CONFIRMED)
    job(2, pub.POSTED, "122128550799487480")                 # post_id trần của bài cũ -> hiện ID đầy đủ
    job(3, pub.COMMENT_FAILED, "111_777", comment="FAILED")
    job(4, pub.POSTING, "111_1")                             # đang đăng -> không hiện
    job(5, pub.FAILED, None)                                 # lỗi -> không hiện
    job(6, pub.POSTED, "video:555")                          # chưa có post_id thật -> không hiện
    job(7, pub.SIMULATED, "111_2", dry=1)                    # DRY_RUN -> không hiện
    job(8, pub.PIN_AUTO_DONE, "111_3", page="9.Q")
    r = report.posted()
    ids = {x["id"]: x for x in r["rows"]}
    assert set(ids) == {"k1", "k2", "k3", "k8"}
    # 10/12/2026: không còn cột comment - mỗi dòng có trạng thái Botcake
    assert all("comment" not in x and x["botcake"]["result"] in ("ok", "fail", "none") for x in ids.values())
    assert ids["k1"]["ai_label"] == "CONFIRMED" and ids["k2"]["post_id"] == "111_122128550799487480"
    assert ids["k2"]["ai_label"] == "UNCONFIRMED"
    assert ids["k1"]["url"] == "https://www.facebook.com/reel/555"
    assert {x["id"] for x in report.posted(page="9.Q")["rows"]} == {"k8"}
    assert report.posted(day="2026-12-09")["rows"] == [] and len(report.posted(day="2026-12-08")["rows"]) == 4
    s1 = report.stamp(DAY)
    db._q("UPDATE post_jobs SET status='PIN_AUTO_DONE', post_id='111_4', updated_at='2026-12-08 20:00:00' WHERE id='k4'")
    assert report.stamp(DAY) != s1 and len(report.posted()["rows"]) == 5  # bài mới đăng xong -> khối tăng 1 dòng


def test_5_log_and_posted_ui_fold():
    # 1 hàng tổng quan (3 số + Cần xử lý) đứng TRÊN mọi màn; khối Bài đăng thành công nằm trong Lịch sử
    assert 'id="okCard"' in UI and UI.index('id="rStats"') < UI.index('id="rLists"') < UI.index('<section id="v-pages"') < UI.index('id="okCard"')
    assert 'data-fold="ok"' in UI and 'data-fold="logs"' not in UI and "tr.classList.toggle('open')" in UI
    assert "loadPosted(), loadHistory()]" in UI  # khối thành công làm mới theo dấu thay đổi
    assert 'target="_blank"' in UI and "data-copy" in UI


def test_6_slim_ui_folds_scroll_colors():
    import re as _re
    folds = _re.findall(r'class="card"[^>]*data-fold="(\w+)"', UI)
    assert len(folds) == 9 and len(set(folds)) == len(folds) and not {"health", "backup"} & set(folds)   # mọi khối đều Thu gọn / Mở rộng
    assert "setFold(card, saved === null ? card.dataset.defaultOpen === '1' : saved === '1')" in UI                         # mặc định thu gọn
    assert ".card[data-fold].closed .fb{display:none}" in UI and ".scroll{max-height:380px;overflow:auto" in UI
    for gone in ('id="sPages"', "Thử lại ở Lịch sử", "Mốc thời gian", "okFold", "LOG_SHORT", "#8A6100", "#FFF4D6\">"):
        assert gone not in UI, gone
    assert "--bg:#F0F2F5" in UI and "--blue:#0866FF" in UI
    classes = set(_re.findall(r'class="(btn-\w+)', UI))
    assert classes <= {"btn-primary", "btn-secondary", "btn-danger"}, classes   # chỉ 3 kiểu nút
    hist_head = UI[UI.index('<tbody id="histRows">') - 300:UI.index('<tbody id="histRows">')]
    assert "<th>Giờ</th><th>Page</th><th>Mã</th><th>Trạng thái</th><th>post_id</th>" in hist_head
    assert "Comment link / Nhãn AI" not in hist_head and "Lỗi + cách xử lý" not in hist_head
    assert 'class="err1"' in UI and ".err1{" in UI and "text-overflow:ellipsis" in UI   # lỗi 1 dòng ngắn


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
