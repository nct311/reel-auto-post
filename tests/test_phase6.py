"""Nghiệm thu Phase 6 - Gửi Log (FR-18) + Cập nhật 1 chạm (FR-19), mục 13 + mục 16 ca 6.
Chạy: .venv\\Scripts\\python.exe -m tests.test_phase6 [tên test...]

Không đụng dữ liệu thật: DB, log, sao lưu, thư mục cài đặt đều ở thư mục tạm.
Server Antigravity được thay bằng tools/log_server_mau.py chạy trên 127.0.0.1.
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import zipfile
from pathlib import Path

from app import backup
from app import config as cfg
from app import db
from app import logsend
from app import publisher as pub
from app import updater
from app.version import VERSION

import boot
from tools import log_server_mau, phat_hanh_ban_moi

REAL = cfg.ROOT
TMP = Path(tempfile.mkdtemp(prefix="rap_p6_"))
db.DB_PATH = TMP / "app.db"
db._initialized = False
backup.BACKUP_DIR = TMP / "backup"
cfg.LOG_DIR = TMP / "logs"
cfg.LOG_DIR.mkdir()
logsend.PACK_DIR = TMP / "logpacks"
logsend._rclone_version = lambda: "rclone v1.test"

TOK1 = "EAAB" + "x7Yq" * 12          # dạng token Page Meta
TOK2 = "zzPLAINsecret0987654321"      # token không có dạng EAA - vẫn phải bị che theo giá trị
SETTINGS = {**cfg.DEFAULT_SETTINGS}
cfg.load_settings = lambda: dict(SETTINGS)
cfg.load_pages = lambda: [{"drive_folder": "8.Chị Em Phối Đồ", "page_name": "Chị Em Phối Đồ", "page_id": "111", "enabled": True}]
cfg.load_tokens = lambda: {"111": TOK1, "222": TOK2}


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


SRV_DIR = TMP / "server"
SRV_PORT = free_port()
SERVER = None


def start_server():
    global SERVER
    if SERVER is None:
        SERVER = log_server_mau.serve(SRV_PORT, SRV_DIR)
        threading.Thread(target=SERVER.serve_forever, daemon=True).start()


def stop_server():
    global SERVER
    if SERVER:
        SERVER.shutdown()
        SERVER.server_close()
        SERVER = None


LOG_URL = f"http://127.0.0.1:{SRV_PORT}/logs"
MANIFEST_URL = f"http://127.0.0.1:{SRV_PORT}/releases/manifest.json"


def seed_secrets():
    (cfg.LOG_DIR / "app.log").write_text(
        f"2026-12-07 08:00:00,000 INFO JOB_START token={TOK1}\n"
        f"2026-12-07 08:00:01,000 ERROR META_ERROR url=https://graph.facebook.com/x?access_token={TOK2}&a=1\n"
        f"2026-12-07 08:00:02,000 WARNING raw {TOK2} password: hunter22secret cookie=sess1234567890\n",
        encoding="utf-8")
    db.insert_job({"id": "j1", "page_folder": "8.Chị Em Phối Đồ", "page_name": "Chị Em Phối Đồ", "page_id": "111",
                   "clip_id": "c1", "clip_name": "a.mp4", "clip_path": ".done/a.mp4", "clip_size": 1, "code": "7.12.1",
                   "session": 1, "caption": "cap", "comment": "cmt", "txt_hash": "h", "status": pub.FAILED,
                   "run_at": db.now_iso(), "error_message": f"lỗi kèm {TOK1}", "dry_run": 0,
                   "created_at": db.now_iso(), "updated_at": db.now_iso()})


def all_text(files: dict) -> str:
    return "\n".join(files.values())


def assert_clean(text: str):
    for bad in (TOK1, TOK2, "hunter22secret", "sess1234567890"):
        assert bad not in text, f"lộ bí mật: {bad[:6]}..."


# ---------------- Gửi Log (FR-18) ----------------
def test_log_pack_contents_and_no_secrets():
    seed_secrets()
    r = logsend.build_pack()
    assert r["ok"], r
    files = logsend.pack_bytes_for_test(Path(r["path"]))
    assert {"system.json", "history.json", "jobs_7d.json", "errors_recent.json", "logs/app.log"} <= set(files)
    assert not any("page_tokens" in n for n in files)
    assert_clean(all_text(files))
    sysinfo = json.loads(files["system.json"])
    assert sysinfo["app_version"] == VERSION and sysinfo["rclone"] == "rclone v1.test" and sysinfo["install_id"]
    assert sysinfo["tokens"] == {"pages_with_token": 2}  # chỉ đếm
    assert "JOB_START" in files["logs/app.log"] and "***" in files["logs/app.log"]


def test_pack_refused_if_secret_left():
    orig = logsend.scrub
    logsend.scrub = lambda text, secrets=None: text  # giả lập bộ che bị hỏng
    try:
        r = logsend.build_pack()
    finally:
        logsend.scrub = orig
    assert not r["ok"] and "bí mật" in r["message"]


def test_send_gets_receipt_and_server_pack_readable_and_clean():
    start_server()
    SETTINGS["log_upload_url"] = LOG_URL
    r = logsend.send()
    assert r["ok"] and r["receipt"].startswith("LOG-") and r["receipt"].endswith("-001"), r
    got = sorted((SRV_DIR / "logs").glob("LOG-*.zip"))
    assert got, "server không nhận được gói"
    with zipfile.ZipFile(got[-1]) as z:
        assert z.testzip() is None
        assert_clean("\n".join(z.read(n).decode("utf-8", "replace") for n in z.namelist()))
    assert logsend.last()["status"] == "SENT" and logsend.last()["receipt"] == r["receipt"]


def test_send_offline_fails_then_retry_and_download():
    stop_server()
    r = logsend.send()
    assert not r["ok"] and r["can_retry"] and r["can_download"], r
    kept = logsend.last()
    assert kept["status"] == "FAILED" and kept["exists"]  # gói được giữ lại
    from app import main
    resp = main.logsend_download()  # nút Tải file log
    assert Path(resp.path).name == kept["file"]
    start_server()
    r2 = logsend.send(build_new=False)  # Thử lại: gửi đúng gói cũ
    assert r2["ok"] and r2["file"] == kept["file"], r2


def test_url_must_be_https():
    assert logsend.check_url("")
    assert logsend.check_url("http://example.com/logs")
    assert logsend.check_url("https://log.example.com/upload") is None
    assert logsend.check_url("http://127.0.0.1:9000/logs") is None  # chỉ để thử trên máy này
    SETTINGS["log_upload_url"] = "http://example.com/logs"
    r = logsend.send()
    assert not r["ok"] and "https" in r["message"]
    SETTINGS["log_upload_url"] = LOG_URL


def test_auto_send_default_off_and_rate_limited():
    assert cfg.DEFAULT_SETTINGS["auto_send_log_on_error"] is False
    sent = []
    orig = logsend.send
    logsend.send = lambda *a, **k: sent.append(a)
    try:
        assert logsend.maybe_auto_send("test") is False
        SETTINGS["auto_send_log_on_error"] = True
        db.set_state("log_auto_last_ts", "0")
        assert logsend.maybe_auto_send("test") is True
        assert logsend.maybe_auto_send("test") is False  # tối đa 1 lần/giờ
    finally:
        logsend.send = orig
        SETTINGS["auto_send_log_on_error"] = False
    time.sleep(0.2)
    assert len(sent) == 1


# ---------------- Cập nhật (FR-19) ----------------
INST = TMP / "inst"           # máy đang chạy bản cũ
NEW_SRC = TMP / "src_new"     # mã nguồn bản mới (Antigravity)


def make_install(dest: Path, port: int = 8765, manifest: str = "") -> Path:
    shutil.rmtree(dest, ignore_errors=True)
    for rel in boot.program_files(REAL):
        (dest / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(REAL / rel, dest / rel)
    shutil.copy2(REAL / "boot.py", dest / "boot.py")
    (dest / "config").mkdir()
    (dest / "config" / "settings.yaml").write_text(
        f'port: {port}\ndry_run: true\ndrive_remote: "khong-co-remote-test"\ndrive_path: "x"\n'
        f'update_manifest_url: "{manifest}"\nlog_upload_url: "http://127.0.0.1:{port}/support/logs"\n'
        f'scan_interval_min: 5\n', encoding="utf-8")
    (dest / "config" / "pages.yaml").write_text(
        'pages:\n- {drive_folder: "8.Chị Em Phối Đồ", page_name: "Chị Em Phối Đồ", page_id: "111", enabled: true}\n'
        'deleted: ["5.Page Đã Xóa"]\n', encoding="utf-8")
    (dest / "config" / "page_tokens.json").write_text(json.dumps({"111": TOK1}), encoding="utf-8")
    (dest / "data").mkdir()
    (dest / "data" / "marker.txt").write_text("du lieu cu", encoding="utf-8")
    return dest


def publish(version: str, notes: str = "", broken: bool = False, tamper: bool = False) -> dict:
    shutil.rmtree(NEW_SRC, ignore_errors=True)
    for rel in boot.program_files(REAL):
        (NEW_SRC / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(REAL / rel, NEW_SRC / rel)
    (NEW_SRC / "app" / "version.py").write_text(f'VERSION = "{version}"\n', encoding="utf-8")
    (NEW_SRC / "app" / "tinh_nang_moi.py").write_text("X = 1\n", encoding="utf-8")
    if broken:  # bản mới hỏng: không khởi động được
        p = NEW_SRC / "app" / "main.py"
        p.write_text("raise SystemExit(7)\n" + p.read_text(encoding="utf-8"), encoding="utf-8")
    rel_dir = SRV_DIR / "releases"
    shutil.rmtree(rel_dir, ignore_errors=True)
    m = phat_hanh_ban_moi.release(NEW_SRC, rel_dir, notes)
    if tamper:  # server công bố SHA256 khác với gói thật
        m["sha256"] = "0" * 64
        (rel_dir / "manifest.json").write_text(json.dumps(m), encoding="utf-8")
    return m


def snapshot(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*")
            if p.is_file() and "__pycache__" not in p.parts}


def protected(root: Path) -> dict:
    return {k: v for k, v in snapshot(root).items() if k.split("/")[0] in ("config", "data")
            and not k.startswith("data/update/")}


def setup_update():
    start_server()
    make_install(INST)
    updater.ROOT = INST
    SETTINGS["update_manifest_url"] = MANIFEST_URL
    db._q("DELETE FROM post_jobs")
    pub.set_stopped(False)


def test_update_check_shows_new_version_and_notes():
    setup_update()
    publish("9.9.0", "Sửa lỗi A\nThêm tính năng B")
    i = updater.check()
    assert i["has_update"] and i["latest"] == "9.9.0" and "tính năng B" in i["notes"], i
    assert updater.cached_info()["has_update"]


def test_update_wrong_sha256_refused():
    setup_update()
    publish("9.9.0", tamper=True)
    before = snapshot(INST)
    r = updater.install()
    assert not r["ok"] and "SHA256" in r["message"], r
    after = snapshot(INST)
    assert {k: v for k, v in after.items() if not k.startswith("data/update/")} == \
           {k: v for k, v in before.items() if not k.startswith("data/update/")}
    assert boot.load_state(INST) == {} and not pub.is_stopped()


def test_update_locked_while_posting():
    setup_update()
    publish("9.9.0")
    db.insert_job({"id": "jp", "page_folder": "p", "page_name": "P", "page_id": "1", "clip_id": "cp", "clip_name": "x",
                   "clip_path": "x", "clip_size": 1, "code": "7.12.1", "session": 1, "caption": "", "comment": "",
                   "txt_hash": "", "status": pub.POSTING, "run_at": db.now_iso(), "dry_run": 0,
                   "created_at": db.now_iso(), "updated_at": db.now_iso()})
    r = updater.install()
    assert not r["ok"] and r.get("locked") and updater.status()["lock"], r
    assert 'VERSION = "9.9.0"' not in (INST / "app" / "version.py").read_text(encoding="utf-8")
    db._q("DELETE FROM post_jobs")


def test_update_installs_and_keeps_config_data():
    setup_update()
    publish("9.9.0", "ghi chú")
    keep = protected(INST)
    db.record_posted({"clip_id": "keepme", "page_folder": "p", "clip_name": "a", "code": "1.1.1", "id": "j"}, "pid")
    r = updater.install()
    assert r["ok"] and r["to"] == "9.9.0", r
    assert 'VERSION = "9.9.0"' in (INST / "app" / "version.py").read_text(encoding="utf-8")
    assert (INST / "app" / "tinh_nang_moi.py").exists()
    assert protected(INST) == keep  # config/ (Page, token, Page đã xóa) + data/ nguyên 100%
    assert db.history_exists("keepme")
    st = boot.load_state(INST)
    assert st["phase"] == "pending_verify" and st["from"] == VERSION and (INST / st["rollback_zip"]).exists()
    assert list(backup._dir("before_update").glob("*.db"))  # sao lưu SQLite trước khi cập nhật
    assert pub.is_stopped() and st["prev_stopped"] is False  # không đăng bài mới trong lúc khởi động lại
    orig = updater.VERSION
    updater.VERSION = "9.9.0"  # giả lập bản mới đã khởi động
    try:
        updater.confirm_started()
    finally:
        updater.VERSION = orig
    assert boot.load_state(INST)["phase"] == "ok" and updater.banner()["message"] == "Đã cập nhật lên v9.9.0"
    assert not pub.is_stopped()


def test_power_loss_mid_install_rolls_back_whole():
    setup_update()
    publish("9.9.0")
    old = {k: v for k, v in snapshot(INST).items() if boot.is_program_path(k)}
    assert updater.install()["ok"]
    st = boot.load_state(INST)
    st["phase"] = "installing"  # mất điện lúc đang chép file bản mới
    boot.save_state(st, INST)
    # chép dở: 1 file đã mới, 1 file đang ghi dở
    (INST / "app" / "db.py").write_text("# nửa chừng", encoding="utf-8")
    boot.recover_interrupted(INST)
    now = {k: v for k, v in snapshot(INST).items() if boot.is_program_path(k)}
    assert now == old  # về trọn vẹn bản cũ, không nửa mới nửa cũ
    assert boot.load_state(INST)["phase"] == "rolled_back"
    updater.confirm_started()
    b = updater.banner()
    assert b["kind"] == "rolled_back" and "quay lui" in b["message"], b


def test_ui_script_has_no_syntax_error():
    node = shutil.which("node")
    if not node:
        print("  (bỏ qua: máy không có node)")
        return
    js = ("const fs=require('fs');const h=fs.readFileSync(process.argv[1],'utf8');"
          "const s=[...h.matchAll(/<script>([\\s\\S]*?)<\\/script>/g)].map(m=>m[1]).join('\\n');new Function(s);")
    r = subprocess.run([node, "-e", js, str(REAL / "app" / "static" / "index.html")], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-500:]


# ---------------- chạy thật: app cũ bấm Cập nhật, tự mở lại; bản hỏng tự quay lui ----------------
def _get(url, timeout=3):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _post(url, timeout=120):
    req = urllib.request.Request(url, data=b"{}", method="POST", headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _wait_status(port, pred, secs=90):
    end = time.time() + secs
    last = None
    while time.time() < end:
        try:
            last = _get(f"http://127.0.0.1:{port}/api/status")
            if pred(last):
                return last
        except Exception:
            pass
        time.sleep(1)
    raise AssertionError(f"hết giờ chờ app, trạng thái cuối: {last}")


def test_end_to_end_update_restart_and_bad_release_rollback():
    start_server()
    port = free_port()
    root = make_install(TMP / "e2e", port=port, manifest=MANIFEST_URL)
    keep = protected(root)
    publish("9.9.0", "bản thử 9.9.0")
    env = dict(os.environ, RAP_NO_BROWSER="1", PYTHONIOENCODING="utf-8")
    env.pop("RAP_BOOT", None)
    logf = open(TMP / "e2e_boot.log", "w", encoding="utf-8")
    proc = subprocess.Popen([sys.executable, "boot.py"], cwd=root, env=env, stdout=logf, stderr=subprocess.STDOUT)
    try:
        s = _wait_status(port, lambda s: s.get("version") == VERSION)
        assert s["update"]["has_update"] or _post(f"http://127.0.0.1:{port}/api/update/check")["has_update"]
        r = _post(f"http://127.0.0.1:{port}/api/update/install")
        assert r["ok"], r
        s = _wait_status(port, lambda s: s.get("version") == "9.9.0")  # tự đóng và mở lại ở bản mới
        assert s["update"]["banner"]["message"] == "Đã cập nhật lên v9.9.0"
        assert all(protected(root)[k] == v for k, v in keep.items() if k.startswith("config/"))  # Page, token, Page đã xóa
        assert (root / "data" / "marker.txt").read_text(encoding="utf-8") == "du lieu cu"
        _post(f"http://127.0.0.1:{port}/api/update/dismiss")

        publish("9.9.1", broken=True)  # bản lỗi: không khởi động được -> phải tự quay lui về 9.9.0
        r = _post(f"http://127.0.0.1:{port}/api/update/install")
        assert r["ok"], r
        s = _wait_status(port, lambda s: s.get("version") == "9.9.0" and (s["update"]["banner"] or {}).get("kind") == "rolled_back",
                         secs=120)
        assert "quay lui" in s["update"]["banner"]["message"]
        assert 'VERSION = "9.9.0"' in (root / "app" / "version.py").read_text(encoding="utf-8")
        assert all(protected(root)[k] == v for k, v in keep.items() if k.startswith("config/"))
    finally:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True)
        logf.close()


if __name__ == "__main__":
    import faulthandler
    only = sys.argv[1:]
    n = 0
    try:
        for name, fn in [(k, v) for k, v in globals().items() if k.startswith("test_")]:
            if only and not any(o in name for o in only):
                continue
            faulthandler.dump_traceback_later(300, exit=True)
            t0 = time.time()
            fn()
            faulthandler.cancel_dump_traceback_later()
            n += 1
            print("PASS", name, f"({time.time() - t0:.1f}s)", flush=True)
        print(f"{n} test PASS")
    finally:
        stop_server()
        shutil.rmtree(TMP, ignore_errors=True)
