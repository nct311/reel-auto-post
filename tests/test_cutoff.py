"""Lần chạy đầu: tự đánh dấu Đã đăng theo ngày cắt 7/12 (nguồn AUTO_CUTOFF_7_12), trên DB + config tạm.
Chạy: .venv\\Scripts\\python.exe -m tests.test_cutoff"""
import shutil
import sqlite3
import tempfile
from datetime import date
from pathlib import Path

from app import config as cfg
from app import db, library, scanner

TMP = Path(tempfile.mkdtemp(prefix="rap_cut_"))
cfg.PAGES_FILE = TMP / "pages.yaml"
db.DB_PATH = TMP / "app.db"
db._initialized = False
_real_settings = cfg.load_settings
cfg.load_settings = lambda: {**_real_settings(), "first_run_cutoff": "2026-12-07"}

PAGE = "8.Chị Em Phối Đồ"
OTHER = "7.Tủ Đồ Có Gu"


def clip(i, name):
    from app.codes import parse_code
    c = parse_code(name)
    return {"drive_id": i, "name": name, "size": 100, "mod_time": "t", "code_key": c.key if c else None,
            "day": c.day if c else None, "month": c.month if c else None, "session": c.session if c else None,
            "code_error": c.error if c else "NO_CODE", "marked_dang": bool(c and c.marked_dang)}


def src(i):
    h = db.history_map().get(i)
    return h["src"] if h else None


def test_1_migrates_old_history_table_keeping_rows():
    old = TMP / "old.db"
    con = sqlite3.connect(old)
    con.execute("CREATE TABLE post_history (drive_file_id TEXT PRIMARY KEY, page_folder TEXT NOT NULL, "
                "file_name TEXT NOT NULL, code TEXT, src TEXT NOT NULL CHECK (src IN ('POSTED','MANUAL',"
                "'MANUAL_FIRST_RUN')), post_id TEXT, posted_at TEXT, marked_at TEXT, job_id TEXT)")
    con.execute("INSERT INTO post_history VALUES ('X', 'p', 'x.mp4', '1.12.1', 'POSTED', 'pid', 't', NULL, 'j')")
    con.commit()
    con.close()
    db.DB_PATH, db._initialized = old, False
    db.mark_manual([{"drive_id": "Y", "page_folder": "p", "name": "y.mp4", "code_key": "2.12.1"}],
                   db.SRC_AUTO_CUTOFF)  # CHECK cũ sẽ chặn nếu chưa migrate
    h = db.history_map()
    assert h["X"]["src"] == "POSTED" and h["X"]["post_id"] == "pid" and h["Y"]["src"] == "AUTO_CUTOFF_7_12"
    db.DB_PATH, db._initialized = TMP / "app.db", False


def test_2_auto_marks_only_folders_on_or_before_cutoff():
    scanner.sync_pages([{"drive_folder": PAGE, "page_name": "Chị Em Phối Đồ"},
                        {"drive_folder": OTHER, "page_name": "Tủ Đồ Có Gu"}], full=False)
    assert not db.first_run_completed() and db.history_count() == 0
    db.replace_page_clips(PAGE, [
        clip("A", "2.12.1_hook.mp4"), clip("B", "7.12.2.mp4"), clip("B2", "07.12.2cepđ.mp4"),
        clip("C", "8.12.1.mp4"), clip("D", "15.12.2.mp4"), clip("E", "( đăng )27.10.1.mp4"),
        clip("F", "25.10.mp4"),          # mã thiếu buổi nhưng đọc được ngày 25/10 -> vẫn <= ngày cắt
        clip("G", "Downloads_hook_3.mp4"),  # không có mã -> không đoán
    ], True)
    db.replace_page_clips(OTHER, [clip("H", "6.12.1.mp4"), clip("I", "9.12.1.mp4")], True)
    r = library.auto_mark_cutoff()
    assert r["added"] == 6, r
    for i in ("A", "B", "B2", "E", "F", "H"):
        assert src(i) == "AUTO_CUTOFF_7_12", i
    for i in ("C", "D", "G", "I"):
        assert src(i) is None, i  # từ 8/12 trở đi giữ Chưa đăng
    h = db.history_map()["B"]
    assert h["post_id"] is None and h["marked_at"]
    assert library.auto_mark_cutoff()["added"] == 0  # gọi lại không ghi trùng


def test_3_first_run_view_lists_auto_marked_folders():
    v = library.clip_view()
    c = v["cutoff"]
    assert c["label"] == "7/12" and c["total"] == 6 and not v["first_run_completed"]
    labels = {(f["page"], f["label"]) for f in c["folders"]}
    assert (PAGE, "7.12.2 · Tối") in labels and (OTHER, "6.12.1 · Sáng") in labels
    assert not any("8.12" in f["label"] for f in c["folders"])
    item = next(x for p in v["pages"] for f in p["folders"] for x in f["clips"] if x["id"] == "B")
    assert item["posted"] and item["src"] == "AUTO_CUTOFF_7_12"


