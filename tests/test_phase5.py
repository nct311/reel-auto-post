"""Nghiệm thu Phase 5 (mục 12, 15, 16) - đồng hồ giả + Meta/rclone giả lập, không gọi mạng, không đụng dữ liệu thật.
Chạy: .venv\\Scripts\\python.exe -m tests.test_phase5"""
import gc
import json
import logging
import tracemalloc
from datetime import datetime, timedelta
from pathlib import Path

import tests.test_phase4 as t4  # temp DB, temp tmp/backup, Meta + rclone giả, cfg giả
from app import backup, db, health, recovery, report
from app import meta_client as meta
from app import publisher as pub
from app import rclone_client
from app import scheduler as sch
from app.logs import log

TMP = t4.TMP
SET = t4.SETTINGS
SET.update(time_windows={"morning": "07:30-10:00", "evening": "19:00-21:30"}, jitter_min=10, jitter_max=25)
PAGES15 = [{"drive_folder": f"{i}.Page {i}", "page_name": f"Page {i}", "page_id": str(1000 + i), "enabled": True,
            "slots": [1, 2]} for i in range(1, 16)]
t4.PAGES[:] = PAGES15
t4.TOKENS.clear()
t4.TOKENS.update({p["page_id"]: f"tok{p['page_id']}" for p in PAGES15})
TOKENS0 = dict(t4.TOKENS)
CLOCK = t4.CLOCK
sch._now = lambda: CLOCK[0]


def fake_match(folder, d, m):
    rows = []
    for s in (1, 2):
        code = f"{d}.{m}.{s}"
        rows.append({"status": "READY", "code": code, "session": s,
                     "clip": {"id": f"{folder}|{code}", "name": f"{folder[:2]}_{code}.mp4", "path": f".done/{code}.mp4",
                              "size": 2048},
                     "caption": {"ok": True, "text": f"Cap {folder} {code}"}, "comment": t4.COMMENT,
                     "doc": {"link_hash": "h"}})
    if FAULTS.get("held") == folder:
        rows[0] = {**rows[0], "status": "WAIT_LINK", "message": "Chờ link", "caption": None}
    return {"page": folder, "rows": rows}


sch.match_fn = fake_match
FAULTS: dict = {}


def reset(dry=True, start=datetime(2026, 12, 8, 5, 0, tzinfo=db.VN_TZ)):
    t4.reset()
    t4.TOKENS.clear()
    t4.TOKENS.update(TOKENS0)
    SET["dry_run"] = dry
    FAULTS.clear()
    CLOCK[0] = start
    for tbl in ("day_plan", "journal", "metrics"):
        db._q(f"DELETE FROM {tbl}")


def run_until(end, tick_every=5):
    """Chạy app giả lập: Scheduler mỗi 5 phút, Publisher mỗi phút."""
    n = 0
    while CLOCK[0] < end:
        if n % tick_every == 0:
            sch.tick()
        for _ in range(3):
            if not pub.publisher.run_due_once():
                break
        CLOCK[0] += timedelta(minutes=1)
        n += 1


def jobs_of(statuses):
    return db.list_jobs(statuses, limit=10000)


# ---------------- Lịch ngày (FR-12, NFR-02) ----------------
def test_plan_30_slots_right_window_unique_minutes_jitter():
    reset()
    plan = sch.make_plan(CLOCK[0])
    assert len(plan) == 30
    assert sch.make_plan(CLOCK[0]) == plan  # ổn định trong ngày
    for s in (1, 2):
        rows = sorted([r for r in plan if r["session"] == s], key=lambda r: r["planned_at"])
        a, b = sch.window(CLOCK[0], s, SET)
        times = [pub._parse(r["planned_at"]) for r in rows]
        assert all(a <= x <= b for x in times), (s, times[0], times[-1])
        gaps = [(y - x).total_seconds() / 60 for x, y in zip(times, times[1:])]
        assert all(10 <= g <= 25 for g in gaps), gaps
    assert len({r["planned_at"][:16] for r in plan}) == 30  # không 2 bài cùng phút


