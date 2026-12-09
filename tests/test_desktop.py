"""Cửa sổ desktop (Electron): server tắt sạch khi đóng cửa sổ, không mở trình duyệt, khay có Mở app / Dừng lịch / Thoát,
Cập nhật không bao giờ thay file exe. Chạy: .venv\\Scripts\\python.exe -m tests.test_desktop"""
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAIN_JS = ROOT / "desktop" / "main.js"


def test_1_quit_endpoint_clean_and_guarded():
    from fastapi import HTTPException
    from app import db, main, recovery
    tmp = Path(tempfile.mkdtemp(prefix="rap_quit_"))
    old_exit, old_thread, old_mark = main.os._exit, main.threading.Thread, recovery.mark_clean_shutdown
    calls = []

    class _T:  # chạy ngay, không chờ
        def __init__(self, target, **k):
            self.t = target

        def start(self):
            self.t()
    try:
        db.DB_PATH, db._initialized = tmp / "app.db", False
        main.os._exit = lambda c: calls.append(("exit", c))
        main.threading.Thread = _T
        main.time.sleep = lambda s: None
        recovery.mark_clean_shutdown = lambda: calls.append(("clean",))
        db._q("INSERT INTO post_jobs (id, page_folder, page_name, page_id, code, clip_id, clip_name, clip_path, caption, "
              "comment, status, step, run_at, dry_run, created_at, updated_at) VALUES "
              "('q1','p','P','1','1.1.1','c','x.mp4','/x','cap','cmt','POSTING','UPLOADED','t',0,'t','t')")
        try:
            main.app_quit({})
            raise AssertionError("đang đăng dở phải hỏi lại")
        except HTTPException as e:
            assert e.status_code == 409 and "đang đăng" in e.detail and not calls
        assert main.app_quit({"force": True}) == {"ok": True}
        assert calls == [("clean",), ("exit", 0)]  # tắt sạch: lần mở sau không coi là tắt đột ngột
    finally:
        main.os._exit, main.threading.Thread, recovery.mark_clean_shutdown = old_exit, old_thread, old_mark
        import time as _t
        main.time.sleep = _t.sleep
        shutil.rmtree(tmp, ignore_errors=True)


def test_2_update_never_replaces_exe():
    import boot
    assert "ReelsAutoPoster.exe" not in boot.PROGRAM_ITEMS
    assert not boot.is_program_path("ReelsAutoPoster.exe") and not boot.is_program_path("desktop/main.js")
    assert boot.is_program_path("app/main.py")


def test_3_shell_script():
    js = MAIN_JS.read_text(encoding="utf-8")
    assert "RAP_NO_BROWSER: '1'" in js and "windowsHide: true" in js       # không mở tab trình duyệt, không cửa sổ đen
    for label in ("'Mở app'", "'Dừng lịch'", "'Chạy lại lịch'", "'Thoát'"):
        assert label in js, label
    assert "/api/app/quit" in js and "/api/publisher/stop" in js and "taskkill" in js
    assert "requestSingleInstanceLock" in js and "shell.openExternal" in js
    if shutil.which("node"):
        r = subprocess.run(["node", "--check", str(MAIN_JS)], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr


def test_4_no_browser_when_already_running():
    """Bản thứ 2 mở khi cổng đã bận: chạy trong cửa sổ desktop thì không được mở tab trình duyệt."""
    from app import main
    opened = []
    old_open, old_in_use = main.webbrowser.open, main._port_in_use
    try:
        main.webbrowser.open = lambda u: opened.append(u)
        main._port_in_use = lambda p: True
        os.environ["RAP_NO_BROWSER"] = "1"
        main.run()
        assert opened == []
    finally:
        os.environ.pop("RAP_NO_BROWSER", None)
        main.webbrowser.open, main._port_in_use = old_open, old_in_use


if __name__ == "__main__":
    n = 0
    for name, fn in [(k, v) for k, v in globals().items() if k.startswith("test_")]:
        fn()
        n += 1
        print("PASS", name)
    print(f"{n} test PASS")
