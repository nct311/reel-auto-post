"""Hẹn giờ riêng từng bài + Đăng ngay. Drive / Shopee / Meta giả lập, DRY_RUN, không gọi mạng.
Chạy: .venv\\Scripts\\python.exe -m tests.test_schedule_time"""
import shutil
import tempfile
import urllib.error
from datetime import datetime, timedelta
from pathlib import Path

from tests import seed_clips
from app import config as cfg
from app import db, links, rclone_client, shopee
from app import publisher as pub
from app import scheduler as sch

TMP = Path(tempfile.mkdtemp(prefix="rap_sched_"))
db.DB_PATH = TMP / "app.db"
db._initialized = False
pub.TMP_DIR = TMP / "tmp"
SETTINGS = {**cfg.DEFAULT_SETTINGS, "dry_run": True,
            "time_windows": {"morning": "07:30-10:00", "evening": "19:00-21:30"}}
A = {"drive_folder": "1.Page A", "page_name": "Page A", "page_id": "111", "enabled": True, "slots": [1, 2]}
B = {"drive_folder": "2.Page B", "page_name": "Page B", "page_id": "222", "enabled": True, "slots": [1, 2]}
cfg.load_settings = lambda: dict(SETTINGS)
cfg.load_pages = lambda: [dict(A), dict(B)]
cfg.load_tokens = lambda: {"111": "tok", "222": "tok"}


class NoNet:
    def open(self, req, timeout=0):
        raise urllib.error.URLError("offline")


shopee.opener_factory = NoNet
CLIPS = {A["drive_folder"]: ["9.12.1", "9.12.2"], B["drive_folder"]: ["9.12.1", "9.12.2"]}


def fake_lsjson(path, timeout=0, **k):
    folder = next(f for f in CLIPS if f in path)
    if path.endswith("/.done"):
        return [{"Name": f"{c}_hook.mp4", "IsDir": False, "ID": f"{folder}-{c}", "ModTime": "t",
                 "Size": 1000 + i + (50 if folder == B["drive_folder"] else 0)} for i, c in enumerate(CLIPS[folder])], []
    return [{"Name": ".done", "IsDir": True, "ID": "d"}], []


rclone_client.lsjson = fake_lsjson
clock = [datetime(2026, 12, 9, 6, 0, tzinfo=db.VN_TZ)]
sch._now = lambda: clock[0]
pub._now = lambda: clock[0]
LINK = "Set 1:\nÁo: https://s.shopee.vn/AAA111\nSet 2:\nQuần: https://s.shopee.vn/BBB222"


def seed():   # lưu link cần clip đúng Page + ngày + buổi (12/12/2026)
    for f, codes in CLIPS.items():
        seed_clips(f, {c: f"{f}-{c}" for c in codes})


def plan(folder, sess):
    return next(r for r in db.plan_for_day("2026-12-09") if r["page_folder"] == folder and r["session"] == sess)


def test_1_change_one_post_time_others_keep_theirs():
    db.set_state("first_run_completed", "true")
    sch.make_plan(clock[0])
    before = {(r["page_folder"], r["session"]): r["planned_at"] for r in db.plan_for_day("2026-12-09")}
    assert not sch.set_time(A["drive_folder"], "9.12.1", datetime(2026, 12, 9, 5, 0))["ok"]   # giờ đã qua
    r = sch.set_time(A["drive_folder"], "9.12.1", datetime(2026, 12, 9, 14, 0))
    assert r["ok"], r
    after = {(x["page_folder"], x["session"]): x["planned_at"] for x in db.plan_for_day("2026-12-09")}
    assert after[(A["drive_folder"], 1)] == "2026-12-09 14:00:00"
    for k, v in before.items():
        if k != (A["drive_folder"], 1):
            assert after[k] == v, k                                     # bài khác giữ nguyên giờ
    row = next(x for x in links.list_for_day("2026-12-09")["rows"]
               if x["page_folder"] == A["drive_folder"] and x["code"] == "9.12.1")
    assert row["planned_full"] == "2026-12-09 14:00:00" and row["custom_time"] and row["can_reschedule"]


