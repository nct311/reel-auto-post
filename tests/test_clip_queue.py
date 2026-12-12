"""Clip trên Drive: clip chưa đăng tách rõ Chờ link / Chờ đăng (đã lưu link) / Đang đăng / Lỗi (11/12/2026).
Lưu link xong là clip chuyển Chờ đăng ngay - không cần quét lại Drive. DB + config tạm, không gọi mạng.
Chạy: .venv\\Scripts\\python.exe -m tests.test_clip_queue"""
import shutil
import tempfile
from pathlib import Path

from app import config as cfg
from app import db, library

TMP = Path(tempfile.mkdtemp(prefix="rap_cq_"))
db.DB_PATH = TMP / "app.db"
db._initialized = False
PAGE = "1.Nàng mặc đẹp"
cfg.load_pages = lambda: [{"drive_folder": PAGE, "page_name": "Nàng mặc đẹp", "page_id": "1", "enabled": True}]


def clip(i, code):
    d, m, s = (int(x) for x in code.split("."))
    return {"drive_id": i, "name": f"{code}_hook.mp4", "size": 100, "mod_time": "t", "code_key": code,
            "day": d, "month": m, "session": s, "code_error": None, "marked_dang": False}


def items():
    v = library.clip_view()
    return {c["code"]: c for g in v["pages"] for f in g["folders"] for c in f["clips"]}, v["counts"]


def job(jid, clip_id, code, status, run_at="2026-12-12 09:40:00", **kw):
    j = {"id": jid, "page_folder": PAGE, "page_name": "Nàng mặc đẹp", "page_id": "1", "code": code, "session": 1,
         "clip_id": clip_id, "clip_name": f"{code}_hook.mp4", "clip_path": "x", "clip_size": 1, "txt_hash": "",
         "caption": "", "comment": "", "status": status, "step": "NEW", "run_at": run_at, "attempts": 0,
         "dry_run": 0, "video_id": None, "post_id": None, "created_at": db.now_iso(), "updated_at": db.now_iso()}
    db.insert_job(j)
    if kw:
        db.update_job(jid, **kw)


def test_1_link_saved_turns_clip_into_cho_dang_immediately():
    db.replace_page_clips(PAGE, [clip("c1", "12.12.1"), clip("c2", "11.12.1"), clip("c3", "11.12.2")], True)
    it, n = items()
    assert {k: v["queue"] for k, v in it.items()} == {"12.12.1": "WAIT_LINK", "11.12.1": "WAIT_LINK", "11.12.2": "WAIT_LINK"}
    assert it["12.12.1"]["queue_label"] == "Chờ link" and it["12.12.1"]["page"] == PAGE
    assert n["wait_link"] == 3 and n["pending"] == 0
    db.set_link(PAGE, "12.12.1", "https://s.shopee.vn/A", "Áo", "Áo", "", "", "")    # = bấm Lưu link
    it, n = items()                                                                  # không quét lại Drive
    assert it["12.12.1"]["queue"] == "PENDING" and it["12.12.1"]["queue_label"] == "Chờ đăng"
    assert it["11.12.1"]["queue"] == "WAIT_LINK" and n["pending"] == 1 and n["wait_link"] == 2
    # giờ hẹn của buổi (giờ hẹn riêng / kế hoạch ngày) hiện kèm
    db._q("INSERT INTO slot_times(day, page_folder, session, planned_at, updated_at) VALUES (?,?,?,?,?)",
          ("2026-12-12", PAGE, 1, "2026-12-12 09:48:00", db.now_iso()))
    it, _ = items()
    assert it["12.12.1"]["queue_at"] == "2026-12-12 09:48:00"


def test_2_job_states_override_link_state():
    job("j1", "c2", "11.12.1", "QUEUED", run_at="2026-12-11 20:05:00")
    job("j2", "c3", "11.12.2", "POSTING")
    it, _ = items()
    assert it["11.12.1"]["queue"] == "PENDING" and it["11.12.1"]["queue_at"] == "2026-12-11 20:05:00"
    assert it["11.12.2"]["queue"] == "POSTING" and it["11.12.2"]["queue_label"] == "Đang đăng"
    db.update_job("j2", status="FAILED", error_message="Không đăng: clip không có hình")
    it, _ = items()
    assert it["11.12.2"]["queue"] == "ERROR" and "không có hình" in it["11.12.2"]["queue_note"]
    db.update_job("j1", status="CANCELLED")                          # hủy bài -> về trạng thái theo link
    it, _ = items()
    assert it["11.12.1"]["queue"] == "WAIT_LINK"


def test_3_ui_shows_status_and_refreshes_after_save():
    h = Path("app/static/index.html").read_text(encoding="utf-8")
    assert "function clipQueue" in h and ": clipQueue(x)}" in h and "data-addlink" in h
    save = h[h.index("toast('Đã lưu link')"):h.index("toast('Đã lưu link')") + 300]
    assert "loadPages()" in save                                     # lưu link xong vẽ lại Clip trên Drive ngay
    assert '<span class="badge b-green">Chưa đăng</span>' not in h


def test_4_no_clip_no_link_saved():
    """Page chưa có video đúng ngày/buổi -> báo rõ, không lưu (12/12/2026). Có clip -> lưu bình thường."""
    from app import links, shopee

    class NoNet:
        def open(self, req, timeout=0):
            import urllib.error
            raise urllib.error.URLError("offline")
    shopee.opener_factory = NoNet
    text = "Set 1:\nÁo: https://s.shopee.vn/X1"
    r = links.save(PAGE, "12.12.2", text)                     # Page có clip 12.12.1 nhưng KHÔNG có 12.12.2
    assert not r["ok"] and r["no_clip"] and links.NO_CLIP in r["message"]
    assert not db.get_link(PAGE, "12.12.2")
    assert not links.draft(PAGE, "12.12.2", text)["ok"]
    rows = {x["code"]: x for x in links.list_for_day("2026-12-12")["rows"]}
    assert rows["12.12.1"]["has_clip"] is True and rows["12.12.2"]["has_clip"] is False
    assert links.save(PAGE, "11.12.1", text)["ok"]            # đúng Page đã có clip -> lưu bình thường
    h = Path("app/static/index.html").read_text(encoding="utf-8")
    assert "Page này chưa có video cho ngày/buổi đã chọn, không lưu được link" in h and "function lkClipCheck" in h
    assert "$('#lkSave').disabled = none" in h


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
