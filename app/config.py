"""Đọc / ghi cấu hình local trong config/. Ghi kiểu nguyên tử (NFR-08)."""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any

import yaml

from .version import VERSION

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / "config"
# RAP_LOG_DIR: test đặt thư mục log tạm, không ghi log giả vào Nhật ký thật của chủ shop
LOG_DIR = Path(os.environ["RAP_LOG_DIR"]) if os.environ.get("RAP_LOG_DIR") else ROOT / "logs"

SETTINGS_FILE = CONFIG_DIR / "settings.yaml"
PAGES_FILE = CONFIG_DIR / "pages.yaml"
TOKENS_FILE = CONFIG_DIR / "page_tokens.json"   # PAGE_TOKENS_JSON
APP_SECRET_FILE = CONFIG_DIR / "meta_app_secret.txt"  # CŨ (trước 10/12/2026): chỉ đọc 1 lần để chép sang từng via rồi xóa
FAQ_FILE = CONFIG_DIR / "faq.yaml"
CATEGORIES_FILE = CONFIG_DIR / "categories.yaml"

DEFAULT_SETTINGS: dict[str, Any] = {
    "app_version": VERSION,
    "port": 8765,
    "timezone": "Asia/Ho_Chi_Minh",
    "dry_run": True,
    "first_run_completed": False,
    "first_run_cutoff": "2026-12-10",  # lần chạy đầu: folder có ngày <= ngày này tự đánh dấu Đã đăng
    "drive_remote": "muse-drive",
    "drive_path": "FreeTraffic",
    "scan_interval_min": 3,
    "scan_fast_sec": 45,   # quét nhanh clip mới trong .done (30-60 giây)
    # đăng qua trình duyệt để có giỏ hàng (Page tự bật): chờ gợi ý giỏ tối đa N giây, khung đăng Reel của Page
    "browser_cart_wait_sec": 60,
    "browser_reel_url": "https://business.facebook.com/latest/reels_composer/?asset_id={page_id}",
    "browser_entry": "facebook",         # 16/12/2026: facebook.com > tư cách Page > Tạo thước phim ("business" = cách cũ)
    "browser_upload_wait_sec": 900,      # chờ video tải lên xong 100% trước khi làm bước tiếp
    "browser_headless": False,
    "browser_link_name": "Link giảm 20%",   # tên hiển thị biểu ngữ sản phẩm (ô Tên liên kết)
    "skip_folders": [".log-tool", ".raw", "1.Ảnh Mẫu", "2.Template",
                     "3.Hướng dẫn tạo outfit", "Huong dan FreeTraffic"],
    "meta_app_id": "",
    "graph_version": "v27.0",
    "botcake_mode": "EXPORT_ONLY",
    "botcake_verified": False,
    "botcake_channel": "",
    "botcake_verify_note": "Chưa kiểm chứng",
    "log_upload_url": "",
    "update_manifest_url": "",
    "command_timeout_sec": 120,
    "retry_max_attempts": 3,
    "comment_not_ready_delays_sec": [30, 60, 120, 300, 600],  # Reel vừa lên chưa nhận comment: chờ rồi thử lại
    "retry_delays_min": [1, 5, 15],
    "retry_jitter_sec": 60,
    "rate_limit_pause_min": 60,
    "posting_stuck_min": 15,
    "jitter_min": 10,
    "jitter_max": 25,
    "ai_label_param": True,
    "post_id_poll_times": 6,
    "post_id_poll_sec": 10,
    "time_windows": {"morning": "07:30-10:00", "evening": "19:00-21:30"},
    "health_interval_min": 5,
    "heartbeat_sec": 60,
    "disk_warn_gb": 5,
    "disk_stop_gb": 2,
    "temp_file_max_age_min": 60,
    "auto_send_log_on_error": False,  # mục 13: mặc định TẮT
}


def atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _read_yaml(path: Path) -> Any:
    if not path.exists():
        return None
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def _dump_yaml(data: Any) -> str:
    return yaml.safe_dump(data, allow_unicode=True, sort_keys=False)