def test_2_posts_at_new_time_not_old_time_and_not_missed():
    seed()
    assert links.save(A["drive_folder"], "9.12.1", LINK)["ok"]
    clock[0] = datetime(2026, 12, 9, 10, 30, tzinfo=db.VN_TZ)        # đã hết khung sáng 07:30-10:00
    sch.tick()
    p = plan(A["drive_folder"], 1)
    assert p["status"] != sch.MISSED and not p["job_id"]                # chưa tới giờ mới, không bị Lỡ khung
    clock[0] = datetime(2026, 12, 9, 13, 0, tzinfo=db.VN_TZ)
    sch.tick()
    p = plan(A["drive_folder"], 1)
    assert p["status"] == sch.QUEUED and p["job_id"], p
    job = db.get_job(p["job_id"])
    assert job["run_at"] == "2026-12-09 14:00:00"
    assert pub.publisher.run_due_once() is None                          # 13:00 chưa đăng
    clock[0] = datetime(2026, 12, 9, 14, 0, 1, tzinfo=db.VN_TZ)
    assert pub.publisher.run_due_once() == job["id"]
    assert db.get_job(job["id"])["status"] == pub.SIMULATED


def test_3_future_day_custom_time_applied_when_plan_made():
    assert sch.set_time(B["drive_folder"], "10.12.2", datetime(2026, 12, 10, 22, 15))["ok"]
    assert not db.plan_for_day("2026-12-10")                            # chưa lập lịch ngày mai: chỉ lưu giờ riêng
    rows = {(r["page_folder"], r["session"]): r for r in sch.make_plan(datetime(2026, 12, 10, 6, 0, tzinfo=db.VN_TZ))}
    assert rows[(B["drive_folder"], 2)]["planned_at"] == "2026-12-10 22:15:00"
    assert rows[(A["drive_folder"], 2)]["planned_at"][11:13] in ("19", "20", "21")


def test_4_post_now_once_no_duplicate():
    clock[0] = datetime(2026, 12, 9, 15, 0, tzinfo=db.VN_TZ)
    assert not sch.post_now(B["drive_folder"], "9.12.2")["ok"]          # chưa có link
    assert links.save(B["drive_folder"], "9.12.2", LINK)["ok"]
    row = next(x for x in links.list_for_day("2026-12-09")["rows"]
               if x["page_folder"] == B["drive_folder"] and x["code"] == "9.12.2")
    assert row["can_post_now"]
    r = sch.post_now(B["drive_folder"], "9.12.2")
    assert r["ok"], r
    p = plan(B["drive_folder"], 2)
    assert p["status"] == sch.QUEUED and p["job_id"] == r["job_id"]
    assert db.get_job(r["job_id"])["run_at"] == "2026-12-09 15:00:00"   # đăng luôn, không chờ 19:00
    r2 = sch.post_now(B["drive_folder"], "9.12.2")                       # bấm lần 2: cùng bài, không tạo thêm
    assert r2["ok"] and r2["job_id"] == r["job_id"]
    assert pub.publisher.run_due_once() == r["job_id"]
    assert db.get_job(r["job_id"])["status"] == pub.SIMULATED
    r3 = sch.post_now(B["drive_folder"], "9.12.2")
    assert not r3["ok"]                                                  # đã đăng: không đăng trùng
    clock[0] = datetime(2026, 12, 9, 19, 30, tzinfo=db.VN_TZ)
    sch.tick()                                                           # tới giờ cũ: lịch không tạo bài thứ 2
    jobs = [j for j in db.list_jobs() if j["page_folder"] == B["drive_folder"] and j["code"] == "9.12.2"]
    assert len(jobs) == 1
    row = next(x for x in links.list_for_day("2026-12-09")["rows"]
               if x["page_folder"] == B["drive_folder"] and x["code"] == "9.12.2")
    assert not row["can_post_now"] and not row["can_reschedule"]


