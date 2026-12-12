"""SQLite local - an toàn mất điện: WAL + synchronous=FULL (NFR-08, mục 16.3).

Bảng:
  post_history  - PostHistory: khóa = ID file Drive của clip (dedupeKey, FR-14/FR-21)
  drive_clips   - cache metadata clip trong .done (kết quả lsjson gần nhất)
  page_scan     - kết quả quét từng Page (checkpoint quét theo từng folder)
  app_state     - firstRunCompleted và các cờ trạng thái khác
  post_links    - link Shopee chủ shop dán trong tool cho từng Page + mã ngày/buổi (thay file txt trên Drive)
  (cột txt_hash ở các bảng khác giữ tên cũ, nay lưu hash của link + tên sản phẩm)
"""
from __future__ import annotations

import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable

from .config import ROOT

DB_PATH = ROOT / "data" / "app.db"
VN_TZ = timezone(timedelta(hours=7))
_lock = threading.RLock()
_initialized = False

SRC_POSTED = "POSTED"
SRC_MANUAL = "MANUAL"
SRC_FIRST_RUN = "MANUAL_FIRST_RUN"
SRC_AUTO_CUTOFF = "AUTO_CUTOFF_7_12"  # lần chạy đầu: tool tự đánh dấu folder có ngày <= ngày cắt (mặc định 10/12; giữ tên cũ vì đã lưu trong DB)
MANUAL_SOURCES = (SRC_MANUAL, SRC_FIRST_RUN, SRC_AUTO_CUTOFF)  # các nguồn bỏ đánh dấu được (không phải bài app đăng)

