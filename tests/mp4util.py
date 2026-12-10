"""MP4 tối thiểu hợp lệ cho test (ftyp + moov/trak video 720x1280, 15 giây + mdat đệm đủ dung lượng)."""
import struct


def _box(typ: bytes, payload: bytes) -> bytes:
    return struct.pack(">I4s", 8 + len(payload), typ) + payload


def fake_mp4(size: int, width: int = 720, height: int = 1280, seconds: float = 15.0, video: bool = True) -> bytes:
    tkhd = bytes(4) + bytes(4 * 5) + bytes(8) + bytes(8) + bytes(36) + struct.pack(">II", width << 16, height << 16)
    mdhd = bytes(4) + bytes(8) + struct.pack(">II", 1000, int(seconds * 1000)) + bytes(4)
    hdlr = bytes(8) + (b"vide" if video else b"soun") + bytes(12) + b"\0"
    trak = _box(b"trak", _box(b"tkhd", tkhd) + _box(b"mdia", _box(b"mdhd", mdhd) + _box(b"hdlr", hdlr)))
    head = _box(b"ftyp", b"isom" + bytes(4) + b"isommp41") + _box(b"moov", trak)
    pad = size - len(head) - 8
    assert pad >= 0, "size quá nhỏ cho MP4 test"
    return head + _box(b"mdat", bytes(pad))
