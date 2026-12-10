"""Kiểm tra file video TRƯỚC khi đăng (11/12/2026): file MP4 hỏng / không có hình thì báo lỗi ngay, không gửi lên Meta.

Chỉ đọc cấu trúc hộp MP4 (ftyp, moov, trak, tkhd, mdhd, hdlr) bằng Python thuần, không cần ffmpeg:
- phải có ftyp + moov (moov nằm cuối file vẫn được)
- phải có ít nhất 1 track video (hdlr 'vide') với rộng x cao > 0
- thời lượng > 0 giây; Reels cần 3-90 giây và khung dọc là tốt nhất
Không giải mã khung hình nên KHÔNG phát hiện được video "đen" do nội dung; chỉ chặn file hỏng / thiếu hình.
"""
from __future__ import annotations

import os
import struct
from typing import Any, BinaryIO

CONTAINERS = {b"moov", b"trak", b"mdia", b"minf", b"stbl", b"edts"}
MIN_SEC, MAX_SEC = 3.0, 90.0


class VideoInvalid(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


def _boxes(f: BinaryIO, start: int, end: int):
    pos = start
    while pos + 8 <= end:
        f.seek(pos)
        head = f.read(8)
        if len(head) < 8:
            return
        size, typ = struct.unpack(">I4s", head)
        hdr = 8
        if size == 1:
            size = struct.unpack(">Q", f.read(8))[0]
            hdr = 16
        elif size == 0:
            size = end - pos
        if size < hdr or pos + size > end:
            raise VideoInvalid("VIDEO_CORRUPT", f"File video hỏng: hộp '{typ.decode('latin1')}' sai kích thước.")
        yield typ, pos + hdr, pos + size
        pos += size


def _tracks(f: BinaryIO, start: int, end: int) -> list[dict[str, Any]]:
    out = []
    for typ, s, e in _boxes(f, start, end):
        if typ != b"trak":
            continue
        t: dict[str, Any] = {}

        def walk(a: int, b: int) -> None:
            for ty, s2, e2 in _boxes(f, a, b):
                if ty in CONTAINERS:
                    walk(s2, e2)
                elif ty == b"tkhd":
                    f.seek(s2)
                    ver = f.read(1)[0]
                    f.seek(s2 + (88 if ver == 1 else 76))           # width, height (16.16) nằm sau ma trận 3x3 của tkhd
                    w, h = struct.unpack(">II", f.read(8))
                    t["width"], t["height"] = w >> 16, h >> 16
                elif ty == b"mdhd":
                    f.seek(s2)
                    ver = f.read(1)[0]
                    if ver == 1:
                        f.seek(s2 + 20)
                        scale, dur = struct.unpack(">IQ", f.read(12))
                    else:
                        f.seek(s2 + 12)
                        scale, dur = struct.unpack(">II", f.read(8))
                    t["duration"] = dur / scale if scale else 0.0
                elif ty == b"hdlr":
                    f.seek(s2 + 8)
                    t["handler"] = f.read(4).decode("latin1")
        walk(s, e)
        out.append(t)
    return out


def inspect(path: str) -> dict[str, Any]:
    """Trả {width, height, duration, vertical}. Ném VideoInvalid nếu file không đăng được."""
    size = os.path.getsize(path)
    if size < 1024:
        raise VideoInvalid("VIDEO_EMPTY", f"File video quá nhỏ ({size} byte) - không có nội dung.")
    with open(path, "rb") as f:
        if f.read(8)[4:8] != b"ftyp":
            raise VideoInvalid("VIDEO_NOT_MP4", "File không phải video MP4/MOV hợp lệ (thiếu ftyp).")
        top = {typ: (s, e) for typ, s, e in _boxes(f, 0, size)}
        if b"ftyp" not in top:
            raise VideoInvalid("VIDEO_NOT_MP4", "File không phải video MP4/MOV hợp lệ (thiếu ftyp).")
        if b"moov" not in top:
            raise VideoInvalid("VIDEO_CORRUPT", "File video hỏng / tải dở (thiếu moov) - không có thông tin hình.")
        tracks = _tracks(f, *top[b"moov"])
    video = [t for t in tracks if t.get("handler") == "vide"]
    if not video:
        raise VideoInvalid("VIDEO_NO_PICTURE", "File chỉ có tiếng, không có hình (không có track video).")
    v = max(video, key=lambda t: t.get("width", 0) * t.get("height", 0))
    w, h, dur = v.get("width", 0), v.get("height", 0), v.get("duration", 0.0)
    if w <= 0 or h <= 0:
        raise VideoInvalid("VIDEO_NO_PICTURE", f"Track video có kích thước {w}x{h} - không có hình.")
    if dur <= 0:
        raise VideoInvalid("VIDEO_ZERO_LENGTH", "Video dài 0 giây.")
    if not (MIN_SEC <= dur <= MAX_SEC):
        raise VideoInvalid("VIDEO_BAD_LENGTH", f"Video dài {dur:.1f} giây - Reels cần {MIN_SEC:.0f}-{MAX_SEC:.0f} giây.")
    return {"width": w, "height": h, "duration": round(dur, 2), "vertical": h > w}