SCHEMA = """
DROP TABLE IF EXISTS txt_cache;
CREATE TABLE IF NOT EXISTS post_links (
    page_folder  TEXT NOT NULL,
    code         TEXT NOT NULL,
    url          TEXT NOT NULL,
    product_name TEXT NOT NULL DEFAULT '',
    full_name    TEXT NOT NULL DEFAULT '',
    name_note    TEXT NOT NULL DEFAULT '',
    sets_json    TEXT NOT NULL DEFAULT '',
    manual_caption TEXT NOT NULL DEFAULT '',
    created_at   TEXT NOT NULL,
    updated_at   TEXT NOT NULL,
    PRIMARY KEY (page_folder, code)
);
CREATE TABLE IF NOT EXISTS post_history (
    drive_file_id TEXT PRIMARY KEY,
    page_folder   TEXT NOT NULL,
    file_name     TEXT NOT NULL,
    code          TEXT,
    src           TEXT NOT NULL CHECK (src IN ('POSTED','MANUAL','MANUAL_FIRST_RUN','AUTO_CUTOFF_7_12')),
    post_id       TEXT,
    posted_at     TEXT,
    marked_at     TEXT,
    job_id        TEXT
);
CREATE TABLE IF NOT EXISTS drive_clips (
    drive_id    TEXT PRIMARY KEY,
    page_folder TEXT NOT NULL,
    name        TEXT NOT NULL,
    size        INTEGER NOT NULL DEFAULT 0,
    mod_time    TEXT,
    code_key    TEXT,
    day         INTEGER,
    month       INTEGER,
    session     INTEGER,
    code_error  TEXT,
    marked_dang INTEGER NOT NULL DEFAULT 0,
    scanned_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_clips_page ON drive_clips(page_folder);
CREATE TABLE IF NOT EXISTS page_scan (
    page_folder TEXT PRIMARY KEY,
    scanned_at  TEXT NOT NULL,
    ok          INTEGER NOT NULL,
    has_done    INTEGER NOT NULL DEFAULT 1,
    message     TEXT
);
CREATE TABLE IF NOT EXISTS captions (
    page_folder TEXT NOT NULL,
    code        TEXT NOT NULL,
    day_key     TEXT NOT NULL,
    opening     TEXT NOT NULL,
    caption     TEXT NOT NULL,
    txt_hash    TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    PRIMARY KEY (page_folder, code)
);
CREATE TABLE IF NOT EXISTS comment_watch (
    job_id TEXT PRIMARY KEY, page_folder TEXT NOT NULL, code TEXT NOT NULL, page_id TEXT NOT NULL,
    post_id TEXT NOT NULL, started_at TEXT NOT NULL, until TEXT NOT NULL, status TEXT NOT NULL,
    last_scan TEXT, replied INTEGER NOT NULL DEFAULT 0, messaged INTEGER NOT NULL DEFAULT 0,
    error_code TEXT, error TEXT, error_at TEXT
);
CREATE TABLE IF NOT EXISTS comment_seen (
    comment_id TEXT PRIMARY KEY, job_id TEXT NOT NULL, from_id TEXT, from_name TEXT, created_time TEXT,
    seen_at TEXT NOT NULL, reply_id TEXT, reply_error TEXT, messaged_at TEXT, message_error TEXT
);
CREATE TABLE IF NOT EXISTS botcake_packs (
    page_folder   TEXT NOT NULL,
    code          TEXT NOT NULL,
    clip_id       TEXT,
    status        TEXT NOT NULL,
    draft_hash    TEXT NOT NULL,
    draft_json    TEXT NOT NULL,
    problems      TEXT,
    exported_hash TEXT,
    file_path     TEXT,
    exported_at   TEXT,
    manual_at     TEXT,
    flow_id       TEXT,
    keyword_id    TEXT,
    push_error    TEXT,
    filled_at     TEXT,
    flow_name     TEXT,
    keyword_phrases TEXT,
    push_at       TEXT,
    updated_at    TEXT NOT NULL,
    PRIMARY KEY (page_folder, code)
);
CREATE TABLE IF NOT EXISTS app_state (
    key   TEXT PRIMARY KEY,
    value TEXT
);
CREATE TABLE IF NOT EXISTS post_jobs (
    id              TEXT PRIMARY KEY,
    page_folder     TEXT NOT NULL,
    page_name       TEXT NOT NULL,
    page_id         TEXT,
    code            TEXT NOT NULL,
    session         INTEGER,
    clip_id         TEXT NOT NULL,
    clip_name       TEXT NOT NULL,
    clip_path       TEXT NOT NULL,
    clip_size       INTEGER NOT NULL DEFAULT 0,
    txt_hash        TEXT,
    caption         TEXT NOT NULL,
    comment         TEXT NOT NULL,
    status          TEXT NOT NULL,
    step            TEXT NOT NULL DEFAULT 'NEW',
    run_at          TEXT NOT NULL,
    attempts        INTEGER NOT NULL DEFAULT 0,
    dry_run         INTEGER NOT NULL,
    video_id        TEXT,
    post_id         TEXT,
    comment_id      TEXT,
    comment_status  TEXT,
    ai_label_status TEXT,
    pin_status      TEXT,
    cart_status     TEXT,
    reel_check      TEXT,
    error_code      TEXT,
    error_message   TEXT,
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_jobs_clip ON post_jobs(clip_id);
CREATE INDEX IF NOT EXISTS ix_jobs_status ON post_jobs(status, run_at);
CREATE TABLE IF NOT EXISTS job_events (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id  TEXT NOT NULL,
    at      TEXT NOT NULL,
    status  TEXT NOT NULL,
    step    TEXT,
    message TEXT
);
CREATE INDEX IF NOT EXISTS ix_events_job ON job_events(job_id);
-- Phase 5: kế hoạch ngày (Scheduler), nhật ký luồng append-only (WorkflowJournal), số đo tài nguyên
CREATE TABLE IF NOT EXISTS day_plan (
    day         TEXT NOT NULL,
    page_folder TEXT NOT NULL,
    session     INTEGER NOT NULL,
    planned_at  TEXT NOT NULL,
    status      TEXT NOT NULL,
    job_id      TEXT,
    note        TEXT,
    checked_at  TEXT,
    PRIMARY KEY (day, page_folder, session)
);
CREATE TABLE IF NOT EXISTS slot_times (
    day         TEXT NOT NULL,
    page_folder TEXT NOT NULL,
    session     INTEGER NOT NULL,
    planned_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL,
    PRIMARY KEY (day, page_folder, session)
);
CREATE TABLE IF NOT EXISTS journal (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    flow       TEXT NOT NULL,
    ref        TEXT NOT NULL,
    step       TEXT NOT NULL,
    summary    TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_journal_ref ON journal(flow, ref);
CREATE TABLE IF NOT EXISTS metrics (
    at       TEXT PRIMARY KEY,
    rss_mb   REAL,
    cpu_pct  REAL,
    tmp_files INTEGER
);
"""