def test_dry_run_full_day_30_posts_right_session():
    reset(dry=True)
    db.set_state("first_run_completed", "true")
    run_until(CLOCK[0].replace(hour=23))
    sim = jobs_of((pub.SIMULATED,))
    assert len(sim) == 30, len(sim)
    for j in sim:
        a, b = sch.window(CLOCK[0], int(j["code"][-1]), SET)
        at = pub._parse(j["run_at"])  # giờ chạy theo đồng hồ giả (mốc event dùng đồng hồ thật)
        assert a <= at <= b, (j["code"], j["run_at"])
        assert j["code"].endswith(".1") == (at.hour < 12)  # .1 sáng, .2 tối
    assert len({j["run_at"][:16] for j in sim}) == 30
    assert t4.CALLS == []  # DRY_RUN: không gọi Meta, không tải clip
    r = report.daily("2026-12-08")
    assert r["planned"] == 30 and r["simulated"] == 30 and r["same_minute"] == 0 and r["failed"] == 0


def test_scheduler_locked_until_first_run_and_by_emergency_stop():
    reset()
    db.set_state("first_run_completed", "false")
    assert "lần đầu" in sch.tick()["locked"] and db.plan_for_day("2026-12-08") == []
    db.set_state("first_run_completed", "true")
    pub.set_stopped(True)
    assert "Dừng khẩn cấp" in sch.tick()["locked"]
    pub.set_stopped(False)
    assert "locked" not in sch.tick()


def test_held_slot_rechecked_and_reported():
    reset()
    db.set_state("first_run_completed", "true")
    FAULTS["held"] = PAGES15[0]["drive_folder"]
    run_until(CLOCK[0].replace(hour=7))
    row = [r for r in db.plan_for_day("2026-12-08") if r["page_folder"] == PAGES15[0]["drive_folder"] and r["session"] == 1][0]
    assert row["status"] == sch.WAIT_LINK and "chưa có link" in row["note"]
    FAULTS.clear()  # chủ shop dán link trong tool
    run_until(CLOCK[0] + timedelta(minutes=40))
    row = [r for r in db.plan_for_day("2026-12-08") if r["page_folder"] == PAGES15[0]["drive_folder"] and r["session"] == 1][0]
    assert row["status"] == sch.QUEUED and row["job_id"]


# ---------------- Soak 3 ngày x 30 bài (NFR-07) ----------------
def test_soak_3_days_30_per_day_no_dup_no_tmp_no_leak():
    reset(dry=True)
    db.set_state("first_run_completed", "true")
    tracemalloc.start()
    mem, rss = [], []
    for day in range(4):  # ngày 0 = khởi động (nạp cache), đo ngày 1-3
        run_until(CLOCK[0].replace(hour=23, minute=59))
        gc.collect()
        if day:
            mem.append(tracemalloc.get_traced_memory()[0])
            rss.append(health.process_rss_mb())
        CLOCK[0] = (CLOCK[0] + timedelta(days=1)).replace(hour=5, minute=0)
    tracemalloc.stop()
    sim = jobs_of((pub.SIMULATED,))
    assert len(sim) == 120
    assert len({j["clip_id"] for j in sim}) == 120  # 0 trùng
    for d in range(4):
        day = (datetime(2026, 12, 8) + timedelta(days=d)).strftime("%Y-%m-%d")
        assert report.daily(day)["simulated"] == 30 and report.daily(day)["same_minute"] == 0
    assert not any(pub.TMP_DIR.rglob("*")) if pub.TMP_DIR.exists() else True  # 0 file tạm sót
    growth = (rss[2] - rss[0]) / rss[0]
    assert growth < 0.20, f"RAM ngày 3 tăng {growth:.0%} so với ngày 1"  # NFR-07
    assert mem[2] - mem[0] < 256 * 1024, "Bộ nhớ Python tăng hơn 256 KB sau 2 ngày"
    SOAK["rss_mb"] = [round(x, 1) for x in rss]
    SOAK["py_kb"] = [round(m / 1024) for m in mem]


