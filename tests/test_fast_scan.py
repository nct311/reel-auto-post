"""Quét Drive nhanh 30-60 giây (12/12/2026): clip mới lên .done là tự nhận, Nhập link hết báo "chưa có video",
lỗi quét thì báo và giữ dữ liệu cũ. rclone giả lập, không gọi Drive.
Chạy: .venv\\Scripts\\python.exe -m tests.test_fast_scan"""
import shutil
import tempfile
from pathlib import Path

from app import config as cfg
from app import db, links, rclone_client, scanner

TMP = Path(tempfile.mkdtemp(prefix="rap_fs_"))
db.DB_PATH = TMP / "app.db"
db._initialized = False
HDL = "16. Her Daily look"
cfg.load_pages = lambda: [{"drive_folder": HDL, "page_name": "Her Daily look", "page_id": "1", "enabled": True},
                          {"drive_folder": "9.Nàng Sang Chảnh", "page_name": "Nàng Sang Chảnh", "page_id": "2", "enabled": True}]
_real = cfg.load_settings
cfg.load_settings = lambda: {**_real(), "drive_remote": "r", "drive_path": "FreeTraffic"}
DRIVE = [{"Path": f"{HDL}/.done/12.12.1.mp4", "Name": "12.12.1.mp4", "ID": "a1", "Size": 10, "IsDir": False},
         {"Path": f"{HDL}/.done/ghi-chu.jpg", "Name": "ghi-chu.jpg", "ID": "x", "Size": 1, "IsDir": False},
         {"Path": "Lạ/.done/1.12.1.mp4", "Name": "1.12.1.mp4", "ID": "z", "Size": 1, "IsDir": False}]
CMDS = []
FAIL = []


def fake_run(args, timeout):
    CMDS.append(args)
    if FAIL:
        raise rclone_client.RcloneError("TASK_TIMEOUT", "Lệnh rclone chạy quá 50 giây và đã bị hủy.")
    import json
    import subprocess
    return subprocess.CompletedProcess(args, 0, json.dumps(DRIVE), "")


rclone_client._run = fake_run
S = scanner.Scanner()


def test_1_one_list_only_command_and_known_pages_only():
    S.fast_scan()
    assert CMDS == [["lsjson", "r:FreeTraffic", "-R", "--files-only", "--no-mimetype", "--include", "/*/.done/*"]]
    assert db.has_clip(HDL, "12.12.1") and not db.has_clip(HDL, "12.12.2")
    assert {r["page_folder"] for r in db.all_clips()} == {HDL}            # folder lạ / file không phải video: bỏ
    assert S.state["fast"]["ok"] and S.state["clips_rev"] == 1


def test_2_new_clip_appears_unlocks_link_save():
    text = "Set 1:\nÁo: https://s.shopee.vn/X1"
    from tests import _NoNetOpener  # noqa: F401  (tests/__init__ chặn gọi Shopee)
    assert links.save(HDL, "12.12.2", text)["no_clip"]
    rev = S.state["clips_rev"]
    S.fast_scan()                                                          # chưa có gì mới -> không đổi rev
    assert S.state["clips_rev"] == rev
    DRIVE.append({"Path": f"{HDL}/.done/12.12.2.mp4", "Name": "12.12.2.mp4", "ID": "a2", "Size": 20, "IsDir": False})
    S.fast_scan()
    assert S.state["clips_rev"] == rev + 1 and S.state["fast"]["new"] == [f"{HDL}/12.12.2.mp4"]
    rows = {r["code"]: r for r in links.list_for_day("2026-12-12")["rows"] if r["page_folder"] == HDL}
    assert rows["12.12.2"]["has_clip"] is True
    assert links.save(HDL, "12.12.2", text)["ok"]                          # lưu link bình thường


def test_3_error_reported_keeps_old_data_retries_next_round():
    FAIL.append(1)
    S.fast_scan()
    assert S.state["fast"]["ok"] is False and "tự thử lại" in S.state["fast"]["message"]
    assert "TASK_TIMEOUT" in S.state["fast"]["message"] and db.has_clip(HDL, "12.12.2")   # giữ dữ liệu cũ
    FAIL.clear()
    S.fast_scan()
    assert S.state["fast"]["ok"] is True


def test_4_skips_while_full_scan_running():
    CMDS.clear()
    S._run_lock.acquire()
    try:
        S.fast_scan()
    finally:
        S._run_lock.release()
    assert not CMDS


def test_5_ui_auto_reloads_on_clip_change():
    h = Path("app/static/index.html").read_text(encoding="utf-8")
    assert "s.clips_rev !== lastClipsRev" in h and "if(lkData) loadLinks()" in h and 'id="lkScanNote"' in h
    assert "bấm Quét Drive ở Quản lý Page rồi lưu lại" not in Path("app/links.py").read_text(encoding="utf-8")


if __name__ == "__main__":
    n = 0
    try:
        for name, fn in sorted(globals().items()):
            if name.startswith("test_") and callable(fn):
                fn()
                n += 1
                print("PASS", name)
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    print(f"OK {n}/{n}")