def now_iso() -> str:
    return datetime.now(VN_TZ).strftime("%Y-%m-%d %H:%M:%S")


def connect() -> sqlite3.Connection:
    global _initialized
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=FULL")
        if not _initialized:
            conn.executescript(SCHEMA)
            cols = {r[1] for r in conn.execute("PRAGMA table_info(post_jobs)")}
            if "cart_status" not in cols:  # DB tạo trước khi có việc gắn giỏ tay
                conn.execute("ALTER TABLE post_jobs ADD COLUMN cart_status TEXT")
                conn.commit()
            lcols = {r[1] for r in conn.execute("PRAGMA table_info(post_links)")}
            if "sets_json" not in lcols:  # dán nguyên đoạn Set 1/2/3 (09/12/2026)
                conn.execute("ALTER TABLE post_links ADD COLUMN sets_json TEXT NOT NULL DEFAULT ''")
                conn.commit()
            if "caption_url" not in lcols:  # link dài shopee.vn cho caption (11/12/2026)
                conn.execute("ALTER TABLE post_links ADD COLUMN caption_url TEXT NOT NULL DEFAULT ''")
                conn.commit()
            if "manual_caption" not in lcols:  # caption sửa tay trong form Nhập link (09/12/2026)
                conn.execute("ALTER TABLE post_links ADD COLUMN manual_caption TEXT NOT NULL DEFAULT ''")
                conn.commit()
            bcols = {r[1] for r in conn.execute("PRAGMA table_info(botcake_packs)")}
            for c in ("flow_id", "keyword_id", "push_error", "filled_at",  # tự đẩy flow + keyword (10/12/2026)
                      "flow_name", "keyword_phrases", "push_at",
                      "comment_cfg", "comment_cfg_at"):  # trả lời bình luận theo bài (11/12/2026)
                if c not in bcols:
                    conn.execute(f"ALTER TABLE botcake_packs ADD COLUMN {c} TEXT")
                    conn.commit()
            if "reel_check" not in cols:  # kết quả kiểm tra bài vừa đăng là Reel (11/12/2026)
                conn.execute("ALTER TABLE post_jobs ADD COLUMN reel_check TEXT")
                conn.commit()
            if "comment_wait_tries" not in cols:  # số lần chờ Reel sẵn sàng nhận comment (#100/33)
                conn.execute("ALTER TABLE post_jobs ADD COLUMN comment_wait_tries INTEGER NOT NULL DEFAULT 0")
                conn.commit()
            _migrate_history_src(conn)
            _initialized = True
    except BaseException:
        conn.close()  # file DB hỏng: không giữ khóa file (để còn khôi phục được trên Windows)
        raise
    return conn


