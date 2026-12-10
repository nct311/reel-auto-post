"""Nhiều via: 2 via x 2 Page, đổi token riêng từng via, đăng thử 1 bài mỗi via lên đúng Page, via lỗi chỉ dừng Page
của via đó. Meta + rclone giả lập, không gọi mạng. Chạy: .venv\\Scripts\\python.exe -m tests.test_vias"""
import json
import shutil
import tempfile
import time
from datetime import datetime
from pathlib import Path

from tests.mp4util import fake_mp4
from app import auth, backup
from app import config as cfg
from app import db
from app import meta_client as meta
from app import publisher as pub
from app import rclone_client, report, scheduler

TMP = Path(tempfile.mkdtemp(prefix="rap_via_"))
cfg.PAGES_FILE = TMP / "pages.yaml"
cfg.TOKENS_FILE = TMP / "page_tokens.json"
cfg.APP_SECRET_FILE = TMP / "meta_app_secret.txt"
cfg.APP_SECRET_FILE.write_text("secret_for_test_123456", encoding="utf-8")
auth.VIA_APPS_FILE = TMP / "via_apps.json"   # không đụng config thật
db.DB_PATH = TMP / "app.db"
db._initialized = False
pub.TMP_DIR = TMP / "tmp"
backup.BACKUP_DIR = TMP / "backup"
SETTINGS = {**cfg.DEFAULT_SETTINGS, "meta_app_id": "999", "dry_run": False, "post_id_poll_times": 2,
            "post_id_poll_sec": 0, "first_comment_check_sec": 0}
cfg.load_settings = lambda: dict(SETTINGS)
pub.revalidate = lambda job: {"ok": True, "caption": job["caption"], "comment": job["comment"], "txt_hash": job["txt_hash"]}
pub._sleep = lambda s: None
CLOCK = [datetime(2026, 12, 9, 8, 0, 0, tzinfo=db.VN_TZ)]
pub._now = lambda: CLOCK[0]
FUTURE = int(time.time()) + 85 * 86400

# --- 2 via, mỗi via quản lý 2 Page; via A còn thấy Page C (của via B) nhưng không có CREATE_CONTENT trên Page E ---
VIA_USER = {"short-A": "long-A", "short-B": "long-B", "short-X": "long-X"}
ACC = {
    "long-A": [("111", "Page A1", ["CREATE_CONTENT", "MODERATE"]), ("112", "Page A2", ["CREATE_CONTENT"]),
               ("555", "Page E", ["ANALYZE"])],
    "long-B": [("221", "Page B1", ["CREATE_CONTENT"]), ("222", "Page B2", ["CREATE_CONTENT", "ANALYZE"]),
               ("111", "Page A1", ["CREATE_CONTENT"])],   # via B cũng quản lý A1 -> giữ nguyên cho via A
    "long-X": [("111", "Page A1", ["CREATE_CONTENT"])],
}
SCOPES = {"long-A": list(auth.REQUIRED_SCOPES), "long-B": list(auth.REQUIRED_SCOPES),
          "long-X": ["pages_show_list", "pages_read_engagement"]}
CALLS = []
BAD_TOKENS: set[str] = set()


def ptok(user, pid):
    return f"EAApage-{pid}-{user}-XXXXXXXXXXXX"


def f_exchange(app_id, secret, short, version, timeout):
    return 200, {"access_token": VIA_USER[short], "expires_in": 5184000}


def f_accounts(user, version, timeout):
    return 200, {"data": [{"id": pid, "name": n, "tasks": t, "access_token": ptok(user, pid)} for pid, n, t in ACC[user]]}


def f_debug(tok, app_id, secret, version, timeout):
    if tok in SCOPES:
        return 200, {"data": {"app_id": "999", "type": "USER", "is_valid": True, "expires_at": FUTURE,
                              "data_access_expires_at": FUTURE, "scopes": SCOPES[tok]}}
    pid = tok.split("-")[1]
    return 200, {"data": {"app_id": "999", "type": "PAGE", "profile_id": pid, "is_valid": True, "expires_at": 0,
                          "data_access_expires_at": FUTURE}}