def test_4_unmark_folder_is_remembered_and_not_reticked():
    r = library.unmark_many(["B", "B2"])  # nút "Bỏ đánh dấu" của folder 7.12.2
    assert r["ok"] and r["count"] == 2
    assert src("B") is None and src("B2") is None
    assert library.auto_mark_cutoff()["added"] == 0  # quét lại không tự tick lại
    assert src("B") is None
    assert library.clip_view()["cutoff"]["excluded"] == 2
    # chủ shop đổi ý, tick tay lại vẫn được
    assert library.mark_posted(["B"])["src"] == "MANUAL_FIRST_RUN"


def test_5_real_posted_cannot_be_unmarked():
    db._q("INSERT INTO post_history(drive_file_id, page_folder, file_name, code, src, post_id, posted_at) "
          "VALUES ('Z', ?, 'z.mp4', '1.12.1', 'POSTED', 'p1', 't')", (PAGE,))
    r = library.unmark_many(["Z", "A"])
    assert r["ok"] and r["count"] == 1 and src("Z") == "POSTED" and src("A") is None
    assert not library.unmark_many(["Z"])["ok"]


def test_6_after_complete_no_more_auto_marking():
    library.complete_first_run()
    db.replace_page_clips(OTHER, [clip("H", "6.12.1.mp4"), clip("I", "9.12.1.mp4"), clip("J", "5.12.2.mp4")], True)
    assert library.auto_mark_cutoff()["added"] == 0
    assert src("J") is None and src("H") == "AUTO_CUTOFF_7_12"
    assert library.clip_view()["first_run_completed"]


def test_7_year_inference():
    cut = date(2026, 12, 7)
    assert library.clip_date(7, 12, cut) == date(2026, 12, 7)
    assert library.clip_date(8, 12, cut) > cut
    assert library.clip_date(27, 10, cut) <= cut
    assert library.clip_date(31, 11, cut) is None  # ngày không có thật
    jan = date(2027, 1, 15)
    assert library.clip_date(20, 12, jan) == date(2026, 12, 20)  # folder 20.12 trước ngày cắt 15/1 năm sau


def test_8_scan_hook_and_startup_hook_present():
    src_scan = Path("app/scanner.py").read_text(encoding="utf-8")
    src_main = Path("app/main.py").read_text(encoding="utf-8")
    assert "_auto_cutoff()" in src_scan and "library.auto_mark_cutoff()" in src_main


def test_9_default_cutoff_is_10_12():
    """Bản phát hành: máy mới mở lần đầu -> folder <= 10.12 tự Đã đăng, từ 11.12 vẫn Chưa đăng."""
    assert cfg.DEFAULT_SETTINGS["first_run_cutoff"] == "2026-12-10"
    cfg.load_settings = _real_settings
    try:
        db.set_state("first_run_completed", "false")
        PG = "9.Page Mới"
        Path(cfg.PAGES_FILE).write_text(
            Path(cfg.PAGES_FILE).read_text(encoding="utf-8").replace("pages:", f"pages:\n- drive_folder: {PG}\n  page_name: Page Mới\n  enabled: true", 1),
            encoding="utf-8")
        assert PG in {p["drive_folder"] for p in cfg.load_pages()}
        db.replace_page_clips(PG, [clip("N1", "9.12.3.mp4"), clip("N2", "10.12.1.mp4"), clip("N3", "10.12.2_hook.mp4"),
                                   clip("N4", "11.12.1.mp4"), clip("N5", "12.12.2.mp4")], True)
        assert library.cutoff_date() == date(2026, 12, 10)
        library.auto_mark_cutoff()
        assert [src(i) for i in ("N1", "N2", "N3")] == ["AUTO_CUTOFF_7_12"] * 3
        assert src("N4") is None and src("N5") is None
        v = library.clip_view()
        assert v["cutoff"]["label"] == "10/12"
        items = {c["id"]: c for g in v["pages"] for f in g["folders"] for c in f["clips"]}
        assert all(items[i]["before_cutoff"] for i in ("N1", "N2", "N3"))   # giao diện tick sẵn
        assert not items["N4"]["before_cutoff"] and not items["N5"]["before_cutoff"]
        library.unmark_many(["N2"])                                          # chủ shop bỏ tick 10.12.1
        items = {c["id"]: c for g in library.clip_view()["pages"] for f in g["folders"] for c in f["clips"]}
        assert items["N2"]["cut_excluded"] and not items["N2"]["posted"] and not items["N1"]["cut_excluded"]
        html = Path("app/static/index.html").read_text(encoding="utf-8")
        assert "before_cutoff" in html and "data-cutids" in html and "isCutPosted" in html
    finally:
        cfg.load_settings = lambda: {**_real_settings(), "first_run_cutoff": "2026-12-07"}