def _migrate_history_src(conn: sqlite3.Connection) -> None:
    """DB tạo trước khi có nguồn AUTO_CUTOFF_7_12: CHECK cũ không cho ghi nguồn mới -> dựng lại bảng
    post_history trong 1 giao dịch, chép nguyên dữ liệu (SQLite không sửa được CHECK tại chỗ)."""
    row = conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='post_history'").fetchone()
    if not row or SRC_AUTO_CUTOFF in (row[0] or ""):
        return
    new_sql = SCHEMA[SCHEMA.index("CREATE TABLE IF NOT EXISTS post_history"):]
    new_sql = new_sql[:new_sql.index(");") + 2].replace("IF NOT EXISTS post_history", "post_history_new")
    with conn:
        n_old = conn.execute("SELECT COUNT(*) FROM post_history").fetchone()[0]
        conn.execute("DROP TABLE IF EXISTS post_history_new")
        conn.execute(new_sql)
        conn.execute("INSERT INTO post_history_new SELECT drive_file_id, page_folder, file_name, code, src, post_id, "
                     "posted_at, marked_at, job_id FROM post_history")
        n_new = conn.execute("SELECT COUNT(*) FROM post_history_new").fetchone()[0]
        if n_new != n_old:
            raise sqlite3.DatabaseError(f"migrate post_history: {n_old} != {n_new}")
        conn.execute("DROP TABLE post_history")
        conn.execute("ALTER TABLE post_history_new RENAME TO post_history")


def _q(sql: str, args: Iterable[Any] = ()) -> list[sqlite3.Row]:
    with _lock:
        conn = connect()
        try:
            with conn:
                return conn.execute(sql, tuple(args)).fetchall()
        finally:
            conn.close()


# ---------------- app_state ----------------
def get_state(key: str, default: str | None = None) -> str | None:
    rows = _q("SELECT value FROM app_state WHERE key=?", (key,))
    return rows[0]["value"] if rows else default


def set_state(key: str, value: str) -> None:
    _q("INSERT INTO app_state(key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
       (key, value))


def first_run_completed() -> bool:
    return get_state("first_run_completed", "false") == "true"


# ---------------- PostHistory ----------------
def history_exists(drive_file_id: str) -> bool:
    return bool(_q("SELECT 1 FROM post_history WHERE drive_file_id=?", (drive_file_id,)))


def history_count() -> int:
    return _q("SELECT COUNT(*) AS n FROM post_history")[0]["n"]


def history_map() -> dict[str, dict[str, Any]]:
    return {r["drive_file_id"]: dict(r) for r in _q("SELECT * FROM post_history")}


def posted_ids() -> set[str]:
    return {r["drive_file_id"] for r in _q("SELECT drive_file_id FROM post_history")}


def mark_manual(clips: list[dict[str, Any]], src: str) -> tuple[int, int]:
    """Ghi PostHistory nguồn MANUAL / MANUAL_FIRST_RUN / AUTO_CUTOFF_7_12. Trả về (đã ghi, bỏ qua vì đã có)."""
    assert src in MANUAL_SOURCES
    marked_at = now_iso()
    added = skipped = 0
    with _lock:
        conn = connect()
        try:
            with conn:  # 1 giao dịch cho cả lần đánh dấu
                for c in clips:
                    cur = conn.execute(
                        "INSERT OR IGNORE INTO post_history(drive_file_id, page_folder, file_name, code, src, "
                        "post_id, posted_at, marked_at) VALUES (?,?,?,?,?,NULL,NULL,?)",
                        (c["drive_id"], c["page_folder"], c["name"], c.get("code_key"), src, marked_at))
                    if cur.rowcount:
                        added += 1
                    else:
                        skipped += 1
        finally:
            conn.close()
    return added, skipped


def unmark_manual(drive_file_id: str) -> dict[str, Any] | None:
    """Chỉ bỏ bản ghi thủ công; bài app đã đăng thật (POSTED) không bao giờ bị bỏ."""
    with _lock:
        rows = _q("SELECT * FROM post_history WHERE drive_file_id=?", (drive_file_id,))
        if not rows or rows[0]["src"] not in MANUAL_SOURCES:
            return None
        _q(f"DELETE FROM post_history WHERE drive_file_id=? AND src IN ({','.join('?' * len(MANUAL_SOURCES))})",
           (drive_file_id, *MANUAL_SOURCES))
        return dict(rows[0])