# ---------- settings ----------
def load_settings() -> dict[str, Any]:
    data = _read_yaml(SETTINGS_FILE) or {}
    merged = dict(DEFAULT_SETTINGS)
    merged.update(data)
    merged["app_version"] = VERSION  # phiên bản luôn lấy từ chương trình đang chạy, không từ file cấu hình
    return merged


def update_settings(changes: dict[str, Any]) -> dict[str, Any]:
    """Chỉ cập nhật các khóa được truyền vào, giữ nguyên phần còn lại của file."""
    current = _read_yaml(SETTINGS_FILE) or {}
    current.update(changes)
    header = "# Cài đặt Hệ thống - Reels Auto Poster (ghi bởi app)\n"
    atomic_write_text(SETTINGS_FILE, header + _dump_yaml(current))
    return load_settings()


# ---------- pages ----------
def load_pages() -> list[dict[str, Any]]:
    data = _read_yaml(PAGES_FILE) or {}
    return list(data.get("pages") or [])


def load_deleted_pages() -> list[str]:
    data = _read_yaml(PAGES_FILE) or {}
    return list(data.get("deleted") or [])


def load_deleted_page_configs() -> dict[str, Any]:
    data = _read_yaml(PAGES_FILE) or {}
    return dict(data.get("deleted_configs") or {})


def save_pages(pages: list[dict[str, Any]], deleted: list[str] | None = None,
               deleted_configs: dict[str, Any] | None = None) -> None:
    if deleted is None:
        deleted = load_deleted_pages()
    if deleted_configs is None:
        deleted_configs = load_deleted_page_configs()
    deleted_configs = {k: v for k, v in deleted_configs.items() if k in deleted}
    header = (
        "# pages.yaml - 1 folder Page trên Drive = 1 Fanpage (mục 5).\n"
        "# drive_folder / page_name do app tự điền từ quét Drive. Chỉ cần dán page_id.\n"
        "# slots: [1] = chỉ sáng, [2] = chỉ tối, [1, 2] = cả hai.\n"
        "# deleted: Page đã Xóa trong app (quét thường không thêm lại); deleted_configs: cấu hình cũ để Khôi phục.\n"
    )
    atomic_write_text(PAGES_FILE, header + _dump_yaml(
        {"pages": pages, "deleted": deleted, "deleted_configs": deleted_configs}))


def page_name_from_folder(folder: str) -> str:
    import re
    m = re.match(r"^\s*\d+\s*\.\s*(.+?)\s*$", folder)
    return m.group(1) if m else folder


def new_page_entry(drive_folder: str, page_name: str) -> dict[str, Any]:
    return {
        "drive_folder": drive_folder,
        "page_name": page_name,
        "page_id": "",
        "enabled": True,
        "slots": [1, 2],
        "botcake_enabled": True,
        "category": "thoi_trang_nu",
    }


# ---------- tokens (bí mật: không bao giờ log, không trả về giao diện) ----------
def load_tokens() -> dict[str, str]:
    if not TOKENS_FILE.exists():
        return {}
    with open(TOKENS_FILE, encoding="utf-8") as f:
        data = json.load(f) or {}
    return {str(k): str(v) for k, v in data.items() if not str(k).startswith("_") and v}


def save_tokens(tokens: dict[str, str]) -> None:
    atomic_write_text(TOKENS_FILE, json.dumps(tokens, ensure_ascii=False, indent=2))


def load_app_secret() -> str:
    """CHỈ dùng khi nâng cấp: đọc App Secret chung cũ (biến môi trường META_APP_SECRET hoặc file
    config/meta_app_secret.txt) để chép sang via đã có. Đổi token luôn dùng secret của từng via (auth.via_app)."""
    v = os.environ.get("META_APP_SECRET", "").strip()
    if v:
        return v
    if APP_SECRET_FILE.exists():
        for line in APP_SECRET_FILE.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                return line
    return ""


# ---------- faq / categories ----------
def load_faq() -> Any:
    return _read_yaml(FAQ_FILE)


def load_categories() -> Any:
    return _read_yaml(CATEGORIES_FILE)
