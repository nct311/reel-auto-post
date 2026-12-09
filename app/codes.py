"""Nhận diện mã ngày/buổi D.M.S (mục 4, FR-06).

Quy ước khóa cứng: S = 1 là buổi sáng, S = 2 là buổi tối. Buổi chỉ lấy từ số cuối của mã.

Tên thật trên Drive có thêm chữ, nên trước khi đọc mã app chỉ bỏ:
  - tiền tố "( đăng )" ở đầu tên (KHÔNG coi là đã đăng - trạng thái đăng theo PostHistory),
  - số 0 ở đầu ngày/tháng ("01.11.1" = "1.11.1"),
  - phần chữ đứng SAU mã ("2.12.1_hook", "02.11.1cepđ", "25.9.1.cepd").
Mã thiếu buổi, thừa dấu chấm hay buổi khác 1/2 là lỗi dữ liệu: giữ bài và báo, không đoán.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

VIDEO_EXT = (".mp4", ".mov", ".m4v")

_DANG_PREFIX_RE = re.compile(r"^\s*\(\s*đăng\s*\)\s*", re.I)
_CODE_RE = re.compile(r"^(\d{1,2})\.(\d{1,2})\.(\d+)")
_PARTIAL_RE = re.compile(r"^(\d{1,2})\.+(\d{1,2})(?!\d)")

ERR_BAD_CODE = "HELD_BAD_CODE"        # mã thiếu buổi / sai dạng (vd 25.10, 24..11.2, 8.11.)
ERR_BAD_SESSION = "HELD_BAD_SESSION"  # buổi khác .1/.2 (vd 5.10.4)
ERR_NO_CODE = "NO_CODE"               # tên không chứa mã (vd Downloads_hook_3) - bỏ qua


@dataclass(frozen=True)
class CodeInfo:
    day: int
    month: int
    session: int | None   # None khi mã sai
    error: str | None
    marked_dang: bool      # tên có tiền tố "( đăng )"

    @property
    def key(self) -> str | None:
        if self.error or self.session is None:
            return None
        return f"{self.day}.{self.month}.{self.session}"

    @property
    def is_morning(self) -> bool:
        return self.session == 1

    def same_date(self, day: int, month: int) -> bool:
        return self.day == day and self.month == month


def strip_ext(name: str) -> str:
    dot = name.rfind(".")
    if dot > 0 and name[dot:].lower() in VIDEO_EXT + (".txt",):
        return name[:dot]
    return name


def parse_code(name: str, is_file: bool = True) -> CodeInfo | None:
    """Trả về CodeInfo; None nếu tên hoàn toàn không có mã (bỏ qua, ghi log)."""
    base = strip_ext(name) if is_file else name
    marked = bool(_DANG_PREFIX_RE.match(base))
    s = _DANG_PREFIX_RE.sub("", base).strip()
    m = _CODE_RE.match(s)
    if not m:
        p = _PARTIAL_RE.match(s)
        if p:
            d, mo = int(p.group(1)), int(p.group(2))
            if 1 <= d <= 31 and 1 <= mo <= 12:
                return CodeInfo(d, mo, None, ERR_BAD_CODE, marked)
        return None
    d, mo, se = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if not (1 <= d <= 31 and 1 <= mo <= 12):
        return None
    if se not in (1, 2):
        return CodeInfo(d, mo, None, ERR_BAD_SESSION, marked)
    return CodeInfo(d, mo, se, None, marked)


def is_video(name: str) -> bool:
    return name.lower().endswith(VIDEO_EXT)