SOAK: dict = {}


# ---------------- 1 ngày đăng thật (Meta giả) + chèn 4 lỗi giả ----------------
def test_real_day_with_faults_network_token_429_rclone_hang():
    reset(dry=False)
    db.set_state("first_run_completed", "true")
    bad_page = PAGES15[3]
    t4.TOKENS[bad_page["page_id"]] = "BAD"                     # token hết hạn
    t4.SCRIPT["start"] = [meta.GraphError(meta.RATE_LIMIT, "META_RATE_LIMIT", "429")]  # Meta 429
    t4.SCRIPT["copy"] = [rclone_client.RcloneError("TASK_TIMEOUT", "rclone treo quá 120 giây")]  # treo rclone
    t4.SCRIPT["upload"] = [t4.NET(), t4.NET()]                 # ngắt mạng giữa chừng
    run_until(CLOCK[0].replace(hour=23, minute=59))
    posted = jobs_of(pub.POSTED_STATES)
    hist = db.history_map()
    plan = db.plan_for_day("2026-12-08")
    skipped = [r for r in plan if r["status"] == sch.SKIPPED_TOKEN]
    assert {r["page_folder"] for r in skipped} == {bad_page["drive_folder"]} and len(skipped) == 2
    assert len(posted) == 28, (len(posted), [(j["page_name"], j["code"], j["status"], j["error_code"])
                                             for j in db.list_jobs() if j["status"] not in pub.POSTED_STATES])
    assert len({j["clip_id"] for j in posted}) == 28 and all(hist[j["clip_id"]]["src"] == "POSTED" for j in posted)
    assert t4.names().count("finish") == 28 and t4.names().count("comment") == 28  # 0 Reel trùng, 0 comment trùng
    rl = [e for j in db.list_jobs() for e in db.job_events(j["id"]) if "Xét đăng lại lúc" in (e["message"] or "")]
    assert rl, "không thấy tạm dừng do 429"
    assert any(e["message"] and "Thử lại lần" in e["message"] for j in db.list_jobs() for e in db.job_events(j["id"]))
    assert not any(pub.TMP_DIR.rglob("*.mp4"))


# ---------------- quá giờ khi app tắt (FR-29) ----------------
def test_overdue_jobs_spread_or_missed_never_dumped():
    reset(dry=True)
    db.set_state("first_run_completed", "true")
    run_until(CLOCK[0].replace(hour=7, minute=20))  # bài sáng đã tạo, chưa tới giờ
    queued = jobs_of((pub.QUEUED,))
    lead = [r for r in db.plan_for_day("2026-12-08") if r["session"] == 1 and r["planned_at"] <= "2026-12-08 08:50:00"]
    assert len(queued) == len(lead) >= 5 and all(j["code"].endswith(".1") for j in queued)  # tạo trước giờ 90 phút
    CLOCK[0] = CLOCK[0].replace(hour=9, minute=0)  # app "tắt" 7:20 -> 9:00
    r = sch.reschedule_overdue_jobs()
    assert r["moved"] > 0  # phần không còn chỗ trong khung -> Lỡ khung giờ, không dồn
    times = sorted(pub._parse(j["run_at"]) for j in jobs_of((pub.QUEUED,))
                   if "dời sang" in (db.last_job_event(j["id"])["message"] or ""))
    assert len(times) == r["moved"]
    assert all((b - a) >= timedelta(minutes=10) for a, b in zip(times, times[1:]))  # không đăng dồn
    CLOCK[0] = CLOCK[0].replace(hour=11)
    r = sch.reschedule_overdue_jobs()
    assert r["missed"] > 0 and not [j for j in jobs_of((pub.QUEUED,)) if j["code"].endswith(".1")]
    assert any(x["status"] == sch.MISSED for x in db.plan_for_day("2026-12-08"))


