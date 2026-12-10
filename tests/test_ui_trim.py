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
    assert re.findall(r'<a href="#(\w+)" data-v="\w+"[^>]*>.*?<span class="nl">([^<]+)</span></a>', UI) == [
        ("pages", "Quản lý Page"), ("queue", "Hàng chờ Đăng"), ("history", "Lịch sử"), ("settings", "Cài đặt")]
    assert _titles("history") == ["Bài đăng thành công", "Tất cả bài"], _titles("history")
    assert _titles("settings") == ["Token theo via", "Cài đặt chung"], _titles("settings")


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
    for keep in ("/api/links", "/api/auth/status", "/api/jobs/enqueue", "/api/posted"):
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
    for k in ("graph_version", "drive_remote", "drive_path", "scan_interval_min",
              "time_windows", "auto_send_log_on_error", "ai_label_param"):
        assert k in EDITABLE_SETTINGS, k


def test_responsive_layout():
    """Giao diện co giãn: menu thu thành icon khi hẹp, ẩn cột phụ, bảng/ô nhập tự xuống dòng, không bề rộng cố định cho khối chính."""
    assert "@media (max-width:860px)" in UI and ".nav .nl{display:none}" in UI        # menu chỉ còn icon
    assert UI.count('class="ni"') == 4 and UI.count('class="nl"') == 4
    assert "@media (max-width:1100px)" in UI and "@media (max-width:640px)" in UI     # ẩn cột phụ / bảng thành khối
    assert "--side-w:clamp(" in UI and "max-width:1200px}" not in UI.split("Responsive (09/12/2026)")[1]
    assert "html,body{overflow-x:hidden}" in UI and "ResizeObserver" in UI
    assert '<td style="white-space:nowrap">' not in UI and 'style="width:185px' not in UI
    assert 'class="cAt"' in UI and 'class="cAct"' in UI and "data-lkdetail" in UI


def test_health_and_backup_sections_removed():
    """09/12/2026: bỏ hẳn Sức khỏe hệ thống + Sao lưu & khôi phục (giao diện, nút, endpoint, đèn sức khỏe trên thanh trên)."""
    for w in ("Sức khỏe", "Sao lưu", "khôi phục bản", "KHOI PHUC", "healthPill", "healthRows", "btnHealth", "loadHealth",
              "backupCard", "btnBackupNow", "bkSel", "btnRestore", "loadBackups", 'data-fold="health"', 'data-fold="backup"',
              "/api/health", "/api/backups", "health_level"):
        assert w not in UI, w
    from app.main import app as fa
    paths = {r.path for r in fa.routes}
    assert not {p for p in paths if p.startswith("/api/health") or p.startswith("/api/backups")}, paths
    from app import backup
    assert not hasattr(backup, "restore") and not hasattr(backup, "list_backups")


if __name__ == "__main__":
    for n, f in list(globals().items()):
        if n.startswith("test_"):
            f()
            print("PASS", n)