def test_5_reschedule_and_post_now_on_queued_job():
    clock[0] = datetime(2026, 12, 9, 18, 50, tzinfo=db.VN_TZ)       # trong 90 phút trước giờ tối
    assert links.save(A["drive_folder"], "9.12.2", LINK)["ok"]
    sch.tick()
    p = plan(A["drive_folder"], 2)
    assert p["status"] == sch.QUEUED
    assert sch.set_time(A["drive_folder"], "9.12.2", datetime(2026, 12, 9, 20, 45))["ok"]
    assert db.get_job(p["job_id"])["run_at"] == "2026-12-09 20:45:00"   # bài đã tạo: dời đúng bài đó
    r = sch.post_now(A["drive_folder"], "9.12.2")
    assert r["ok"] and r["job_id"] == p["job_id"]
    assert db.get_job(p["job_id"])["run_at"] == "2026-12-09 18:50:00"
    assert len([j for j in db.list_jobs() if j["page_folder"] == A["drive_folder"] and j["code"] == "9.12.2"]) == 1


def test_7_post_now_before_day_plan_exists_shows_job():
    clock[0] = datetime(2026, 12, 11, 7, 0, tzinfo=db.VN_TZ)
    CLIPS[A["drive_folder"]].append("11.12.1")
    assert not db.plan_for_day("2026-12-11")                             # ngày chưa lập lịch
    seed()
    assert links.save(A["drive_folder"], "11.12.1", LINK)["ok"]
    r = sch.post_now(A["drive_folder"], "11.12.1")
    assert r["ok"], r
    row = next(x for x in links.list_for_day("2026-12-11")["rows"]
               if x["page_folder"] == A["drive_folder"] and x["code"] == "11.12.1")
    assert row["job_status"] == pub.QUEUED and row["status"] == "Đang đăng"
    assert sch.post_now(A["drive_folder"], "11.12.1")["job_id"] == r["job_id"]
    done = [pub.publisher.run_due_once() for _ in range(3)]             # (bài cũ của test trước cũng tới giờ)
    assert r["job_id"] in done
    row = next(x for x in links.list_for_day("2026-12-11")["rows"]
               if x["page_folder"] == A["drive_folder"] and x["code"] == "11.12.1")
    assert row["job_status"] == pub.SIMULATED and not row["can_post_now"] and not row["can_reschedule"]
    assert not sch.post_now(A["drive_folder"], "11.12.1")["ok"]
    rows = {(x["page_folder"], x["session"]): x for x in sch.make_plan(clock[0])}
    sch.tick()                                                            # lịch ngày đó không đăng lại
    assert len([j for j in db.list_jobs() if j["code"] == "11.12.1"]) == 1


def test_6_ui_has_collapse_and_post_now():
    ui = (Path(__file__).resolve().parent.parent / "app" / "static" / "index.html").read_text(encoding="utf-8")
    for x in ('id="lkSavedToggle">Mở rộng', 'id="lkSavedBody" class="hidden"', 'id="lkSavedNow"', "data-lknow",
              'id="atPop"', 'id="atOk">Xác nhận', "lkAtEdit", "data-lkattime", "/api/schedule/time", "/api/schedule/post-now"):
        assert x in ui, x


def test_8_set_table_collapsed_by_default():
    ui = (Path(__file__).resolve().parent.parent / "app" / "static" / "index.html").read_text(encoding="utf-8")
    assert "lkOpen.add(r.page_folder" not in ui                          # lưu link xong không tự mở bảng Set
    assert "data-lkdetail" in ui and "Xem chi tiết" in ui
    assert "<tr class=\"${lkOpen.has(k)?'':'hidden'}\">" in ui          # chỉ hiện khi bấm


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
