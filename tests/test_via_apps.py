"""Meta App ID + App Secret RIÊNG cho từng via (09/12/2026). Meta giả lập, không gọi mạng.
Chạy: .venv\\Scripts\\python.exe -m tests.test_via_apps"""
import json
import tempfile
import time
from pathlib import Path

from app import auth
from app import config as cfg
from app import db
from app import meta_client as meta

TMP = Path(tempfile.mkdtemp(prefix="rap_viaapp_"))
cfg.PAGES_FILE = TMP / "pages.yaml"
cfg.TOKENS_FILE = TMP / "page_tokens.json"
cfg.APP_SECRET_FILE = TMP / "meta_app_secret.txt"
auth.VIA_APPS_FILE = TMP / "via_apps.json"
db.DB_PATH = TMP / "app.db"
db._initialized = False
SETTINGS = {**cfg.DEFAULT_SETTINGS, "meta_app_id": "", "graph_version": "v27.0"}
cfg.load_settings = lambda: dict(SETTINGS)

# 2 app thật khác nhau: app của via Lan và app của via Hoa
APPS = {"1111111111111111": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "2222222222222222": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"}
USER_APP = {"short-lan": "1111111111111111", "short-hoa": "2222222222222222"}   # token tạo trong app nào
ACC = {"long-lan": [("101", "Page Lan 1"), ("102", "Page Lan 2")], "long-hoa": [("201", "Page Hoa 1")]}
FUTURE = int(time.time()) + 80 * 86400
CALLS = []
BAD = {"error": {"message": "Error validating client secret.", "type": "OAuthException", "code": 1}}


def f_cred(app_id, secret, version, timeout):
    CALLS.append(("cred", app_id))
    return (200, {"access_token": "APPTOKEN", "token_type": "bearer"}) if APPS.get(app_id) == secret else (400, BAD)


def f_exchange(app_id, secret, short, version, timeout):
    CALLS.append(("exchange", app_id, secret))
    if APPS.get(app_id) != secret:
        return 400, BAD
    if USER_APP.get(short) != app_id:
        return 400, {"error": {"code": 1, "message": "Error validating application. Invalid application ID."}}
    return 200, {"access_token": short.replace("short", "long"), "expires_in": 5183944}


def f_debug(tok, app_id, secret, version, timeout):
    CALLS.append(("debug", app_id))
    if tok.startswith("long-"):
        return 200, {"data": {"app_id": app_id, "is_valid": True, "expires_at": FUTURE, "data_access_expires_at": FUTURE,
                              "scopes": list(auth.REQUIRED_SCOPES)}}
    pid = tok.split(":")[1]
    return 200, {"data": {"app_id": app_id, "profile_id": pid, "is_valid": True, "expires_at": 0,
                          "data_access_expires_at": FUTURE}}


def f_accounts(user_token, version, timeout):
    return 200, {"data": [{"id": pid, "name": n, "access_token": f"EAApage:{pid}", "tasks": ["CREATE_CONTENT"]}
                          for pid, n in ACC[user_token]]}


meta.app_credentials_check, meta.exchange_long_lived, meta.debug_token, meta.me_accounts = f_cred, f_exchange, f_debug, f_accounts


def setup():
    CALLS.clear()
    db.set_state("vias", "[]")
    db.set_state("via_apps_migrated", "x")
    for f in (cfg.TOKENS_FILE, auth.VIA_APPS_FILE):
        f.unlink(missing_ok=True)
    cfg.save_pages([{"drive_folder": f"{i}.{n}", "page_name": n, "page_id": "", "enabled": True, "slots": [1]}
                    for i, n in enumerate(["Page Lan 1", "Page Lan 2", "Page Hoa 1"], 1)], deleted=[], deleted_configs={})
    lan, hoa = auth.add_via("Nick Lan")["via"]["id"], auth.add_via("Nick Hoa")["via"]["id"]
    return lan, hoa


def test_1_two_vias_own_app_both_exchange_ok():
    lan, hoa = setup()
    assert auth.set_via_app(lan, "1111111111111111", APPS["1111111111111111"])["ok"]
    assert auth.set_via_app(hoa, "2222 2222 2222 2222", APPS["2222222222222222"])["ok"]   # khoảng trắng tự bỏ
    ra, rb = auth.exchange_and_import("short-lan", lan), auth.exchange_and_import("short-hoa", hoa)
    assert ra["ok"] and rb["ok"], (ra, rb)
    ex = [c for c in CALLS if c[0] == "exchange"]
    # mỗi via đổi token bằng ĐÚNG App ID + App Secret của via đó
    assert ex == [("exchange", "1111111111111111", APPS["1111111111111111"]),
                  ("exchange", "2222222222222222", APPS["2222222222222222"])]
    assert {c[1] for c in CALLS if c[0] == "debug"} == {"1111111111111111", "2222222222222222"}
    toks = cfg.load_tokens()
    assert set(toks) == {"101", "102", "201"}
    st = {v["name"]: v for v in auth.status()["vias"]}
    assert st["Nick Lan"]["app_id"] == "1111111111111111" and st["Nick Hoa"]["app_id"] == "2222222222222222"
    assert st["Nick Lan"]["pages"] == ["Page Lan 1", "Page Lan 2"] and st["Nick Hoa"]["pages"] == ["Page Hoa 1"]
    s = json.dumps(auth.status(), ensure_ascii=False)
    assert not any(sec in s for sec in APPS.values()) and "app_secret_set" in s   # secret không trả giao diện


def test_2_wrong_secret_only_breaks_that_via():
    lan, hoa = setup()
    assert auth.set_via_app(lan, "1111111111111111", APPS["1111111111111111"])["ok"]
    assert auth.set_via_app(hoa, "2222222222222222", APPS["2222222222222222"])["ok"]
    assert auth.exchange_and_import("short-lan", lan)["ok"]
    # Lưu app với secret sai: Meta báo "Error validating client secret" -> báo ở via Hoa, KHÔNG lưu
    r = auth.set_via_app(hoa, "2222222222222222", "c" * 32)
    assert not r["ok"] and "Nick Hoa" in r["message"] and "Error validating client secret" in r["message"]
    assert auth.via_app(hoa) == ("2222222222222222", APPS["2222222222222222"])     # giữ app đúng đang có
    # App ID + secret sai lọt vào file (vd sửa tay): đổi token via Hoa lỗi, via Lan giữ nguyên token
    apps = json.loads(auth.VIA_APPS_FILE.read_text(encoding="utf-8"))
    apps[hoa]["app_secret"] = "d" * 32
    auth.VIA_APPS_FILE.write_text(json.dumps(apps), encoding="utf-8")
    rb = auth.exchange_and_import("short-hoa", hoa)
    assert not rb["ok"] and rb["code"] == "EXCHANGE_FAILED" and "Nick Hoa" in rb["message"] \
        and "2222222222222222" in rb["message"]
    assert set(cfg.load_tokens()) == {"101", "102"}
    st = {v["name"]: v for v in auth.status()["vias"]}
    assert st["Nick Lan"]["page_count"] == 2 and not st["Nick Lan"]["problem"]


def test_3_token_from_other_app_is_explained():
    lan, hoa = setup()
    auth.set_via_app(lan, "1111111111111111", APPS["1111111111111111"])
    r = auth.exchange_and_import("short-hoa", lan)   # User token tạo bằng app của via Hoa
    assert not r["ok"] and "đúng app" in r["message"].lower()


def test_4_missing_app_blocks_only_that_via():
    lan, hoa = setup()
    auth.set_via_app(lan, "1111111111111111", APPS["1111111111111111"])
    r = auth.exchange_and_import("short-hoa", hoa)
    assert r["code"] == "NO_APP_ID" and "Nick Hoa" in r["message"]
    assert auth.exchange_and_import("short-lan", lan)["ok"]
    assert not auth.set_via_app(hoa, "abc", "x" * 32)["ok"]                      # App ID phải là số
    assert not auth.set_via_app(hoa, "2222222222222222", "")["ok"]               # chưa có secret
    # để trống secret = giữ secret cũ (cùng App ID)
    assert auth.set_via_app(hoa, "2222222222222222", APPS["2222222222222222"])["ok"]
    assert auth.set_via_app(hoa, "2222222222222222", "")["ok"]
    assert auth.via_app(hoa)[1] == APPS["2222222222222222"]


def test_5_upgrade_copies_old_shared_app_to_existing_vias_once():
    lan, hoa = setup()
    db.set_state("via_apps_migrated", "")
    SETTINGS["meta_app_id"] = "1111111111111111"
    cfg.APP_SECRET_FILE.write_text(APPS["1111111111111111"], encoding="utf-8")
    try:
        assert auth.via_app(lan) == ("1111111111111111", APPS["1111111111111111"])   # via cũ không bị ngừng
        assert auth.via_app(hoa)[0] == "1111111111111111"
        assert not cfg.APP_SECRET_FILE.exists()                                     # file App Secret chung đã bỏ
        new = auth.add_via("Nick Mới")["via"]["id"]
        assert auth.via_app(new) == ("", "")                                         # via mới phải nhập app riêng
    finally:
        SETTINGS["meta_app_id"] = ""
        cfg.APP_SECRET_FILE.unlink(missing_ok=True)


def test_6_delete_via_removes_its_app_and_log_scrub():
    lan, hoa = setup()
    auth.set_via_app(lan, "1111111111111111", APPS["1111111111111111"])
    auth.set_via_app(hoa, "2222222222222222", APPS["2222222222222222"])
    from app import logsend
    out = logsend.scrub("secret=" + APPS["2222222222222222"])
    assert APPS["2222222222222222"] not in out
    auth.delete_via(hoa)
    assert hoa not in json.loads(auth.VIA_APPS_FILE.read_text(encoding="utf-8"))


def test_7_general_settings_have_no_app_id():
    ui = Path("app/static/index.html").read_text(encoding="utf-8")
    card = ui[ui.index("Cài đặt chung"):ui.index('id="btnSaveSettings"')]
    assert 'id="meta_app_id"' not in ui and "Meta App ID" not in card
    assert "'meta_app_id'" not in ui
    from app.main import EDITABLE_SETTINGS
    assert "meta_app_id" not in EDITABLE_SETTINGS
    assert "data-viaappid" in ui and "data-viasec" in ui and "data-viaapp=" in ui and "/api/vias/app" in ui
    assert "via_apps.json" in Path(".gitignore").read_text(encoding="utf-8")
    assert "via_apps" in Path("desktop/stage_program.js").read_text(encoding="utf-8")


if __name__ == "__main__":
    n = 0
    for name, fn in [(k, v) for k, v in globals().items() if k.startswith("test_")]:
        fn()
        print("PASS", name)
        n += 1
    print(f"{n} test PASS")