# ---------------- cache clip từ lần quét ----------------
def replace_page_clips(page_folder: str, clips: list[dict[str, Any]], has_done: bool) -> None:
    ts = now_iso()
    with _lock:
        conn = connect()
        try:
            with conn:
                conn.execute("DELETE FROM drive_clips WHERE page_folder=?", (page_folder,))
                conn.executemany(
                    "INSERT OR REPLACE INTO drive_clips(drive_id, page_folder, name, size, mod_time, code_key, "
                    "day, month, session, code_error, marked_dang, scanned_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                    [(c["drive_id"], page_folder, c["name"], c["size"], c["mod_time"], c["code_key"], c["day"],
                      c["month"], c["session"], c["code_error"], int(c["marked_dang"]), ts) for c in clips])
                conn.execute("INSERT OR REPLACE INTO page_scan(page_folder, scanned_at, ok, has_done, message) "
                             "VALUES (?,?,1,?,NULL)", (page_folder, ts, int(has_done)))
        finally:
            conn.close()


def page_clip_sig(page_folder: str) -> set[tuple[str, str, int]]:
    """Dấu vết clip của 1 Page (id, tên, size) để biết lần quét có gì đổi không."""
    return {(r["drive_id"], r["name"], int(r["size"] or 0))
            for r in _q("SELECT drive_id, name, size FROM drive_clips WHERE page_folder=?", (page_folder,))}


def page_scan_failed(page_folder: str, message: str) -> None:
    # Giữ nguyên clip đã quét lần trước (NFR-09), chỉ ghi lỗi.
    _q("INSERT INTO page_scan(page_folder, scanned_at, ok, has_done, message) VALUES (?,?,0,1,?) "
       "ON CONFLICT(page_folder) DO UPDATE SET ok=0, message=excluded.message", (page_folder, now_iso(), message))


def all_clips() -> list[dict[str, Any]]:
    return [dict(r) for r in _q("SELECT * FROM drive_clips ORDER BY page_folder, month, day, session, name")]


def has_clip(page_folder: str, code: str) -> bool:
    """Lần quét Drive gần nhất có clip đúng Page + mã ngày.tháng.buổi (mã đọc được) không."""
    return bool(_q("SELECT 1 FROM drive_clips WHERE page_folder=? AND code_key=? "
                   "AND (code_error IS NULL OR code_error='') LIMIT 1", (page_folder, code)))


def clips_by_ids(ids: list[str]) -> list[dict[str, Any]]:
    if not ids:
        return []
    out = []
    for i in range(0, len(ids), 500):
        part = ids[i:i + 500]
        out += [dict(r) for r in _q(f"SELECT * FROM drive_clips WHERE drive_id IN ({','.join('?' * len(part))})",
                                    part)]
    return out


def page_scans() -> dict[str, dict[str, Any]]:
    return {r["page_folder"]: dict(r) for r in _q("SELECT * FROM page_scan")}


# ---------------- caption ----------------
def get_caption(page_folder: str, code: str) -> dict[str, Any] | None:
    rows = _q("SELECT * FROM captions WHERE page_folder=? AND code=?", (page_folder, code))
    return dict(rows[0]) if rows else None


def openings_for_day(day_key: str, exclude_page: str, exclude_code: str) -> set[str]:
    rows = _q("SELECT opening FROM captions WHERE day_key=? AND NOT (page_folder=? AND code=?)",
              (day_key, exclude_page, exclude_code))
    return {r["opening"] for r in rows}


def save_caption(page_folder: str, code: str, day_key: str, opening: str, caption: str, txt_hash: str) -> None:
    _q("INSERT OR REPLACE INTO captions(page_folder, code, day_key, opening, caption, txt_hash, created_at) "
       "VALUES (?,?,?,?,?,?,?)", (page_folder, code, day_key, opening, caption, txt_hash, now_iso()))


# ---------------- gói Botcake ----------------
def get_pack(page_folder: str, code: str) -> dict[str, Any] | None:
    rows = _q("SELECT * FROM botcake_packs WHERE page_folder=? AND code=?", (page_folder, code))
    return dict(rows[0]) if rows else None


