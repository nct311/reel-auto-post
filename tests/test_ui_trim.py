"""Giao diện đã lược bỏ 6 phần: Cảnh báo dữ liệu Drive, Clip - txt theo ngày, Nhật ký, Thử bộ đọc txt,
Tài nguyên máy, Kiểm tra dữ liệu ban đầu. Chạy:  .venv\Scripts\python.exe -m tests.test_ui_trim"""
import re
from pathlib import Path

UI = Path("app/static/index.html").read_text(encoding="utf-8")


def _section(v):
    i = UI.index(f'<section id="v-{v}"')
    return UI[i:UI.index("</section>", i)]


def _titles(v):
    return [re.sub(r"<[^>]+>", "", t).strip() for t in re.findall(r'<div class="fh"><h2>(.*?)</h2>', _section(v))]


def test_menu_and_blocks_exact():
    assert re.findall(r'<a href="#(\w+)" data-v="\w+"[^>]*>([^<]+)</a>', UI) == [
        ("pages", "Quản lý Page"), ("queue", "Hàng chờ Đăng"), ("history", "Lịch sử"), ("settings", "Cài đặt")]
    assert _titles("history") == ["Bài đăng thành công", "Tất cả bài"], _titles("history")
    assert _titles("settings") == ["Token theo via", "Sức khỏe hệ thống", "Cài đặt chung", "Sao lưu &amp; khôi phục"], _titles("settings")


def test_removed_parts_gone_everywhere():
    for word in ("Cảnh báo dữ liệu Drive", "Clip - txt", "Clip - link theo ngày", "Nhật ký", "Thử bộ đọc txt",
                 "Tài nguyên máy", "Kiểm tra dữ liệu ban đầu", "File txt", "file txt"):
        assert word not in UI, word
    for code in ('data-fold="drive"', 'data-fold="qmatch"', 'data-fold="logs"', 'data-fold="trytxt"', 'data-fold="res"',
                 'data-fold="phase0"', "loadLogs", "loadRes", "loadChecks", "qNotes", "/api/logs?", "/api/resources",
                 "/api/phase0", "/api/test/drive", "/api/test/tokens", "/api/parse-txt", ".logWrap", "supInfo"):
        assert code not in UI, code
    assert not Path("app/phase0.py").exists() and not Path("app/txt_parser.py").exists()


def test_removed_endpoints_gone_and_rest_alive():
    from app.main import app  # chỉ đọc bảng route, không gọi API (không chạm DB thật)
    paths = {r.path for r in app.routes}
    for gone in ("/api/phase0", "/api/logs", "/api/resources", "/api/test/drive", "/api/test/tokens",
                 "/api/pages/import-drive", "/api/parse-txt"):
        assert gone not in paths, gone
    for keep in ("/api/links", "/api/auth/status", "/api/jobs/enqueue", "/api/health", "/api/backups", "/api/posted"):
        assert keep in paths, keep


def test_server_urls_hidden_and_not_editable():
    for x in ('id="log_upload_url"', 'id="update_manifest_url"', "LOG_UPLOAD_URL", "UPDATE_MANIFEST_URL", "'log_upload_url'"):
        assert x not in UI, x
    from app.main import EDITABLE_SETTINGS
    assert not {"log_upload_url", "update_manifest_url"} & EDITABLE_SETTINGS   # chỉ nằm trong config nội bộ


def test_general_settings_have_no_botcake_fields():
    import re
    card = UI[UI.index("Cài đặt chung"):UI.index('id="btnSaveSettings"')]
    assert "botcake" not in card.lower(), re.findall(r".{40}botcake.{40}", card, re.I)
    for k in ("botcake_verified", "botcake_channel", "botcake_verify_note"):
        assert f"'#{k}'" not in UI and f"'{k}'" not in UI, k
    from app.main import EDITABLE_SETTINGS
    assert not {"botcake_verified", "botcake_channel", "botcake_verify_note"} & EDITABLE_SETTINGS
    for k in ("meta_app_id", "graph_version", "drive_remote", "drive_path", "scan_interval_min",
              "time_windows", "auto_send_log_on_error", "ai_label_param"):
        assert k in EDITABLE_SETTINGS, k


if __name__ == "__main__":
    for n, f in list(globals().items()):
        if n.startswith("test_"):
            f()
            print("PASS", n)