def f_check(page_id, token, version="v27.0", timeout=30):
    CALLS.append(("check", page_id, token))
    if token in BAD_TOKENS:
        reason, msg = meta.token_error_reason({"code": 190, "error_subcode": 460, "message": "password changed"})
        return {"ok": False, "code": "TOKEN_INVALID_190", "reason": reason, "message": msg}
    return {"ok": True, "code": "TOKEN_OK", "message": "ok"}


def f_start(page_id, token, version, timeout):
    CALLS.append(("start", page_id, token))
    return {"video_id": f"9{page_id}", "upload_url": ""}


def f_upload(video_id, token, version, path, timeout, upload_url=""):
    return None


def f_finish(page_id, video_id, token, version, description, timeout, ai_label):
    CALLS.append(("finish", page_id, token))
    return {"success": True}


def f_status(video_id, token, version, timeout):
    return {"post_id": f"7{video_id}", "status": {"video_status": "ready"}}


def f_comment(object_id, token, version, message, timeout):
    CALLS.append(("comment", object_id, token))
    return "c_" + object_id


def f_first(object_id, token, version, timeout):
    return "c_" + object_id


SIZE = [2048]


def f_copy(src, dest_dir, timeout=120):
    (Path(dest_dir) / "clip.mp4").write_bytes(fake_mp4(SIZE[0]))


meta.exchange_long_lived, meta.me_accounts, meta.debug_token = f_exchange, f_accounts, f_debug
meta.check_page_token, meta.reels_start, meta.reels_upload = f_check, f_start, f_upload
meta.reels_finish, meta.video_status, meta.post_comment, meta.first_comment = f_finish, f_status, f_comment, f_first
meta.page_reel_ids, meta.page_stories = (lambda *a, **k: []), (lambda *a, **k: [])  # không gọi mạng thật
rclone_client.copy_file = f_copy

cfg.save_pages([{"drive_folder": f"{i}.{n}", "page_name": n, "page_id": "", "enabled": True, "slots": [1, 2]}
                for i, n in enumerate(["Page A1", "Page A2", "Page B1", "Page B2", "Page E"], 1)],
               deleted=[], deleted_configs={})
db.set_state("first_run_completed", "true")
FOLDER = {p["page_name"]: p["drive_folder"] for p in cfg.load_pages()}


def page(name):
    return next(p for p in cfg.load_pages() if p["page_name"] == name)


_n = [0]


def post_one(name, code):
    _n[0] += 1
    SIZE[0] = 2048 + _n[0]
    r = pub.enqueue(page(name), {"status": "READY", "code": code, "session": 1,
                                 "clip": {"id": f"clip-{name}-{code}", "name": f"{code}_{_n[0]}.mp4", "path": f".done/{code}.mp4",
                                          "size": 2048 + _n[0]},
                                 "caption": {"ok": True, "text": "Cap\nLink mua giảm 20%: https://s.shopee.vn/A"},
                                 "comment": "Link mua giảm 20%: https://s.shopee.vn/A", "doc": {"link_hash": "h"}})
    assert r["ok"], r
    db.set_state("next_real_post_at", "")
    pub.publisher.run_due_once()
    return db.get_job(r["job"]["id"])


