"""Server hỗ trợ trong app: tự điền 2 URL, nhận log, phát manifest. Chạy: .venv\Scripts\python.exe -m tests.test_support_server"""
import shutil
import tempfile
from pathlib import Path

from app import config as cfg
from app import support_server as ss

TMP = Path(tempfile.mkdtemp(prefix="rap_ss_"))
cfg.SETTINGS_FILE = TMP / "settings.yaml"
ss.LOG_DIR, ss.RELEASE_DIR = TMP / "logs", TMP / "releases"


def test_1_urls_filled_only_after_verification():
    cfg.SETTINGS_FILE.write_text("port: 8765\nlog_upload_url: ''\n", encoding="utf-8")
    want = {"log_upload_url": "http://127.0.0.1:8765/support/logs",
            "update_manifest_url": "http://127.0.0.1:8765/support/releases/manifest.json"}
    # server trả đúng -> điền
    assert ss.verify_urls(8765, lambda u: True, lambda u: True) == want
    # chưa có manifest / log không trả biên nhận -> để TRỐNG, không bịa URL
    assert ss.verify_urls(8765, lambda u: False, lambda u: False) == {"log_upload_url": "", "update_manifest_url": ""}
    assert not cfg.load_settings().get("update_manifest_url")
    # khởi động: xóa URL nội bộ cũ, chờ kiểm chứng lại
    ss.verify_urls(8765, lambda u: True, lambda u: True); ss.clear_local_urls(8765)
    assert not cfg.load_settings().get("log_upload_url")
    # URL https chủ shop tự cấu hình: giữ nguyên, không tự dò server ngoài
    cfg.update_settings({"log_upload_url": "https://logs.example/x"})
    assert ss.verify_urls(8765, lambda u: True, lambda u: 1 / 0)["log_upload_url"] == "https://logs.example/x"


def test_1b_manifest_validation():
    good = b'{"version": "0.8.2", "url": "a.zip", "sha256": "' + b"a" * 64 + b'"}'
    assert ss.manifest_ok(good)
    for bad in (b"{}", b"not json", b'{"version": "1", "url": "a.zip", "sha256": "xyz"}', b'[]'):
        assert not ss.manifest_ok(bad), bad


def test_2_save_log_gives_receipt_and_rejects_non_zip():
    code, body = ss.save_log(b"PK\x03\x04data", {"x-pack-name": "a.zip", "x-app-version": "0.7.2"})
    assert code == 200 and body["receipt"].startswith("LOG-")
    assert (ss.LOG_DIR / f"{body['receipt']}.zip").exists()
    assert ss.save_log(b"", {})[0] == 400 and ss.save_log(b"hello", {})[0] == 400
    assert ss.save_log(b"PK2", {})[1]["receipt"] != body["receipt"]


def test_3_release_files_safe():
    ss.RELEASE_DIR.mkdir(parents=True, exist_ok=True)
    (ss.RELEASE_DIR / "manifest.json").write_text("{}", encoding="utf-8")
    assert ss.release_file("manifest.json")
    for bad in ("../settings.yaml", "..", "a/b.zip", "missing.zip", ""):
        assert ss.release_file(bad) is None, bad


def test_4_main_routes_and_settings_locked():
    from app import main
    paths = {r.path for r in main.app.routes}
    assert {"/support/logs", "/support/releases/{name}"} <= paths
    assert not {"log_upload_url", "update_manifest_url"} & main.EDITABLE_SETTINGS


if __name__ == "__main__":
    n = 0
    try:
        for name, fn in [(k, v) for k, v in globals().items() if k.startswith("test_")]:
            fn(); n += 1; print("PASS", name)
        print(f"{n} test PASS")
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