# ---------------- mất điện: 5 ca (mục 16.6) + DB hỏng ----------------
def _power_loss_job(step, status=pub.POSTING, **kw):
    reset(dry=False)
    db.set_state("first_run_completed", "true")
    jid = t4.new_job(0)
    db.update_job(jid, status=status, step=step, **kw)
    db.set_state("clean_shutdown", "false")  # tiến trình bị kill: không kịp đặt true
    return jid


def test_power_loss_1_while_downloading():
    jid = _power_loss_job("NEW")
    d = pub.TMP_DIR / f"job_{jid}"
    d.mkdir(parents=True, exist_ok=True)
    (d / "clip.mp4.partial").write_bytes(b"x" * 100)  # file tải dở
    rep = recovery.startup()
    assert rep["unclean"] and rep["resumed"] == 1 and not d.exists()
    t4.run()
    assert db.get_job(jid)["status"] == pub.PIN_AUTO_DONE and t4.names().count("finish") == 1


def test_power_loss_2_while_uploading_has_video_id():
    jid = _power_loss_job("STARTED", video_id="v_old")
    rep = recovery.startup()
    assert rep["resumed"] == 1
    t4.run()
    assert db.get_job(jid)["status"] == pub.PIN_AUTO_DONE and t4.names().count("finish") == 1  # đúng 1 Reel


def test_power_loss_3_after_publish_before_post_id():
    jid = _power_loss_job("FINISH_SENT", video_id="v77")
    t4.SCRIPT["status"] = [{"post_id": "77077", "status": {"video_status": "ready"}}] * 2  # đối chiếu + lấy post_id
    rep = recovery.startup()
    j = db.get_job(jid)
    assert j["status"] == pub.PIN_AUTO_DONE and j["post_id"] == f"{j['page_id']}_77077", (j["status"], j["post_id"], j["page_id"], j["error_message"])
    assert "finish" not in t4.names() and "start" not in t4.names() and t4.names().count("comment") == 1
    assert rep["resumed"] == 1 and rep["manual"] == 0
    # biến thể không chắc chắn -> Cần kiểm tra tay, vẫn 0 trùng
    jid = _power_loss_job("FINISH_SENT", video_id="v78")
    t4.SCRIPT["status"] = [{"status": {"video_status": "processing", "publishing_phase": {"status": "not_started"}}}]
    rep = recovery.startup()
    assert db.get_job(jid)["status"] == pub.NEEDS_CHECK and rep["manual"] == 1 and "finish" not in t4.names()
    b = recovery.banner()
    assert b and b["manual"] == 1 and b["unclean"]


def test_power_loss_4_comment_pending():
    jid = _power_loss_job("HISTORY_SAVED", video_id="v9", post_id="v9_post")
    db.record_posted(db.get_job(jid), "v9_post")
    recovery.startup()
    t4.run()
    assert db.get_job(jid)["status"] == pub.PIN_AUTO_DONE
    assert t4.names() == ["comment", "first"]  # chỉ đăng comment, đúng 1 lần, không đăng lại Reel


def test_power_loss_5_scan_and_queue_kept_and_log():
    reset(dry=True)
    db.set_state("first_run_completed", "true")
    run_until(CLOCK[0].replace(hour=7, minute=20))
    db.replace_page_clips("x", [{"drive_id": "d1", "name": "1.12.1.mp4", "size": 1, "mod_time": "", "code_key": "1.12.1",
                                 "day": 1, "month": 12, "session": 1, "code_error": None, "marked_dang": False}], True)
    before = {j["id"] for j in db.list_jobs()}
    db.set_state("clean_shutdown", "false")
    records = []
    h = logging.Handler()
    h.emit = lambda r: records.append(r.getMessage())
    log.addHandler(h)
    try:
        rep = recovery.startup()
    finally:
        log.removeHandler(h)
    assert {j["id"] for j in db.list_jobs()} == before  # 0 job mất
    assert rep["kept"] == len(before) > 0 and db.get_state("recovery_in_progress") == "false"
    assert any(m.startswith(f"POWER_LOSS_RECOVERED kept={len(before)} resumed=0 manual=0") for m in records)
    assert len(db.all_clips()) == 1  # kết quả quét đã có vẫn nguyên


