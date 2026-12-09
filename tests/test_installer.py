"""Bản cài đặt Setup ReelsAutoPoster.exe: shortcut, thư mục cố định, cập nhật giữ dữ liệu, gỡ xóa sạch.
Chạy:  .venv\Scripts\python.exe -m tests.test_installer"""
import json
import subprocess
from pathlib import Path

D = Path("desktop")


def test_nsis_config():
    b = json.loads((D / "package.json").read_text(encoding="utf-8"))["build"]
    n = b["nsis"]
    assert b["win"]["target"][0]["target"] == "nsis" and n["artifactName"] == "Setup ReelsAutoPoster.exe"
    assert n["createDesktopShortcut"] == "always" and n["createStartMenuShortcut"] and not n["perMachine"]
    assert {"from": "build/program", "to": "program"} in b["extraResources"]


def test_uninstall_cleans_but_update_keeps_data():
    nsh = (D / "installer.nsh").read_text(encoding="utf-8")
    i = nsh.index("${ifNot} ${isUpdated}")
    for x in ('RMDir /r "$LOCALAPPDATA\ReelsAutoPoster"', 'RMDir /r "$APPDATA\Reels Auto Poster"', "local.reelsautoposter"):
        assert nsh.index(x) > i, x       # chỉ xóa khi gỡ thật, không xóa khi cập nhật


def test_shell_keeps_user_data_and_autostart():
    js = (D / "main.js").read_text(encoding="utf-8")
    assert "USER_DATA_ITEMS = ['config', 'data', 'backup', 'exports']" in js
    sync = js[js.index("function syncProgram"):js.index("function legacyCandidates")]
    assert "USER_DATA_ITEMS" not in sync and "'config'" not in sync.split("config-defaults")[0]
    assert "if (!exists(path.join(ROOT, 'config', f)))" in sync      # cấu hình đã lưu không bị ghi đè
    assert "cmpVer(neu, cur) < 0" in sync                           # bản Cập nhật trong app mới hơn thì giữ
    assert "setLoginItemSettings" in js and "'Chạy cùng Windows'" in js and "--hidden" in js


def test_stage_has_no_secrets():
    subprocess.run(["node", "stage_program.js"], cwd=D, check=True, capture_output=True)
    out = D / "build" / "program"
    names = {p.name for p in out.rglob("*")}
    for bad in ("page_tokens.json", "meta_app_secret.txt", "settings.yaml", "pages.yaml", "app.db"):
        assert bad not in names, bad
    assert (out / "app" / "main.py").exists() and (out / "boot.py").exists() and (out / "BUILD_ID").exists()


if __name__ == "__main__":
    for n, f in list(globals().items()):
        if n.startswith("test_"):
            f()
            print("PASS", n)