def upsert_pack_draft(page_folder: str, code: str, clip_id: str, status: str, draft_hash: str,
                      draft_json: str, problems: str) -> None:
    _q("INSERT INTO botcake_packs(page_folder, code, clip_id, status, draft_hash, draft_json, problems, updated_at) "
       "VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(page_folder, code) DO UPDATE SET clip_id=excluded.clip_id, "
       "status=excluded.status, draft_hash=excluded.draft_hash, draft_json=excluded.draft_json, "
       "problems=excluded.problems, updated_at=excluded.updated_at",
       (page_folder, code, clip_id, status, draft_hash, draft_json, problems, now_iso()))


def set_pack_status(page_folder: str, code: str, status: str, **fields: Any) -> None:
    allowed = {"exported_hash", "file_path", "exported_at", "manual_at", "flow_id", "keyword_id", "push_error",
               "filled_at", "flow_name", "keyword_phrases", "push_at", "comment_cfg", "comment_cfg_at"}
    sets, args = ["status=?", "updated_at=?"], [status, now_iso()]
    for k, v in fields.items():
        if k in allowed:
            sets.append(f"{k}=?")
            args.append(v)
    _q(f"UPDATE botcake_packs SET {', '.join(sets)} WHERE page_folder=? AND code=?", (*args, page_folder, code))


# ---------------- link Shopee nhập trong tool ----------------
def get_link(page_folder: str, code: str) -> dict[str, Any] | None:
    rows = _q("SELECT * FROM post_links WHERE page_folder=? AND code=?", (page_folder, code))
    return dict(rows[0]) if rows else None


def set_link(page_folder: str, code: str, url: str, product_name: str, full_name: str, name_note: str,
             sets_json: str = "", manual_caption: str = "", caption_url: str = "") -> None:
    now = now_iso()
    _q("INSERT INTO post_links(page_folder, code, url, product_name, full_name, name_note, sets_json, manual_caption, "
       "caption_url, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(page_folder, code) DO UPDATE SET "
       "url=excluded.url, product_name=excluded.product_name, full_name=excluded.full_name, "
       "name_note=excluded.name_note, sets_json=excluded.sets_json, manual_caption=excluded.manual_caption, "
       "caption_url=excluded.caption_url, updated_at=excluded.updated_at",
       (page_folder, code, url, product_name, full_name, name_note, sets_json, manual_caption, caption_url, now, now))


def delete_link(page_folder: str, code: str) -> None:
    _q("DELETE FROM post_links WHERE page_folder=? AND code=?", (page_folder, code))


def links_for_codes(codes: Iterable[str]) -> dict[tuple[str, str], dict[str, Any]]:
    codes = list(codes)
    if not codes:
        return {}
    rows = _q(f"SELECT * FROM post_links WHERE code IN ({','.join('?' * len(codes))})", codes)
    return {(r["page_folder"], r["code"]): dict(r) for r in rows}


# ---------------- PostHistory: bài app đăng thật ----------------
def record_posted(job: dict[str, Any], post_id: str) -> None:
    """Ghi khóa chống trùng ngay khi Meta xác nhận Reel (trước cả bước comment)."""
    _q("INSERT INTO post_history(drive_file_id, page_folder, file_name, code, src, post_id, posted_at, job_id) "
       "VALUES (?,?,?,?,'POSTED',?,?,?) ON CONFLICT(drive_file_id) DO UPDATE SET src='POSTED', "
       "post_id=excluded.post_id, posted_at=excluded.posted_at, job_id=excluded.job_id",
       (job["clip_id"], job["page_folder"], job["clip_name"], job["code"], post_id, now_iso(), job["id"]))


# ---------------- PostJob (hàng chờ đăng) + mốc thời gian ----------------
JOB_FIELDS = {"page_id", "status", "step", "run_at", "attempts", "video_id", "post_id", "comment_id",
              "comment_status", "ai_label_status", "pin_status", "cart_status", "error_code", "error_message",
              "caption", "comment", "txt_hash", "dry_run", "comment_wait_tries", "reel_check"}


def insert_job(job: dict[str, Any]) -> None:
    cols = list(job)
    _q(f"INSERT INTO post_jobs({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", [job[c] for c in cols])


