"""Vẽ icon app (launcher/app.ico) từ logo app/static/logo.svg - chỉ dùng thư viện chuẩn."""
from __future__ import annotations

import struct
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEGS = [((50, 30), (42, 18), (34, 10), (24, 10)), ((24, 10), (13, 10), (6, 19), (6, 30)),
        ((6, 30), (6, 41), (13, 50), (24, 50)), ((24, 50), (34, 50), (42, 42), (50, 30)),
        ((50, 30), (58, 18), (66, 10), (76, 10)), ((76, 10), (87, 10), (94, 19), (94, 30)),
        ((94, 30), (94, 41), (87, 50), (76, 50)), ((76, 50), (66, 50), (58, 42), (50, 30))]


def _bez(p, t):
    u = 1 - t
    return tuple(u**3 * p[0][i] + 3 * u * u * t * p[1][i] + 3 * u * t * t * p[2][i] + t**3 * p[3][i] for i in (0, 1))


def render(size: int = 256, ss: int = 3) -> list[tuple[int, int, int, int]]:
    W = size * ss
    sc = W / 104  # logo rộng 100, chừa lề
    ox, oy = 2 * sc, (W - 60 * sc) / 2
    stroke = bytearray(W * W)
    r = 5 * sc
    r2 = r * r
    for seg in SEGS:
        for k in range(400):
            cx, cy = _bez(seg, k / 399)
            cx, cy = ox + cx * sc, oy + cy * sc
            for y in range(max(0, int(cy - r)), min(W, int(cy + r) + 1)):
                dy2 = (y - cy) ** 2
                if dy2 > r2:
                    continue
                dx = (r2 - dy2) ** 0.5
                a, b = max(0, int(cx - dx)), min(W - 1, int(cx + dx))
                stroke[y * W + a:y * W + b + 1] = b"\x01" * (b - a + 1)
    ccx, ccy, cr = ox + 50 * sc, oy + 30 * sc, 11 * sc
    tri = [(ox + 46 * sc, oy + 23.5 * sc), (ox + 57 * sc, oy + 30 * sc), (ox + 46 * sc, oy + 36.5 * sc)]

    def in_tri(x, y):
        (x1, y1), (x2, y2), (x3, y3) = tri
        d1 = (x - x2) * (y1 - y2) - (x1 - x2) * (y - y2)
        d2 = (x - x3) * (y2 - y3) - (x2 - x3) * (y - y3)
        d3 = (x - x1) * (y3 - y1) - (x3 - x1) * (y - y1)
        return not ((d1 < 0 or d2 < 0 or d3 < 0) and (d1 > 0 or d2 > 0 or d3 > 0))

    out = []
    for py in range(size):
        for px in range(size):
            acc = [0.0, 0.0, 0.0, 0.0]
            for sy in range(ss):
                for sx in range(ss):
                    x, y = px * ss + sx + 0.5, py * ss + sy + 0.5
                    col = None
                    if (x - ccx) ** 2 + (y - ccy) ** 2 <= cr * cr:
                        col = (255, 255, 255) if in_tri(x, y) else (8, 102, 255)
                    elif stroke[int(y) * W + int(x)]:
                        t = x / W
                        col = (0, int(100 + t * 62), int(209 + t * 46))
                    if col:
                        acc[0] += col[0]; acc[1] += col[1]; acc[2] += col[2]; acc[3] += 1
            n = acc[3]
            out.append((int(acc[0] / n), int(acc[1] / n), int(acc[2] / n), int(255 * n / (ss * ss))) if n else (0, 0, 0, 0))
    return out


def downscale(px, size, new):
    f = size // new
    out = []
    for y in range(new):
        for x in range(new):
            acc = [0, 0, 0, 0]
            for dy in range(f):
                for dx in range(f):
                    r, g, b, a = px[(y * f + dy) * size + x * f + dx]
                    acc[0] += r * a; acc[1] += g * a; acc[2] += b * a; acc[3] += a
            a = acc[3]
            out.append((acc[0] // a, acc[1] // a, acc[2] // a, a // (f * f)) if a else (0, 0, 0, 0))
    return out


def png(px, size) -> bytes:
    raw = b"".join(b"\x00" + bytes(c for p in px[y * size:(y + 1) * size] for c in p) for y in range(size))

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def main() -> Path:
    big = render(256)
    imgs = [(s, png(big if s == 256 else downscale(big, 256, s), s)) for s in (16, 32, 48, 64, 128, 256)]
    head = struct.pack("<HHH", 0, 1, len(imgs))
    off = 6 + 16 * len(imgs)
    dirs, data = b"", b""
    for s, p in imgs:
        dirs += struct.pack("<BBBBHHII", s % 256, s % 256, 0, 0, 1, 32, len(p), off + len(data))
        data += p
    dest = ROOT / "launcher" / "app.ico"
    dest.write_bytes(head + dirs + data)
    (ROOT / "launcher" / "app_256.png").write_bytes(imgs[-1][1])
    return dest


if __name__ == "__main__":
    print(main())
