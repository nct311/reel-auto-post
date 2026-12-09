"""Bộ khởi động Reels Auto Poster (cửa sổ desktop ReelsAutoPoster.exe chạy file này, ẩn).

- Chạy app; app thoát với mã 3 = vừa cài bản mới -> mở lại ngay (mục 13 bước 3).
- Bản mới không khởi động được -> tự quay lui về bản cũ từ bản sao lưu chương trình (mục 13 bước 4).
- Mất điện / tắt máy giữa lúc đang chép bản mới -> lần mở sau quay lui về trọn vẹn bản cũ,
  không bao giờ ở trạng thái nửa mới nửa cũ (mục 16, ca 6).

File này CHỈ dùng thư viện chuẩn và KHÔNG BAO GIỜ bị nút Cập nhật thay thế,
để luôn còn đường quay lui kể cả khi bản mới hỏng.
"""
from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import sys
import time
import zipfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
RESTART_CODE = 3
# Phần "chương trình" mà bản cập nhật được thay. config/, data/, logs/, backup/, .venv, boot.py không bao giờ bị đụng.
PROGRAM_ITEMS = ("app", "tools", "launcher", "requirements.txt", "start_app.bat",
                 "HUONG_DAN_CAI_DAT.md")
# ReelsAutoPoster.exe là cửa sổ desktop (Electron, ~375 MB) đang chạy boot.py: Cập nhật không bao giờ thay nó.
PROTECTED = ("config", "data", "logs", "backup", "tmp", ".venv", "boot.py", "ReelsAutoPoster.exe", "desktop",
             "support_server")


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def state_path(root: Path = ROOT) -> Path:
    return root / "data" / "update" / "state.json"


def load_state(root: Path = ROOT) -> dict[str, Any]:
    p = state_path(root)
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_state(st: dict[str, Any], root: Path = ROOT) -> None:
    p = state_path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".json.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(st, f, ensure_ascii=False, indent=1)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, p)


def is_program_path(rel: str) -> bool:
    rel = rel.replace("\\", "/")
    if not rel or rel.startswith("/") or re.match(r"^[A-Za-z]:", rel) or ".." in rel.split("/"):
        return False
    top = rel.split("/", 1)[0]
    return top in PROGRAM_ITEMS and top not in PROTECTED


def program_files(root: Path) -> list[str]:
    out = []
    for item in PROGRAM_ITEMS:
        p = root / item
        if p.is_file():
            out.append(item)
        elif p.is_dir():
            for f in sorted(p.rglob("*")):
                if f.is_file() and "__pycache__" not in f.parts and f.suffix not in (".pyc", ".old", ".tmp"):
                    out.append(f.relative_to(root).as_posix())
    return out


def make_program_zip(root: Path, dest: Path) -> Path:
    """Đóng gói phần chương trình (dùng cho bản sao lưu trước cập nhật và cho công cụ phát hành)."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED) as z:
        for rel in program_files(root):
            z.write(root / rel, rel)
    with open(part, "r+b") as f:
        os.fsync(f.fileno())
    os.replace(part, dest)
    return dest


def place_file(data: bytes, dest: Path) -> None:
    """Ghi 1 file chương trình kiểu nguyên tử. File .exe đang chạy thì đổi tên file cũ trước (Windows cho phép)."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".tmp")
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    try:
        os.replace(tmp, dest)
    except PermissionError:
        old = dest.with_name(f"{dest.name}.{int(time.time())}.old")
        os.replace(dest, old)
        os.replace(tmp, dest)


def rollback(root: Path, st: dict[str, Any], reason: str) -> dict[str, Any]:
    """Trả chương trình về đúng bản cũ: chép lại mọi file từ bản sao lưu, xóa file bản mới thêm vào."""
    z = root / st["rollback_zip"]
    with zipfile.ZipFile(z) as zf:
        for name in zf.namelist():
            if is_program_path(name):
                place_file(zf.read(name), root / name)
    for rel in st.get("added", []):
        if is_program_path(rel):
            (root / rel).unlink(missing_ok=True)
    st.update(phase="rolled_back", reason=reason, rolled_back_at=_now(), reported=False)
    save_state(st, root)
    print(f"[CAP NHAT] Da quay lui ve ban {st.get('from')}: {reason}", flush=True)
    return st


def recover_interrupted(root: Path = ROOT) -> dict[str, Any]:
    st = load_state(root)
    if st.get("phase") == "installing":
        st = rollback(root, st, "Máy tắt / mất điện giữa lúc cài bản mới")
    return st


def _port(root: Path) -> int:
    try:
        m = re.search(r"^port:\s*(\d+)", (root / "config" / "settings.yaml").read_text(encoding="utf-8"), re.M)
        return int(m.group(1)) if m else 8765
    except OSError:
        return 8765


def _port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) != 0


def main(root: Path = ROOT) -> int:
    os.chdir(root)
    first = True
    while True:
        st = recover_interrupted(root)
        if st.get("phase") == "pending_verify" and st.get("requirements_changed") and not st.get("pip_done"):
            print("[CAP NHAT] Dang cai thu vien moi...", flush=True)
            subprocess.call([sys.executable, "-m", "pip", "install", "-q", "--disable-pip-version-check",
                             "-r", "requirements.txt"], cwd=root)
            st["pip_done"] = True
            save_state(st, root)
        port = _port(root)
        for _ in range(60):  # chờ bản cũ nhả cổng
            if _port_free(port):
                break
            time.sleep(0.5)
        env = dict(os.environ, RAP_BOOT="1")
        if not first:
            env["RAP_NO_BROWSER"] = "1"  # mở lại sau cập nhật: trang đang mở tự tải lại, không mở tab mới
        code = subprocess.call([sys.executable, "-m", "app.main"], cwd=root, env=env)
        st = load_state(root)
        if code == RESTART_CODE:
            first = False
            continue
        if st.get("phase") == "pending_verify" and code != 0:
            rollback(root, st, f"Bản {st.get('to')} không khởi động được (mã thoát {code})")
            first = False
            continue
        return code


if __name__ == "__main__":
    sys.exit(main())
