"""BackupService (FR-30, FR-32, mục 16.3).

- Sao lưu ngày: 1 bản/ngày vào backup/daily/, giữ 7 bản gần nhất.
- Snapshot luồng: trước/sau mỗi job đăng thật và mỗi 15 phút khi có job đang chạy, vào backup/workflow/, giữ 10 bản.
- Mọi bản sao ghi ra file .part trước, kiểm tra toàn vẹn (PRAGMA integrity_check) xong mới đổi tên nguyên tử.
  File .part / bản không qua kiểm tra không bao giờ được tính là bản tốt.
- Khôi phục: sao lưu bản hiện tại trước, rồi chép bản chọn vào DB đang dùng bằng cơ chế backup của SQLite.
"""
from __future__ import annotations

import os
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any

from . import config as cfg
from . import db
from .logs import log

BACKUP_DIR = cfg.ROOT / "backup"
KEEP_DAILY = 7
KEEP_SNAPSHOTS = 10


def _dir(kind: str) -> Path:
    d = BACKUP_DIR / kind
    d.mkdir(parents=True, exist_ok=True)
    return d


def integrity_ok(path: Path) -> bool:
    try:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=10)
        try:
            return conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        finally:
            conn.close()
    except sqlite3.DatabaseError:
        return False


def _copy_db(dest: Path) -> Path:
    """Chép DB đang chạy ra dest qua .part + kiểm tra toàn vẹn + đổi tên nguyên tử."""
    part = dest.with_suffix(dest.suffix + ".part")
    part.unlink(missing_ok=True)
    with db._lock:
        src = db.connect()
        try:
            out = sqlite3.connect(part)
            try:
                src.backup(out)
            finally:
                out.close()
        finally:
            src.close()
    if not integrity_ok(part):
        part.unlink(missing_ok=True)
        raise RuntimeError("Bản sao lưu không qua kiểm tra toàn vẹn.")
    with open(part, "r+b") as f:  # ép ghi xuống đĩa trước khi đổi tên
        os.fsync(f.fileno())
    os.replace(part, dest)
    return dest


def _prune(kind: str, keep: int) -> None:
    files = sorted(_dir(kind).glob("*.db"))
    for f in files[:-keep]:
        f.unlink(missing_ok=True)
    for f in _dir(kind).glob("*.part"):  # bản ghi dở của lần trước
        f.unlink(missing_ok=True)


def backup_daily(force: bool = False) -> dict[str, Any]:
    today = datetime.now(db.VN_TZ).strftime("%Y%m%d")
    dest = _dir("daily") / f"app_{today}.db"
    if dest.exists() and not force:
        return {"ok": True, "file": dest.name, "skipped": True}
    try:
        _copy_db(dest)
    except Exception as e:
        db.set_state("backup_error", str(e))
        log.error("BACKUP_FAILED daily %s", e)
        return {"ok": False, "message": f"Không sao lưu được: {e}"}
    _prune("daily", KEEP_DAILY)
    db.set_state("backup_error", "")
    db.set_state("last_backup_at", db.now_iso())
    db.journal("backup", dest.name, "DONE", "daily")
    log.info("BACKUP_DAILY %s", dest.name)
    return {"ok": True, "file": dest.name}


def snapshot(reason: str) -> dict[str, Any]:
    ts = datetime.now(db.VN_TZ).strftime("%Y%m%d_%H%M%S_%f")
    dest = _dir("workflow") / f"snap_{ts}.db"
    try:
        _copy_db(dest)
    except Exception as e:
        log.error("SNAPSHOT_FAILED %s %s", reason, e)
        return {"ok": False, "message": str(e)}
    _prune("workflow", KEEP_SNAPSHOTS)
    db.set_state("last_snapshot_at", db.now_iso())
    db.journal("backup", dest.name, "SNAPSHOT", reason)
    return {"ok": True, "file": dest.name}


def list_backups() -> list[dict[str, Any]]:
    out = []
    for kind in ("daily", "workflow", "before_restore"):
        for f in sorted(_dir(kind).glob("*.db"), reverse=True):
            out.append({"id": f"{kind}/{f.name}", "kind": kind, "name": f.name, "size_kb": f.stat().st_size // 1024,
                        "at": datetime.fromtimestamp(f.stat().st_mtime, db.VN_TZ).strftime("%Y-%m-%d %H:%M:%S")})
    return out


def last_good_snapshot() -> Path | None:
    for f in sorted(_dir("workflow").glob("*.db"), reverse=True):
        if integrity_ok(f):
            return f
    for f in sorted(_dir("daily").glob("*.db"), reverse=True):
        if integrity_ok(f):
            return f
    return None


def latest_daily_age_days() -> float | None:
    files = sorted(_dir("daily").glob("*.db"))
    if not files:
        return None
    return (datetime.now().timestamp() - files[-1].stat().st_mtime) / 86400


def _restore_file(src: Path) -> None:
    with db._lock:
        s = sqlite3.connect(f"file:{src}?mode=ro", uri=True)
        try:
            d = db.connect()
            try:
                s.backup(d)
            finally:
                d.close()
        finally:
            s.close()


def restore(backup_id: str) -> dict[str, Any]:
    """Khôi phục từ 1 bản sao lưu (có xác nhận ở giao diện). Sao lưu bản hiện tại trước khi ghi đè."""
    kind, _, name = backup_id.partition("/")
    if kind not in ("daily", "workflow", "before_restore") or "/" in name or "\\" in name or not name.endswith(".db"):
        return {"ok": False, "message": "Bản sao lưu không hợp lệ."}
    src = _dir(kind) / name
    if not src.exists() or not integrity_ok(src):
        return {"ok": False, "message": "Bản sao lưu không tồn tại hoặc bị hỏng - chọn bản khác."}
    ts = datetime.now(db.VN_TZ).strftime("%Y%m%d_%H%M%S")
    try:
        _copy_db(_dir("before_restore") / f"before_{ts}.db")
    except Exception as e:
        log.warning("BACKUP_BEFORE_RESTORE_FAILED %s (vẫn khôi phục: DB hiện tại có thể đã hỏng)", e)
    _restore_file(src)
    _prune("before_restore", 5)
    log.warning("DB_RESTORED from=%s", backup_id)
    db.journal("backup", backup_id, "RESTORED", "")
    return {"ok": True, "message": f"Đã khôi phục từ {name}. Bản trước khi khôi phục được giữ trong backup/before_restore."}


def restore_path_raw(src: Path) -> None:
    """Dùng khi DB hiện tại hỏng tới mức không mở được (Luồng 7): ghi đè file DB bằng bản tốt."""
    with db._lock:
        for suffix in ("", "-wal", "-shm"):
            p = Path(str(db.DB_PATH) + suffix)
            if p.exists():
                bad = p.with_name(p.name + f".bad_{datetime.now().strftime('%Y%m%d_%H%M%S')}")
                os.replace(p, bad)
        tmp = Path(str(db.DB_PATH) + ".restore.part")
        tmp.write_bytes(src.read_bytes())
        os.replace(tmp, db.DB_PATH)
