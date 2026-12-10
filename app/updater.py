"""UpdateService - nút Cập nhật 1 chạm (FR-19, mục 13, Luồng 5).

Manifest tại UPDATE_MANIFEST_URL (JSON do Antigravity phát hành, tạo bằng tools/phat_hanh_ban_moi.py):
    {"version": "0.6.1", "url": "reels-auto-poster-0.6.1.zip", "sha256": "<64 hex>", "notes": "...", "size": 123}

Cài: khóa khi có bài POSTING -> tải gói -> so SHA256 (sai thì hủy, không cài) -> sao lưu SQLite + sao lưu chương trình
-> chép bản mới (chỉ phần chương trình; config/, data/, logs/, backup/ giữ nguyên 100%) -> app tự đóng và mở lại.
Bản mới không khởi động được -> boot.py tự quay lui. Không tự cập nhật ngầm: chỉ kiểm tra; cài khi chủ shop bấm.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any

from . import config as cfg
from . import db
from .logs import log
from .version import VERSION

if str(cfg.ROOT) not in sys.path:
    sys.path.insert(0, str(cfg.ROOT))
import boot  # noqa: E402  (bộ khởi động - không bao giờ bị cập nhật thay)

ROOT = cfg.ROOT  # thay được trong test
TIMEOUT_SEC = 60
MAX_PKG_MB = 200
_lock = threading.Lock()
_progress: dict[str, Any] = {"running": False, "step": "", "error": None}


def parse_ver(v: str) -> tuple[int, int, int]:
    nums = [int(x) for x in re.findall(r"\d+", str(v).split("-")[0])[:3]]
    return tuple((nums + [0, 0, 0])[:3])  # type: ignore[return-value]


def _url_ok(url: str) -> bool:
    u = urllib.parse.urlsplit(url)
    return (u.scheme == "https" and bool(u.netloc)) or (u.scheme == "http" and u.hostname in ("127.0.0.1", "localhost"))


def _get(url: str, limit: int) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": f"ReelsAutoPoster/{VERSION}", "Cache-Control": "no-cache"})
    with urllib.request.urlopen(req, timeout=TIMEOUT_SEC) as r:
        data = r.read(limit + 1)
    if len(data) > limit:
        raise RuntimeError("File quá lớn.")
    return data


def check() -> dict[str, Any]:
    """Hỏi server có bản mới không. Không tải gói, không cài."""
    url = str(cfg.load_settings().get("update_manifest_url") or "").strip()
    info: dict[str, Any] = {"current": VERSION, "latest": None, "has_update": False, "notes": "",
                            "checked_at": db.now_iso(), "error": None}
    if not url:
        info["error"] = ("Chưa có server cập nhật (chưa kiểm chứng được manifest.json) - "
                         "chưa kiểm tra được bản mới.")
    elif not _url_ok(url):
        info["error"] = "UPDATE_MANIFEST_URL phải là địa chỉ https://"
    else:
        try:
            m = json.loads(_get(url, 64 * 1024).decode("utf-8"))
            ver, sha = str(m["version"]), str(m["sha256"]).lower()
            pkg = urllib.parse.urljoin(url, str(m["url"]))
            if not re.fullmatch(r"[0-9a-f]{64}", sha):
                raise ValueError("sha256 không hợp lệ")
            if not _url_ok(pkg):
                raise ValueError("địa chỉ gói không phải https")
            info.update(latest=ver, sha256=sha, package_url=pkg, notes=str(m.get("notes", ""))[:4000],
                        size=m.get("size"), has_update=parse_ver(ver) > parse_ver(VERSION))
        except urllib.error.HTTPError as e:
            if e.code == 404:   # server chưa có manifest = chưa phát hành bản nào mới hơn
                info.update(latest=VERSION, has_update=False)
            else:
                info["error"] = f"Server cập nhật báo lỗi {e.code}."
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            info["error"] = f"Không kết nối được server cập nhật ({getattr(e, 'reason', e)})."
        except (ValueError, KeyError, TypeError) as e:
            info["error"] = f"Manifest cập nhật không hợp lệ ({e})."
    db.set_state("update_info", json.dumps(info, ensure_ascii=False))
    if info["has_update"]:
        log.info("UPDATE_AVAILABLE current=%s latest=%s", VERSION, info["latest"])
    return info


def cached_info() -> dict[str, Any] | None:
    raw = db.get_state("update_info")
    if not raw:
        return None
    info = json.loads(raw)
    if info.get("latest"):
        info["has_update"] = parse_ver(info["latest"]) > parse_ver(VERSION)
    info["current"] = VERSION
    return info


def posting_lock() -> str | None:
    """Đang có bài POSTING thì khóa Cập nhật (FR-19)."""
    from . import publisher as pub
    if pub.publisher.current or db.list_jobs((pub.POSTING,), limit=1):
        return "Đang đăng 1 bài - chờ đăng xong (hoặc bấm Dừng khẩn cấp) rồi cập nhật."
    return None


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _download(url: str, dest: Path) -> None:
    part = dest.with_name(dest.name + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": f"ReelsAutoPoster/{VERSION}"})
    total = 0
    with urllib.request.urlopen(req, timeout=TIMEOUT_SEC) as r, open(part, "wb") as f:
        for chunk in iter(lambda: r.read(1 << 20), b""):
            total += len(chunk)
            if total > MAX_PKG_MB * 1024 * 1024:
                raise RuntimeError("Gói cập nhật quá lớn.")
            f.write(chunk)
        f.flush()
        os.fsync(f.fileno())
    os.replace(part, dest)


def _validate_zip(path: Path, expect_version: str) -> list[str]:
    with zipfile.ZipFile(path) as z:
        names = [n for n in z.namelist() if not n.endswith("/")]
        bad = [n for n in names if not boot.is_program_path(n)]
        if bad:
            raise ValueError(f"gói chứa file ngoài phần chương trình ({bad[0]})")
        if "app/version.py" not in names or "app/main.py" not in names:
            raise ValueError("gói thiếu app/main.py hoặc app/version.py")
        m = re.search(r'VERSION\s*=\s*"([^"]+)"', z.read("app/version.py").decode("utf-8"))
        if not m or m.group(1) != expect_version:
            raise ValueError("phiên bản trong gói khác manifest")
        if z.testzip() is not None:
            raise ValueError("gói bị hỏng")
    return names


def _set_progress(step: str, error: str | None = None) -> None:
    _progress.update(step=step, error=error)
    if step:
        log.info("UPDATE_STEP %s", step)


def install() -> dict[str, Any]:
    if not _lock.acquire(blocking=False):
        return {"ok": False, "message": "Đang cập nhật, vui lòng chờ."}
    _progress.update(running=True, step="", error=None)
    try:
        return _install()
    except Exception as e:  # lỗi trước bước chép file: chương trình chưa bị đụng
        log.exception("UPDATE_FAILED")
        _set_progress("", f"Cập nhật lỗi: {e}")
        return {"ok": False, "message": f"Cập nhật lỗi, chưa thay đổi gì: {e}"}
    finally:
        _progress["running"] = False
        _lock.release()


def _install() -> dict[str, Any]:
    from . import backup
    from . import publisher as pub
    reason = posting_lock()
    if reason:
        return {"ok": False, "locked": True, "message": reason}
    _set_progress("Kiểm tra bản mới")
    info = check()
    if info.get("error"):
        return {"ok": False, "message": info["error"]}
    if not info["has_update"]:
        return {"ok": False, "message": f"Đang ở bản mới nhất (v{VERSION})."}
    to = info["latest"]
    udir = ROOT / "data" / "update"
    udir.mkdir(parents=True, exist_ok=True)
    pkg = udir / f"pkg_{to}.zip"

    _set_progress(f"Tải gói v{to}")
    _download(info["package_url"], pkg)
    _set_progress("Kiểm tra mã SHA256")
    got = _sha256(pkg)
    if got != info["sha256"]:
        pkg.unlink(missing_ok=True)
        log.error("UPDATE_SHA256_MISMATCH version=%s expected=%s got=%s", to, info["sha256"][:12], got[:12])
        db.journal("update", to, "REJECTED", "sha256 mismatch")
        return {"ok": False, "message": "Gói tải về sai mã SHA256 so với server công bố - đã hủy, KHÔNG cài."}
    try:
        names = _validate_zip(pkg, to)
    except (ValueError, zipfile.BadZipFile) as e:
        pkg.unlink(missing_ok=True)
        log.error("UPDATE_PACKAGE_INVALID %s", e)
        return {"ok": False, "message": f"Gói cập nhật không hợp lệ ({e}) - không cài."}
    if posting_lock():  # có bài bắt đầu đăng trong lúc tải
        return {"ok": False, "locked": True, "message": posting_lock()}

    prev_stopped = pub.is_stopped()
    pub.set_stopped(True)  # không bắt đầu bài mới trong lúc cài
    try:
        _set_progress("Sao lưu dữ liệu và bản đang chạy")
        ts = datetime.now(db.VN_TZ).strftime("%Y%m%d_%H%M%S")
        backup._copy_db(backup._dir("before_update") / f"app_before_{VERSION}_{ts}.db")  # FR-30: 1 bản trước mỗi lần Cập nhật
        for old in sorted(backup._dir("before_update").glob("*.db"))[:-5]:
            old.unlink(missing_ok=True)
        rb = boot.make_program_zip(ROOT, udir / f"rollback_{VERSION}_{ts}.zip")
        for old in sorted(udir.glob("rollback_*.zip"))[:-3]:
            if old != rb:
                old.unlink(missing_ok=True)

        _set_progress("Giải nén bản mới")
        staging = udir / f"staging_{to}"
        shutil.rmtree(staging, ignore_errors=True)
        with zipfile.ZipFile(pkg) as z:
            for n in names:
                boot.place_file(z.read(n), staging / n)
        added = [n for n in names if not (ROOT / n).exists()]
        req_old = (ROOT / "requirements.txt").read_bytes() if (ROOT / "requirements.txt").exists() else b""
        req_new = (staging / "requirements.txt").read_bytes() if (staging / "requirements.txt").exists() else req_old
    except Exception:
        pub.set_stopped(prev_stopped)
        raise

    st = {"phase": "installing", "from": VERSION, "to": to, "rollback_zip": rb.relative_to(ROOT).as_posix(),
          "added": added, "prev_stopped": prev_stopped, "requirements_changed": req_old != req_new,
          "started_at": db.now_iso(), "notes": info.get("notes", "")}
    boot.save_state(st, ROOT)  # từ đây mất điện -> lần mở sau quay lui trọn vẹn về bản cũ
    db.journal("update", to, "INSTALLING", f"from={VERSION}")
    _set_progress(f"Cài bản v{to}")
    try:
        for n in names:
            boot.place_file((staging / n).read_bytes(), ROOT / n)
    except Exception as e:
        boot.rollback(ROOT, st, f"Lỗi khi chép file bản mới: {e}")
        pub.set_stopped(prev_stopped)
        raise RuntimeError(f"chép file lỗi ({e}), đã quay lui về v{VERSION}")
    st["phase"] = "pending_verify"
    st["installed_at"] = db.now_iso()
    boot.save_state(st, ROOT)
    shutil.rmtree(staging, ignore_errors=True)
    pkg.unlink(missing_ok=True)
    db.journal("update", to, "INSTALLED", f"from={VERSION}")
    log.warning("UPDATE_INSTALLED from=%s to=%s - khởi động lại", VERSION, to)
    _set_progress("Khởi động lại")
    return {"ok": True, "from": VERSION, "to": to, "message": f"Đã cài v{to}. App đang tự khởi động lại..."}


def restart_soon(delay: float = 1.5) -> None:
    """Đóng app và mở lại. Chạy qua boot.py (start_app.bat / .exe) thì thoát mã 3 để boot mở lại."""
    def _go() -> None:
        time.sleep(delay)
        try:
            from . import recovery
            recovery.mark_clean_shutdown()
        except Exception:
            pass
        if os.environ.get("RAP_BOOT"):
            os._exit(boot.RESTART_CODE)
        flags = 0x00000008 | 0x00000200 if os.name == "nt" else 0  # DETACHED_PROCESS | NEW_PROCESS_GROUP
        subprocess.Popen([sys.executable, str(ROOT / "boot.py")], cwd=str(ROOT), creationflags=flags, close_fds=True)
        os._exit(0)
    threading.Thread(target=_go, name="update-restart", daemon=True).start()


def confirm_started() -> dict[str, Any] | None:
    """Gọi khi app đã khởi động xong: xác nhận bản mới chạy được, hoặc báo đã quay lui."""
    from . import publisher as pub
    st = boot.load_state(ROOT)
    phase = st.get("phase")
    if phase == "pending_verify" and st.get("to") == VERSION:
        st.update(phase="ok", verified_at=db.now_iso(), message=f"Đã cập nhật lên v{VERSION}", dismissed=False)
        boot.save_state(st, ROOT)
        pub.set_stopped(bool(st.get("prev_stopped")))
        db.journal("update", VERSION, "VERIFIED", f"from={st.get('from')}")
        log.warning("UPDATE_VERIFIED v%s (từ v%s)", VERSION, st.get("from"))
    elif phase == "rolled_back" and not st.get("reported"):
        st.update(reported=True, dismissed=False,
                  message=f"Cập nhật lên v{st.get('to')} lỗi: {st.get('reason')}. Đã tự quay lui về v{VERSION}.")
        boot.save_state(st, ROOT)
        pub.set_stopped(bool(st.get("prev_stopped")))
        log.error("UPDATE_ROLLED_BACK to=%s reason=%s now=v%s", st.get("to"), st.get("reason"), VERSION)
    return st or None


def banner() -> dict[str, Any] | None:
    st = boot.load_state(ROOT)
    if st.get("phase") in ("ok", "rolled_back") and st.get("message") and not st.get("dismissed"):
        return {"kind": st["phase"], "message": st["message"], "notes": st.get("notes", "")}
    return None


def dismiss_banner() -> None:
    st = boot.load_state(ROOT)
    if st:
        st["dismissed"] = True
        boot.save_state(st, ROOT)


def status() -> dict[str, Any]:
    return {"current": VERSION, "info": cached_info(), "lock": posting_lock(), "progress": dict(_progress),
            "banner": banner(), "under_boot": bool(os.environ.get("RAP_BOOT"))}


def check_on_start() -> None:
    """Mục 13: app tự hỏi server khi khởi động (chỉ hỏi, không tải, không cài)."""
    if str(cfg.load_settings().get("update_manifest_url") or "").strip():
        threading.Thread(target=lambda: _safe(check), name="update-check", daemon=True).start()


def _safe(fn) -> None:
    try:
        fn()
    except Exception:
        log.exception("UPDATE_CHECK_ERROR")