def get_job(job_id: str) -> dict[str, Any] | None:
    rows = _q("SELECT * FROM post_jobs WHERE id=?", (job_id,))
    return dict(rows[0]) if rows else None


def update_job(job_id: str, **fields: Any) -> dict[str, Any]:
    bad = set(fields) - JOB_FIELDS
    assert not bad, bad
    sets = [f"{k}=?" for k in fields] + ["updated_at=?"]
    _q(f"UPDATE post_jobs SET {', '.join(sets)} WHERE id=?", (*fields.values(), now_iso(), job_id))
    return get_job(job_id)  # type: ignore[return-value]


def list_jobs(statuses: tuple[str, ...] | None = None, limit: int = 500) -> list[dict[str, Any]]:
    if statuses:
        return [dict(r) for r in _q(f"SELECT * FROM post_jobs WHERE status IN ({','.join('?' * len(statuses))}) "
                                    "ORDER BY run_at, created_at LIMIT ?", (*statuses, limit))]
    return [dict(r) for r in _q("SELECT * FROM post_jobs ORDER BY created_at DESC LIMIT ?", (limit,))]


def jobs_for_clip(clip_id: str) -> list[dict[str, Any]]:
    return [dict(r) for r in _q("SELECT * FROM post_jobs WHERE clip_id=? ORDER BY created_at", (clip_id,))]


def add_event(job_id: str, status: str, step: str | None, message: str = "") -> None:
    _q("INSERT INTO job_events(job_id, at, status, step, message) VALUES (?,?,?,?,?)",
       (job_id, now_iso(), status, step, message))


def job_events(job_id: str) -> list[dict[str, Any]]:
    return [dict(r) for r in _q("SELECT at, status, step, message FROM job_events WHERE job_id=? ORDER BY id",
                                (job_id,))]


def update_job_with_event(job_id: str, status: str, message: str, **fields: Any) -> dict[str, Any]:
    """Chuyển bước = 1 giao dịch: cập nhật job + ghi journal cùng lúc (mục 16.3)."""
    bad = set(fields) - JOB_FIELDS
    assert not bad, bad
    fields["status"] = status
    ts = now_iso()
    with _lock:
        conn = connect()
        try:
            with conn:
                sets = [f"{k}=?" for k in fields] + ["updated_at=?"]
                conn.execute(f"UPDATE post_jobs SET {', '.join(sets)} WHERE id=?", (*fields.values(), ts, job_id))
                step = conn.execute("SELECT step FROM post_jobs WHERE id=?", (job_id,)).fetchone()["step"]
                conn.execute("INSERT INTO job_events(job_id, at, status, step, message) VALUES (?,?,?,?,?)",
                             (job_id, ts, status, step, message))
        finally:
            conn.close()
    return get_job(job_id)  # type: ignore[return-value]


def record_posted_with_job(job: dict[str, Any], post_id: str, message: str, **fields: Any) -> dict[str, Any]:
    """POSTED = post_id vào PostHistory + chuyển bước job trong CÙNG 1 giao dịch (mục 16.2)."""
    ts = now_iso()
    fields.update(post_id=post_id, step="HISTORY_SAVED")
    with _lock:
        conn = connect()
        try:
            with conn:
                conn.execute(
                    "INSERT INTO post_history(drive_file_id, page_folder, file_name, code, src, post_id, posted_at, "
                    "job_id) VALUES (?,?,?,?,'POSTED',?,?,?) ON CONFLICT(drive_file_id) DO UPDATE SET src='POSTED', "
                    "post_id=excluded.post_id, posted_at=excluded.posted_at, job_id=excluded.job_id",
                    (job["clip_id"], job["page_folder"], job["clip_name"], job["code"], post_id, ts, job["id"]))
                sets = [f"{k}=?" for k in fields] + ["updated_at=?"]
                conn.execute(f"UPDATE post_jobs SET {', '.join(sets)} WHERE id=?", (*fields.values(), ts, job["id"]))
                conn.execute("INSERT INTO job_events(job_id, at, status, step, message) VALUES (?,?,?,?,?)",
                             (job["id"], ts, job["status"], "HISTORY_SAVED", message))
        finally:
            conn.close()
    return get_job(job["id"])  # type: ignore[return-value]