def test_10_cannot_complete_before_first_scan():
    """Bấm Hoàn tất khi Drive chưa quét xong -> bị chặn (tool chưa kịp tick sẵn folder đến ngày cắt)."""
    from fastapi import HTTPException
    from app import main
    db.set_state("first_run_completed", "false")
    saved = dict(main.scanner.state)
    try:
        for st in ({"running": True, "ok": None}, {"running": False, "ok": None}, {"running": True, "ok": True}):
            main.scanner.state.update(st)
            try:
                main.first_run_complete()
                raise AssertionError("phải chặn Hoàn tất khi " + str(st))
            except HTTPException as e:
                assert e.status_code == 409
            assert not db.first_run_completed()
        main.scanner.state.update(running=False, ok=True)
        assert main.first_run_complete()["ok"] and db.first_run_completed()
    finally:
        main.scanner.state.clear()
        main.scanner.state.update(saved)



def test_11_completed_with_old_cutoff_catches_up_once():
    """Máy thật 10/12: đã Hoàn tất lần đầu khi ngày cắt còn 7/12 -> 8.12-10.12 vẫn Chưa đăng.
    Lên bản mới (ngày cắt 10/12): tự bù 1 lần mọi clip <= 10.12; không đụng clip đã bỏ tick, bài đang đăng, từ 11.12."""
    cfg.load_settings = lambda: {**_real_settings(), "first_run_cutoff": "2026-12-07"}
    db.set_state("first_run_completed", "false")
    PG = "10.Page Cũ"
    Path(cfg.PAGES_FILE).write_text(
        Path(cfg.PAGES_FILE).read_text(encoding="utf-8").replace("pages:", f"pages:\n- drive_folder: {PG}\n  page_name: Page Cũ\n  enabled: true", 1),
        encoding="utf-8")
    db.replace_page_clips(PG, [clip("O1", "6.12.1.mp4"), clip("O2", "8.12.1.mp4"), clip("O3", "9.12.2.mp4"),
                               clip("O4", "10.12.1.mp4"), clip("O5", "10.12.2.mp4"), clip("O6", "11.12.1.mp4"),
                               clip("O7", "9.12.1.mp4")], True)
    library.auto_mark_cutoff()
    library.complete_first_run()                                   # hoàn tất với ngày cắt cũ 7/12
    assert src("O1") == "AUTO_CUTOFF_7_12" and src("O2") is None
    library.unmark_many(["O1"])                                    # chủ shop bỏ tick sau đó
    db.mark_manual([dict(db.all_clips_map()["O7"]) if hasattr(db, "all_clips_map") else
                    next(c for c in db.all_clips() if c["drive_id"] == "O7")], db.SRC_MANUAL)
    library.unmark_many(["O7"])                                    # bỏ tick 1 clip đánh dấu tay
    db._q("INSERT INTO post_jobs (id, page_folder, page_name, code, clip_id, clip_name, clip_path, caption, comment, "
          "status, step, run_at, dry_run, created_at, updated_at) VALUES ('jq','10.Page Cũ','Page Cũ','10.12.2','O5',"
          "'10.12.2.mp4','/x','c','','QUEUED','NEW','2026-12-10 20:00:00',0,'t','t')")
    try:
        cfg.load_settings = _real_settings                         # cập nhật lên bản có ngày cắt 10/12
        r = library.auto_mark_cutoff()
        assert [src(i) for i in ("O2", "O3", "O4")] == ["AUTO_CUTOFF_7_12"] * 3, r
        assert src("O1") is None and src("O7") is None             # đã bỏ tick -> không tự tick lại
        assert src("O5") is None                                   # đang trong Hàng chờ -> không đụng
        assert src("O6") is None                                   # 11.12 vẫn Chưa đăng
        library.cutoff_scan_done()                                 # quét Drive trọn vẹn xong -> chỉ bù 1 lần
        db._q("DELETE FROM post_history WHERE drive_file_id='O2'")
        assert library.auto_mark_cutoff()["added"] == 0 and src("O2") is None
        assert "library.cutoff_scan_done()" in Path("app/scanner.py").read_text(encoding="utf-8")
    finally:
        db._q("DELETE FROM post_jobs WHERE id='jq'")
        cfg.load_settings = lambda: {**_real_settings(), "first_run_cutoff": "2026-12-07"}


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
