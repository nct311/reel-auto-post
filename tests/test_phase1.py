"""Nghiệm thu Phase 1 (FR-04, FR-05, FR-21, FR-22) trên DB + config tạm.
Chạy: .venv\\Scripts\\python.exe -m tests.test_phase1"""
import shutil
import tempfile
from pathlib import Path

from app import config as cfg
from app import db, library, scanner
from app.matcher import match_page

TMP = Path(tempfile.mkdtemp(prefix="rap_test_"))
cfg.PAGES_FILE = TMP / "pages.yaml"
db.DB_PATH = TMP / "app.db"
db._initialized = False

DRIVE_PAGES = [{"drive_folder": "7.Tủ Đồ Có Gu", "page_name": "Tủ Đồ Có Gu"},
               {"drive_folder": "8.Chị Em Phối Đồ", "page_name": "Chị Em Phối Đồ"}]


def clip(i, name, folder="8.Chị Em Phối Đồ"):
    from app.codes import parse_code
    c = parse_code(name)
    return {"drive_id": i, "name": name, "size": 100, "mod_time": "t", "code_key": c.key if c else None,
            "day": c.day if c else None, "month": c.month if c else None, "session": c.session if c else None,
            "code_error": c.error if c else "NO_CODE", "marked_dang": bool(c and c.marked_dang)}


def test_1_sync_pages_no_duplicates_keeps_page_id():
    added, _, _ = scanner.sync_pages(DRIVE_PAGES, full=False)
    assert len(added) == 2
    pages = cfg.load_pages()
    pages[0]["page_id"] = "111"
    cfg.save_pages(pages)
    added, _, _ = scanner.sync_pages(DRIVE_PAGES, full=False)
    assert added == [] and len(cfg.load_pages()) == 2
    assert cfg.load_pages()[0]["page_id"] == "111"


def test_2_delete_not_readded_until_full_scan():
    assert library.delete_pages(["7.Tủ Đồ Có Gu"]) == ["7.Tủ Đồ Có Gu"]
    for _ in range(3):
        scanner.sync_pages(DRIVE_PAGES, full=False)
        assert [p["drive_folder"] for p in cfg.load_pages()] == ["8.Chị Em Phối Đồ"]
    _, restored, _ = scanner.sync_pages(DRIVE_PAGES, full=True)
    assert restored == ["7.Tủ Đồ Có Gu"]
    p = next(p for p in cfg.load_pages() if p["drive_folder"] == "7.Tủ Đồ Có Gu")
    assert p["page_id"] == "111"  # cấu hình cũ được giữ
    assert cfg.load_deleted_pages() == []


def test_3_restore_button():
    library.delete_pages(["7.Tủ Đồ Có Gu"])
    assert library.restore_page("7.Tủ Đồ Có Gu")
    assert any(p["drive_folder"] == "7.Tủ Đồ Có Gu" and p["page_id"] == "111" for p in cfg.load_pages())


def test_4_first_run_empty_db():
    assert db.history_count() == 0 and not db.first_run_completed()
    db.replace_page_clips("8.Chị Em Phối Đồ", [
        clip("A", "2.12.1_hook.mp4"), clip("B", "2.12.2_hook.mp4"),
        clip("C", "( đăng )27.10.1.mp4"), clip("D", "3.12.1_hook.mp4")], True)
    v = library.clip_view()
    assert v["counts"] == {"posted": 0, "unposted": 4, "pending": 0, "wait_link": 4}  # "( đăng )" không tính là đã đăng; chưa có link = Chờ link


def test_5_mark_folder_first_run():
    # tick folder ngày/buổi 2.12.1 + 2.12.2
    r = library.mark_posted(["A", "B"])
    assert r["added"] == 2 and r["src"] == "MANUAL_FIRST_RUN"
    h = db.history_map()["A"]
    assert h["src"] == "MANUAL_FIRST_RUN" and h["post_id"] is None and h["marked_at"]
    v = library.clip_view()
    assert v["counts"] == {"posted": 2, "unposted": 2, "pending": 0, "wait_link": 2}
    again = library.mark_posted(["A"])
    assert again["added"] == 0 and again["skipped"] == 1


def test_6_posted_clip_skipped_in_matching():
    def f(n, i):
        return {"Name": n, "IsDir": False, "ID": i, "ModTime": "t", "Size": 1}
    page = {"drive_folder": "8.Chị Em Phối Đồ", "page_name": "x", "slots": [1, 2]}
    res = match_page(page, 2, 12, [f("2.12.1_hook.mp4", "A"), f("2.12.2_hook.mp4", "B")],
                     lambda code: None, db.posted_ids())
    assert [r["status"] for r in res["rows"]] == ["ALREADY_POSTED", "ALREADY_POSTED"]


def test_7_unmark_only_manual():
    assert library.unmark_posted("A")["ok"]
    assert not db.history_exists("A")
    # bản ghi app đăng thật không bỏ được
    with db._lock:
        conn = db.connect()
        with conn:
            conn.execute("INSERT INTO post_history(drive_file_id, page_folder, file_name, src, post_id) "
                         "VALUES ('Z','8.Chị Em Phối Đồ','z.mp4','POSTED','123_456')")
        conn.close()
    assert not library.unmark_posted("Z")["ok"] and db.history_exists("Z")


def test_8_complete_first_run_persists():
    library.complete_first_run()
    db._initialized = False
    assert db.first_run_completed()
    assert library.mark_posted(["D"])["src"] == "MANUAL"


def test_9_rescan_keeps_history():
    db.replace_page_clips("8.Chị Em Phối Đồ", [clip("B", "2.12.2_hook.mp4"), clip("D", "3.12.1_hook.mp4")], True)
    assert db.history_exists("B") and db.history_exists("D")
    v = library.clip_view()
    assert v["counts"]["posted"] == 2


def test_10_wal_mode():
    conn = db.connect()
    assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    assert conn.execute("PRAGMA synchronous").fetchone()[0] == 2  # FULL
    conn.close()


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