def test_1_add_two_vias_each_gets_only_its_pages():
    a = auth.add_via("Nick Lan")
    b = auth.add_via("Nick Hoa")
    for v in (a, b):   # mỗi via 1 app riêng (test giả lập Meta cùng trả app 999)
        assert auth.set_via_app(v["via"]["id"], "999", "secretfortest123456", check=False)["ok"]
    assert a["ok"] and b["ok"] and not auth.add_via("nick  lan")["ok"]  # trùng tên
    ra = auth.exchange_and_import("short-A", a["via"]["id"])
    assert ra["ok"]
    res = {x["page_name"]: x for x in ra["results"]}
    assert res["Page A1"]["ok"] and res["Page A2"]["ok"]
    e = res["Page E"]  # thiếu CREATE_CONTENT: báo rõ tên via + tên Page, không lưu
    assert e["ok"] is False and "Via Nick Lan" in e["message"] and "Page E" in e["message"] and "CREATE_CONTENT" in e["message"]
    rb = auth.exchange_and_import("short-B", b["via"]["id"])
    res = {x["page_name"]: x for x in rb["results"]}
    assert res["Page B1"]["ok"] and res["Page B2"]["ok"]
    assert res["Page A1"]["ok"] is None and "Nick Lan" in res["Page A1"]["message"]  # không ghi đè Page via khác
    toks = cfg.load_tokens()
    assert toks["111"] == ptok("long-A", "111") and toks["112"] == ptok("long-A", "112")  # via A không bị xóa
    assert toks["221"] == ptok("long-B", "221") and toks["222"] == ptok("long-B", "222")
    assert "555" not in toks
    st = {v["name"]: v for v in auth.status()["vias"]}
    assert st["Nick Lan"]["page_count"] == 2 and st["Nick Hoa"]["page_count"] == 2
    assert st["Nick Lan"]["page_token_expiry"] == "Không hết hạn" and st["Nick Lan"]["data_access_until"]
    assert st["Nick Lan"]["user_token_until"]
    for n, v in (("Page A1", "Nick Lan"), ("Page A2", "Nick Lan"), ("Page B1", "Nick Hoa"), ("Page B2", "Nick Hoa")):
        assert auth.page_token_info(page(n))["via_name"] == v
    s = json.dumps(auth.status(), ensure_ascii=False)
    assert "EAApage" not in s and "long-" not in s  # không trả token về giao diện


def test_2_via_missing_scopes_is_rejected():
    x = auth.add_via("Nick Thiếu Quyền")
    auth.set_via_app(x["via"]["id"], "999", "secretfortest123456", check=False)
    r = auth.exchange_and_import("short-X", x["via"]["id"])
    assert not r["ok"] and r["code"] == "MISSING_SCOPES" and "Nick Thiếu Quyền" in r["message"] \
        and "pages_manage_posts" in r["message"] and "pages_manage_engagement" in r["message"]
    assert cfg.load_tokens()["111"] == ptok("long-A", "111")
    auth.delete_via(x["via"]["id"])


def test_3_post_one_reel_per_via_lands_on_right_page():
    CALLS.clear()
    ja = post_one("Page A1", "9.12.1")
    CLOCK[0] = CLOCK[0].replace(minute=30)
    jb = post_one("Page B2", "9.12.1")
    assert ja["status"] == pub.POSTED and jb["status"] == pub.POSTED, (ja, jb)
    starts = [c for c in CALLS if c[0] == "start"]
    assert starts == [("start", "111", ptok("long-A", "111")), ("start", "222", ptok("long-B", "222"))]
    assert not [c for c in CALLS if c[0] == "comment"]  # 10/12/2026: không đăng comment ghim


def test_4_via_token_death_stops_only_that_via():
    CALLS.clear()
    BAD_TOKENS.add(ptok("long-A", "111"))   # via A đổi mật khẩu -> token Page của via A chết
    CLOCK[0] = CLOCK[0].replace(hour=9, minute=0)
    ja = post_one("Page A1", "9.12.2")
    assert ja["status"] == pub.FAILED and "Nick Lan" in ja["error_message"] and "đổi mật khẩu" in ja["error_message"]
    assert pub.page_token_problem(FOLDER["Page A2"]) and "Via Nick Lan" in pub.page_token_problem(FOLDER["Page A2"])
    assert not pub.page_token_problem(FOLDER["Page B1"]) and not pub.page_token_problem(FOLDER["Page B2"])
    CLOCK[0] = CLOCK[0].replace(minute=40)
    ja2 = post_one("Page A2", "9.12.2")
    assert ja2["status"] == pub.FAILED and not [c for c in CALLS if c[0] == "start" and c[1] == "112"]
    CLOCK[0] = CLOCK[0].replace(hour=10, minute=20)
    jb = post_one("Page B1", "9.12.2")
    assert jb["status"] == pub.POSTED  # via B vẫn đăng bình thường
    st = {v["name"]: v for v in auth.status()["vias"]}
    assert st["Nick Lan"]["level"] == "ERROR" and st["Nick Hoa"]["level"] == "OK"
    assert auth.page_token_info(page("Page A2"))["level"] == "ERROR"
    # via A lấy token mới -> hết lỗi, Page của via A chạy lại
    BAD_TOKENS.clear()
    via_a = next(v for v in auth.load_vias() if v["name"] == "Nick Lan")
    assert auth.exchange_and_import("short-A", via_a["id"])["ok"]
    assert not pub.page_token_problem(FOLDER["Page A1"]) and not pub.page_token_problem(FOLDER["Page A2"])
    assert next(v for v in auth.status()["vias"] if v["name"] == "Nick Lan")["level"] == "OK"


