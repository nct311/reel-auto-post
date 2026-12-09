"""Kiểm tra nhanh Phase 0: chạy bằng  .venv\\Scripts\\python.exe -m tests.test_phase0"""
import pathlib
import re

from app.logs import mask_secrets
from app.rclone_client import ALLOWED_SUBCOMMANDS, RcloneError, _run, classify_top_folders

SKIP = [".log-tool", ".raw", "1.Ảnh Mẫu", "2.Template", "3.Hướng dẫn tạo outfit", "Huong dan FreeTraffic"]
DRIVE = [".log-tool", ".raw", "1.Ảnh Mẫu", "10.Quý Cô Phối Đồ", "11.Tiệm Nàng Xinh", "12.Tủ Đồ Nàng Thơ",
         "13.Girl Chanh Sả", "14. Phối gì hôm nay", "15. Mặc gì cũng xinh", "16. Her Daily look",
         "16. Mặc Gì Đây", "17. Lan Ngọc Daily", "2.Template", "3.Hướng dẫn tạo outfit", "5.Nàng mặc đẹp",
         "6.Phối Sao Cho Đẹp", "7.Tủ Đồ Có Gu", "8.Chị Em Phối Đồ", "9.Nàng Sang Chảnh", "Huong dan FreeTraffic"]


def test_classify():
    r = classify_top_folders([{"Name": n, "IsDir": True, "ID": n} for n in DRIVE], SKIP)
    names = [p["page_name"] for p in r["pages"]]
    assert len(r["pages"]) == 14, names
    assert names[0] == "Nàng mặc đẹp" and "Phối gì hôm nay" in names
    assert set(r["duplicate_numbers"]) == {"16"}
    assert len(r["skipped"]) == 6


def test_mask():
    s = 'GET /me?fields=id&access_token=EAABsecret123 {"token": "abc"} EAAB' + "x" * 30
    out = mask_secrets(s)
    assert "EAABsecret123" not in out and '"abc"' not in out and "x" * 30 not in out, out


def test_blocked_commands():
    assert ALLOWED_SUBCOMMANDS == {"lsjson", "copy", "version"}
    for bad in ("sync", "mount", "delete", "purge"):
        try:
            _run([bad, "x:y"], 5)
        except RcloneError as e:
            assert e.code == "RCLONE_CMD_BLOCKED"
        else:
            raise AssertionError(bad)


def test_no_forbidden_rclone_usage_in_code():
    # FR-02: code không gọi rclone sync / rclone mount
    pat = re.compile(r"rclone\s+(sync|mount)|\[\s*[\"'](sync|mount)[\"']")
    for f in pathlib.Path("app").rglob("*.py"):
        assert not pat.search(f.read_text(encoding="utf-8")), f


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("PASS", name)
