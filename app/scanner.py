"""Quét Drive nền (Luồng 1, FR-02..FR-05, FR-21).

- Chỉ dùng rclone lsjson: 1 lệnh cho FreeTraffic + 1 lệnh .done cho mỗi Page. Không tải clip.
- Tự quét khi mở app và mỗi `scan_interval_min` phút (tính từ lúc quét xong lần trước),
  hoặc khi bấm Quét Drive / Quét lại toàn bộ. Chỉ 1 lượt quét chạy tại 1 thời điểm.
- Đồng bộ Page 1-1 với folder cấp 1: folder mới -> thêm dòng (Chưa có ID);
  folder đã có -> giữ nguyên cấu hình; folder đã Xóa -> không thêm lại, trừ Quét lại toàn bộ.
- Lỗi rclone/mạng: giữ dữ liệu cũ, báo cảnh báo, không xóa Page nào.
"""
from __future__ import annotations

import threading
import time
from typing import Any

from . import config as cfg
from . import db, library, rclone_client
from .codes import is_video, parse_code
from .logs import log


class Scanner:
    def __init__(self) -> None:
        self._run_lock = threading.Lock()
        self._wake = threading.Event()
        self._pending_full = False
        self._stop = False
        self.state: dict[str, Any] = {"running": False, "full": False, "started_at": None,
                                      "finished_at": None, "current": "", "done": 0, "total": 0,
                                      "ok": None, "message": "Chưa quét lần nào.", "warnings": [],
                                      "missing_on_drive": []}

    # ---------- điều khiển ----------
    def start_background(self) -> None:
        threading.Thread(target=self._loop, name="drive-scanner", daemon=True).start()

    def request(self, full: bool = False) -> bool:
        """Yêu cầu quét ngay. Trả về False nếu đang có lượt quét chạy."""
        if self.state["running"]:
            return False
        self._pending_full = self._pending_full or full
        self._wake.set()
        return True

    def _loop(self) -> None:
        time.sleep(3)
        while not self._stop:
            full, self._pending_full = self._pending_full, False
            self._wake.clear()
            try:
                self.scan(full=full)
            except Exception as e:  # không để luồng quét chết
                log.exception("SCAN_CRASH %s", e)
                self.state.update(running=False, ok=False, message=f"Lỗi quét không mong muốn: {e}")
            interval = max(2, min(5, int(cfg.load_settings().get("scan_interval_min", 3))))
            self._wake.wait(timeout=interval * 60)

    # ---------- quét ----------
    def scan(self, full: bool = False) -> dict[str, Any]:
        if not self._run_lock.acquire(blocking=False):
            return self.state
        try:
            return self._scan(full)
        finally:
            self.state["running"] = False
            self._run_lock.release()

    def _scan(self, full: bool) -> dict[str, Any]:
        s = cfg.load_settings()
        timeout = int(s["command_timeout_sec"])
        base = f"{s['drive_remote']}:{s['drive_path']}"
        self.state.update(running=True, full=full, started_at=db.now_iso(), current="Liệt kê folder Page",
                          done=0, total=0, warnings=[])
        log.info("SCAN_START full=%s", full)
        try:
            entries, warnings = rclone_client.lsjson(base, timeout, dirs_only=True)
        except rclone_client.RcloneError as e:
            log.warning("SCAN_FAILED %s %s", e.code, e.message)
            self.state.update(ok=False, finished_at=db.now_iso(),
                              message=f"[{e.code}] {e.message} - đang hiện dữ liệu của lần quét trước.")
            return self.state

        cls = rclone_client.classify_top_folders(entries, s["skip_folders"])
        added, restored, drive_pages = sync_pages(cls["pages"], full)
        self.state["warnings"] = list(warnings) + [
            f"Trùng tiền tố số {n}: {' / '.join(v)}" for n, v in cls["duplicate_numbers"].items()]

        pages = [p for p in cfg.load_pages()]
        on_drive = {p["drive_folder"] for p in drive_pages}
        missing = [p["drive_folder"] for p in pages if p["drive_folder"] not in on_drive]
        self.state["missing_on_drive"] = missing
        targets = [p for p in pages if p["drive_folder"] in on_drive]
        self.state["total"] = len(targets)
        failed = []
        for i, p in enumerate(targets, start=1):
            folder = p["drive_folder"]
            self.state["current"] = folder
            try:
                clips, has_done = list_done_clips(f"{base}/{folder}", timeout)
                db.replace_page_clips(folder, clips, has_done)
                _auto_cutoff()
            except rclone_client.RcloneError as e:
                failed.append(folder)
                db.page_scan_failed(folder, f"[{e.code}] {e.message}")
                log.warning("SCAN_PAGE_FAILED page=%s %s", folder, e.code)
            self.state["done"] = i

        msg = f"Quét xong {len(targets)} Page"
        if added:
            msg += f", thêm {len(added)} Page mới"
        if restored:
            msg += f", hiện lại {len(restored)} Page đã xóa"
        if failed:
            msg += f"; {len(failed)} Page lỗi (giữ dữ liệu cũ): {', '.join(failed)}"
        if missing:
            msg += f"; {len(missing)} Page không còn thấy trên Drive"
        self.state.update(ok=not failed, finished_at=db.now_iso(), current="", message=msg + ".")
        if not failed:
            library.cutoff_scan_done()
        log.info("SCAN_DONE %s", msg)
        return self.state