def test_5_report_three_numbers_and_retry_list():
    r = report.daily("2026-12-09")
    assert r["posted"] == 3 and r["errors"] == len(r["problems"]) == 2
    assert all(p["kind"] == "job" and p["action"] == "retry" and p["id"] for p in r["problems"])
    # Thử lại 1 buổi trong kế hoạch: bị giữ -> được kiểm lại ngay; lỡ khung giờ -> không đăng bù
    db.insert_plan([{"day": "2026-12-09", "page_folder": FOLDER["Page B2"], "session": 2,
                     "planned_at": "2026-12-09 19:30:00", "status": scheduler.HELD, "note": "HELD_DUPLICATE_CLIP: trùng clip"},
                    {"day": "2026-12-09", "page_folder": FOLDER["Page B1"], "session": 2,
                     "planned_at": "2026-12-09 19:10:00", "status": scheduler.MISSED, "note": "lỡ"}])
    probs = {(p.get("page_folder"), p.get("action")) for p in report.daily("2026-12-09")["problems"] if p["kind"] == "plan"}
    # Lỡ khung giờ (app tắt) không xử lý được -> không tính là Lỗi, không vào danh sách Cần xử lý
    assert (FOLDER["Page B2"], "plan_retry") in probs and FOLDER["Page B1"] not in {f for f, _ in probs}
    assert scheduler.retry_slot("2026-12-09", FOLDER["Page B2"], 2)["ok"]
    assert not scheduler.retry_slot("2026-12-09", FOLDER["Page B1"], 2)["ok"]


def test_6_delete_via_removes_only_its_tokens():
    via_b = next(v for v in auth.load_vias() if v["name"] == "Nick Hoa")
    assert auth.delete_via(via_b["id"])["ok"]
    toks = cfg.load_tokens()
    assert "221" not in toks and "222" not in toks and "111" in toks and "112" in toks


def test_7_ui_four_menus_no_duplicates():
    ui = Path("app/static/index.html").read_text(encoding="utf-8")
    import re
    nav = re.findall(r'<a href="#(\w+)" data-v="\w+"', ui)
    assert nav == ["pages", "queue", "history", "settings"]
    assert 'id="v-logs"' not in ui and 'id="logRows"' not in ui  # Nhật ký đã bỏ
    for once in ('data-logsend title', 'id="btnPostNow"', 'id="btnAuthExchange"', 'id="btnStop"'):
        assert ui.count(once) == 1, once
    assert "Chạy lịch ngay" not in ui and ">Tạo bài<" not in ui and "Lưu cấu hình ngày" not in ui
    assert "st(r.posted,'Đã đăng'" in ui and "st(r.queued,'Đang chờ')" in ui and "st(r.errors,'Lỗi'" in ui
    assert "Đã mô phỏng (DRY_RUN)" not in ui and "'Lỡ khung giờ'" not in ui
    assert "<th>Page</th><th>Via</th><th>Token</th>" in ui
    # nút chính nằm ở đầu màn: Đăng ngay là thẻ đầu tiên của Hàng chờ, Token theo via là thẻ đầu tiên của Cài đặt
    q = ui[ui.index('<section id="v-queue"'):]
    assert q.index('id="btnPostNow"') < q.index('<table')
    st = ui[ui.index('<section id="v-settings"'):]
    assert st.index('id="authCard"') < st.index('class="card"', st.index('id="authCard"') + 10)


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