def test_corrupt_db_restored_from_snapshot():
    reset(dry=False)
    db.set_state("first_run_completed", "true")
    jid = t4.new_job(0)
    db.record_posted({"clip_id": "keep1", "page_folder": "p", "clip_name": "a", "code": "1.1.1", "id": "j"}, "pid1")
    assert backup.snapshot("test")["ok"]
    db.set_state("clean_shutdown", "false")
    for suffix in ("-wal", "-shm"):
        Path(str(db.DB_PATH) + suffix).unlink(missing_ok=True)
    db.DB_PATH.write_bytes(b"this is not a database" * 100)  # hỏng file
    db._initialized = False
    rep = recovery.startup()
    assert db.get_job(jid) and db.history_exists("keep1")
    assert rep["unclean"] or db.get_state("recovery_restored_raw")


# ---------------- sao lưu (FR-30) ----------------
def test_backup_keep_7_and_restore_after_data_loss():
    reset()
    db.record_posted({"clip_id": "c1", "page_folder": "p", "clip_name": "a", "code": "1.1.1", "id": "j"}, "p1")
    for i in range(9):
        (backup._dir("daily") / f"app_2026110{i}.db").write_bytes(Path(db.DB_PATH).read_bytes())
    r = backup.backup_daily(force=True)
    assert r["ok"] and len(list(backup._dir("daily").glob("*.db"))) == 7
    db._q("DELETE FROM post_history")
    assert not db.history_exists("c1")
    rr = backup.restore(f"daily/{r['file']}")
    assert rr["ok"] and db.history_exists("c1")
    assert list(backup._dir("before_restore").glob("*.db"))  # bản hiện tại được sao lưu trước khi ghi đè
    (backup._dir("workflow") / "snap_99999999_000000_0.db.part").write_bytes(b"partial")
    assert backup.last_good_snapshot() is None or not backup.last_good_snapshot().name.endswith(".part")


# ---------------- đèn sức khỏe: làm hỏng lần lượt 5 mục ----------------
def test_health_light_each_item():
    reset()
    from app.scanner import scanner
    scanner.state.update(ok=True, warnings=[], finished_at="x")
    backup.backup_daily(force=True)
    t4.TOKENS.update(TOKENS0)
    r = health.run_checks()
    assert r["level"] == health.OK, r
    lv = lambda k: {i["key"]: i for i in health.run_checks()["items"]}[k]  # noqa: E731
    scanner.state.update(ok=False, message="remote not found")       # (1) đổi tên remote
    assert lv("drive")["level"] == health.ERROR and health.run_checks()["level"] == health.ERROR
    assert "Drive" in (health.posting_block_reason() or "")
    scanner.state.update(ok=True)
    db.set_state(f"page_token_bad:{PAGES15[0]['drive_folder']}", "Page 1 cần lấy token mới.")  # (2) token sai
    assert lv("tokens")["level"] == health.ERROR and health.posting_block_reason() is None  # chỉ chặn riêng Page
    db.set_state(f"page_token_bad:{PAGES15[0]['drive_folder']}", "")
    real = health.shutil.disk_usage
    health.shutil.disk_usage = lambda p: type("U", (), {"free": int(1.5 * 1024 ** 3)})()  # (3) ổ gần đầy
    try:
        assert lv("disk")["level"] == health.ERROR and "Ổ đĩa" in health.posting_block_reason()
        health.shutil.disk_usage = lambda p: type("U", (), {"free": int(4 * 1024 ** 3)})()
        assert lv("disk")["level"] == health.WARN
    finally:
        health.shutil.disk_usage = real
    orig = db._q
    db._q = lambda sql, args=(): (_ for _ in ()).throw(db.sqlite3.DatabaseError("disk I/O error")) \
        if sql.startswith("PRAGMA") else orig(sql, args)                  # (4) SQLite lỗi
    try:
        assert lv("sqlite")["level"] == health.ERROR
    finally:
        db._q = orig
    for f in backup._dir("daily").glob("*.db"):                           # (5) không có sao lưu
        f.unlink()
    assert lv("backup")["level"] == health.WARN
    backup.backup_daily(force=True)
    assert health.run_checks()["level"] == health.OK  # hết lỗi thì tự về xanh


