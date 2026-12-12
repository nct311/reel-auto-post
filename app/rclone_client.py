"""Đọc Drive bằng rclone online (mục 3).

Chỉ cho phép các lệnh con trong ALLOWED_SUBCOMMANDS. Mọi lệnh khác bị chặn
ngay trong code - app không tải cả Drive về máy, không tạo ổ đĩa ảo.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from typing import Any

from .logs import log

# lsjson: liệt kê metadata; copy: tải đúng 1 clip khi đăng (Phase 4); version: kiểm tra cài đặt.
ALLOWED_SUBCOMMANDS = {"lsjson", "copy", "version"}

PAGE_FOLDER_RE = re.compile(r"^\s*(\d+)\s*\.\s*(.+?)\s*$")
SHARED_CLIENT_ID_HINT = "shared Google Drive client_id"


class RcloneError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _run(args: list[str], timeout: int) -> subprocess.CompletedProcess:
    if not args or args[0] not in ALLOWED_SUBCOMMANDS:
        raise RcloneError("RCLONE_CMD_BLOCKED", f"Lệnh rclone '{args[:1]}' không được phép.")
    exe = shutil.which("rclone")
    if not exe:
        raise RcloneError("RCLONE_NOT_INSTALLED",
                          "Chưa cài rclone hoặc rclone không có trong PATH. Cài rclone rồi mở lại app.")
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    try:
        return subprocess.run([exe, *args], capture_output=True, timeout=timeout,
                              encoding="utf-8", errors="replace", creationflags=flags)
    except subprocess.TimeoutExpired:
        log.warning("TASK_TIMEOUT rclone %s quá %ss", args[0], timeout)
        raise RcloneError("TASK_TIMEOUT", f"Lệnh rclone chạy quá {timeout} giây và đã bị hủy.")


def version(timeout: int = 30) -> str:
    p = _run(["version"], timeout)
    return (p.stdout or "").splitlines()[0] if p.stdout else ""


def lsjson(path: str, timeout: int = 120, dirs_only: bool = False) -> tuple[list[dict[str, Any]], list[str]]:
    """Trả về (danh sách mục, các cảnh báo từ rclone)."""
    args = ["lsjson", path]
    if dirs_only:
        args.append("--dirs-only")
    p = _run(args, timeout)
    stderr = p.stderr or ""
    if p.returncode != 0:
        tail = stderr.strip().splitlines()[-1] if stderr.strip() else f"mã thoát {p.returncode}"
        if "didn't find section in config file" in stderr or "not found" in stderr.lower():
            raise RcloneError("RCLONE_REMOTE_NOT_FOUND",
                              f"Không tìm thấy remote/đường dẫn '{path}'. Kiểm tra tên remote trong Cài đặt. ({tail})")
        raise RcloneError("RCLONE_LIST_FAILED", f"rclone lsjson lỗi: {tail}")
    warnings = []
    if SHARED_CLIENT_ID_HINT in stderr:
        warnings.append("RCLONE_SHARED_CLIENT_ID")
    return json.loads(p.stdout or "[]"), warnings


def lsjson_done_all(base: str, timeout: int = 50) -> list[dict[str, Any]]:
    """Quét nhanh (12/12/2026): 1 lệnh liệt kê file trong .done của MỌI Page (chỉ tên/size/ID, không tải gì).
    rclone lsjson -R --files-only --include "/*/.done/*" chỉ đi vào đúng folder .done cấp 2."""
    p = _run(["lsjson", base, "-R", "--files-only", "--no-mimetype", "--include", "/*/.done/*"], timeout)
    if p.returncode != 0:
        stderr = p.stderr or ""
        tail = stderr.strip().splitlines()[-1] if stderr.strip() else f"mã thoát {p.returncode}"
        raise RcloneError("RCLONE_LIST_FAILED", f"rclone lsjson lỗi: {tail}")
    try:
        return json.loads(p.stdout or "[]")
    except ValueError:
        raise RcloneError("RCLONE_BAD_OUTPUT", "rclone trả danh sách không đọc được (mạng chập chờn?).") from None


def copy_file(src: str, dest_dir: str, timeout: int = 120) -> None:
    """Tải đúng 1 file (clip khi đăng, hoặc 1 file txt) về thư mục tạm."""
    p = _run(["copy", src, dest_dir], timeout)
    if p.returncode != 0:
        tail = (p.stderr or "").strip().splitlines()[-1:] or [f"mã thoát {p.returncode}"]
        raise RcloneError("RCLONE_COPY_FAILED", f"Không tải được file: {tail[0]}")


def classify_top_folders(entries: list[dict[str, Any]], skip: list[str]) -> dict[str, Any]:
    """Tách folder cấp 1 của FreeTraffic thành Page / bị bỏ qua (mục 4)."""
    skip_set = {s.strip().casefold() for s in skip}
    pages, skipped = [], []
    numbers: dict[str, list[str]] = {}
    for e in entries:
        if not e.get("IsDir"):
            continue
        name = e["Name"]
        if name.strip().casefold() in skip_set:
            skipped.append({"name": name, "reason": "Nằm trong danh sách bỏ qua (Cài đặt)"})
            continue
        if name.startswith("."):
            skipped.append({"name": name, "reason": "Folder ẩn (bắt đầu bằng dấu chấm)"})
            continue
        m = PAGE_FOLDER_RE.match(name)
        if not m:
            skipped.append({"name": name, "reason": "Không có dạng <số>.<Tên Page>"})
            continue
        number, page_name = m.group(1), m.group(2)
        numbers.setdefault(number, []).append(name)
        pages.append({"drive_folder": name, "page_name": page_name,
                      "number": int(number), "drive_id": e.get("ID", "")})
    for s in skipped:
        log.info("SCAN_SKIP_FOLDER %s - %s", s["name"], s["reason"])
    pages.sort(key=lambda p: (p["number"], p["page_name"]))
    duplicates = {n: names for n, names in numbers.items() if len(names) > 1}
    return {"pages": pages, "skipped": skipped, "duplicate_numbers": duplicates}
