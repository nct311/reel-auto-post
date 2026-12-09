"""Phát hành bản mới cho nút Cập nhật (dành cho Antigravity).

Cách dùng (chạy ở thư mục gốc app, sau khi sửa app/version.py lên số mới):
    .venv\Scripts\python.exe tools\phat_hanh_ban_moi.py --out releases --notes "Sửa lỗi ..."
Tạo trong thư mục --out:
    reels-auto-poster-<version>.zip   gói chương trình (KHÔNG có config/, data/, token, log)
    manifest.json                     {"version", "url", "sha256", "size", "notes", "released_at"}
Đưa 2 file này lên server https; UPDATE_MANIFEST_URL trong Cài đặt trỏ tới manifest.json.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import boot  # noqa: E402


def release(root: Path, out: Path, notes: str = "") -> dict:
    ver = re.search(r'VERSION\s*=\s*"([^"]+)"', (root / "app" / "version.py").read_text(encoding="utf-8")).group(1)
    out.mkdir(parents=True, exist_ok=True)
    pkg = boot.make_program_zip(root, out / f"reels-auto-poster-{ver}.zip")
    sha = hashlib.sha256(pkg.read_bytes()).hexdigest()
    m = {"version": ver, "url": pkg.name, "sha256": sha, "size": pkg.stat().st_size, "notes": notes,
         "released_at": time.strftime("%Y-%m-%d %H:%M:%S")}
    (out / "manifest.json").write_text(json.dumps(m, ensure_ascii=False, indent=1), encoding="utf-8")
    return m


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    # mặc định phát hành thẳng vào server trong app (support_server/releases) -> nút Cập nhật thấy ngay
    ap.add_argument("--out", default=str(ROOT / "support_server" / "releases"))
    ap.add_argument("--notes", default="")
    a = ap.parse_args()
    print(json.dumps(release(ROOT, Path(a.out).resolve(), a.notes), ensure_ascii=False, indent=1))