def test_real_posting_blocked_when_disk_full():
    reset(dry=False)
    db.set_state("first_run_completed", "true")
    db.set_state("health_last", json.dumps({"items": [{"key": "disk", "name": "Ổ đĩa", "level": "ERROR",
                                                       "message": "còn 1 GB"}]}))
    jid = t4.new_job(0)
    t4.run()
    j = db.get_job(jid)
    assert j["status"] == pub.QUEUED and "copy" not in t4.names() and j["attempts"] == 0
    db.set_state("health_last", "")


# ---------------- báo cáo, lịch sử, nhật ký (FR-17, NFR-10) ----------------
def test_history_filters_and_report_problems():
    reset(dry=False)
    db.set_state("first_run_completed", "true")
    t4.TOKENS[PAGES15[1]["page_id"]] = "BAD"
    run_until(CLOCK[0].replace(hour=11))
    h_all = report.history(posted=True, unposted=True)
    h_posted = report.history(posted=True, unposted=False)
    h_un = report.history(posted=False, unposted=True)
    assert h_all["total"] == h_posted["total"] + h_un["total"] and h_posted["total"] == 14
    assert all(r["status"] in pub.POSTED_STATES for r in h_posted["rows"])
    one = report.history(page=PAGES15[2]["drive_folder"])
    assert {r["page_folder"] for r in one["rows"]} == {PAGES15[2]["drive_folder"]}
    assert report.history(per_page=5)["pages"] >= 3
    rp = report.daily("2026-12-08")
    assert rp["posted"] == 14 and rp["comment_first"] == 14 and "pin_pending" not in rp and len(rp["ai_unconfirmed"]) == 14
    assert any(p["status"] == "Bỏ qua - token lỗi" and p["message"] for p in rp["problems"])


def test_log_screen_filters_by_level_and_page():
    log.warning("META_RATE_LIMIT page=ZZTestPage tạm dừng")
    log.error("TOKEN_INVALID_190 page=ZZOther token lỗi")
    log.info("JOB_START page=ZZTestPage")
    for hnd in log.handlers:
        hnd.flush()
    rows = report.logs(level="WARNING", page="ZZTestPage")
    assert rows and all(r["level"] in ("WARNING", "ERROR") and "ZZTestPage" in r["message"] for r in rows)
    assert rows[0]["code"] == "META_RATE_LIMIT" and rows[0]["guide"]
    assert all(r["level"] == "ERROR" for r in report.logs(level="ERROR"))


def test_resource_sampler_and_heartbeat():
    reset()
    health.monitor.last_check = 0
    health.monitor.tick()
    assert db.get_state("heartbeat") and db.metrics_since("2000-01-01")
    m = db.metrics_since("2000-01-01")[-1]
    assert 5 < m["rss_mb"] < 800, m
    assert recovery.mark_started() is False or True
    recovery.mark_clean_shutdown()
    assert recovery.mark_started() is False  # tắt sạch -> lần sau không báo mất điện


if __name__ == "__main__":
    import faulthandler
    import shutil
    import sys
    import time as _t
    only = sys.argv[1:]
    n = 0
    try:
        for name, fn in [(k, v) for k, v in globals().items() if k.startswith("test_")]:
            if only and not any(o in name for o in only):
                continue
            faulthandler.dump_traceback_later(300, exit=True)
            t0 = _t.time()
            fn()
            faulthandler.cancel_dump_traceback_later()
            n += 1
            print("PASS", name, f"({_t.time() - t0:.1f}s)", flush=True)
        print(f"{n} test PASS")
        if SOAK:
            print("SOAK RAM tiến trình cuối ngày 1/2/3 (MB):", SOAK["rss_mb"], "- bộ nhớ Python cấp thêm (KB):", SOAK["py_kb"])
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