# ---------------- WorkflowJournal (append-only) ----------------
def journal(flow: str, ref: str, step: str, summary: str = "") -> None:
    _q("INSERT INTO journal(flow, ref, step, summary, created_at) VALUES (?,?,?,?,?)",
       (flow, ref, step, summary[:500], now_iso()))


def last_journal(flow: str, ref: str) -> dict[str, Any] | None:
    rows = _q("SELECT * FROM journal WHERE flow=? AND ref=? ORDER BY id DESC LIMIT 1", (flow, ref))
    return dict(rows[0]) if rows else None


def last_job_event(job_id: str) -> dict[str, Any] | None:
    rows = _q("SELECT * FROM job_events WHERE job_id=? ORDER BY id DESC LIMIT 1", (job_id,))
    return dict(rows[0]) if rows else None


# ---------------- kế hoạch ngày ----------------
def plan_for_day(day: str) -> list[dict[str, Any]]:
    return [dict(r) for r in _q("SELECT * FROM day_plan WHERE day=? ORDER BY planned_at", (day,))]


def insert_plan(rows: list[dict[str, Any]]) -> None:
    with _lock:
        conn = connect()
        try:
            with conn:
                conn.executemany("INSERT OR IGNORE INTO day_plan(day, page_folder, session, planned_at, status, note) "
                                 "VALUES (:day,:page_folder,:session,:planned_at,:status,:note)", rows)
        finally:
            conn.close()


def slot_times_for_day(day: str) -> dict[tuple[str, int], str]:
    """Giờ hẹn riêng chủ shop đặt cho từng bài (Page x buổi) của 1 ngày."""
    return {(r["page_folder"], r["session"]): r["planned_at"]
            for r in _q("SELECT * FROM slot_times WHERE day=?", (day,))}


def set_slot_time(day: str, page_folder: str, session: int, planned_at: str) -> None:
    _q("INSERT OR REPLACE INTO slot_times(day, page_folder, session, planned_at, updated_at) VALUES (?,?,?,?,?)",
       (day, page_folder, session, planned_at, now_iso()))


def update_plan(day: str, page_folder: str, session: int, **fields: Any) -> None:
    allowed = {"planned_at", "status", "job_id", "note", "checked_at"}
    assert not set(fields) - allowed
    sets = [f"{k}=?" for k in fields]
    _q(f"UPDATE day_plan SET {', '.join(sets)} WHERE day=? AND page_folder=? AND session=?",
       (*fields.values(), day, page_folder, session))


# ---------------- số đo tài nguyên ----------------
def add_metric(rss_mb: float, cpu_pct: float, tmp_files: int) -> None:
    _q("INSERT OR REPLACE INTO metrics(at, rss_mb, cpu_pct, tmp_files) VALUES (?,?,?,?)",
       (now_iso(), rss_mb, cpu_pct, tmp_files))


def metrics_since(since: str) -> list[dict[str, Any]]:
    return [dict(r) for r in _q("SELECT * FROM metrics WHERE at>=? ORDER BY at", (since,))]


def jobs_between(start: str, end: str) -> list[dict[str, Any]]:
    return [dict(r) for r in _q("SELECT * FROM post_jobs WHERE run_at>=? AND run_at<? ORDER BY run_at",
                                (start, end))]


def posted_job_for(page_folder: str, code: str) -> dict[str, Any] | None:
    """Bài đã đăng THẬT (có post_id thật, không phải video:...) của Page + mã đó, mới nhất."""
    rows = _q("SELECT * FROM post_jobs WHERE page_folder=? AND code=? AND dry_run=0 AND post_id IS NOT NULL "
              "AND post_id NOT LIKE 'video:%' ORDER BY created_at DESC LIMIT 1", (page_folder, code))
    return dict(rows[0]) if rows else None