def _auto_cutoff() -> None:
    """Lần chạy đầu: tự đánh dấu folder <= ngày cắt. Máy đã Hoàn tất với ngày cắt cũ: bù 1 lần tới ngày cắt mới.
    Lỗi ở đây không làm hỏng lượt quét."""
    try:
        library.auto_mark_cutoff()
    except Exception as e:  # noqa: BLE001
        log.warning("FIRST_RUN_AUTO_CUTOFF_FAILED %s: %s", type(e).__name__, e)


def sync_pages(drive_pages: list[dict], full: bool) -> tuple[list[str], list[str], list[dict]]:
    """FR-04/FR-05: thêm folder mới, giữ cấu hình cũ, tôn trọng danh sách đã xóa."""
    pages = cfg.load_pages()
    deleted = cfg.load_deleted_pages()
    archive = cfg.load_deleted_page_configs()
    have = {p["drive_folder"] for p in pages}
    restored = []
    if full and deleted:
        restored = [d for d in deleted if any(x["drive_folder"] == d for x in drive_pages)]
        deleted = [d for d in deleted if d not in restored]
        for r in restored:  # Quét lại toàn bộ: hiện lại kèm cấu hình cũ (page_id...)
            if r not in have:
                pages.append(archive.pop(r, None) or cfg.new_page_entry(r, cfg.page_name_from_folder(r)))
                have.add(r)
    added = []
    for dp in drive_pages:
        f = dp["drive_folder"]
        if f in have or f in deleted:
            continue
        pages.append(cfg.new_page_entry(f, dp["page_name"]))
        added.append(f)
        log.info("PAGE_ADDED %s", f)
    for r in restored:
        log.info("PAGE_RESTORED_BY_FULL_SCAN %s", r)
    if added or restored:
        cfg.save_pages(pages, deleted, archive)
    return added, restored, drive_pages


def list_done_clips(page_path: str, timeout: int) -> tuple[list[dict[str, Any]], bool]:
    try:
        entries, _ = rclone_client.lsjson(f"{page_path}/.done", timeout)
    except rclone_client.RcloneError as e:
        if e.code == "RCLONE_REMOTE_NOT_FOUND":
            return [], False  # Page chưa có .done
        raise
    clips = []
    for e in entries:
        if e.get("IsDir") or not is_video(e["Name"]):
            continue
        c = parse_code(e["Name"])
        clips.append({
            "drive_id": e.get("ID") or f"{page_path}/{e['Name']}",
            "name": e["Name"], "size": int(e.get("Size") or 0), "mod_time": e.get("ModTime", ""),
            "code_key": c.key if c else None,
            "day": c.day if c else None, "month": c.month if c else None,
            "session": c.session if c else None,
            "code_error": (c.error if c else "NO_CODE"),
            "marked_dang": bool(c and c.marked_dang),
        })
    return clips, True


scanner = Scanner()
