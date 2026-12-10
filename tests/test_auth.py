"""Token Page dài hạn: đổi token 2 bước + debug_token + CREATE_CONTENT, phân loại lỗi 190. Không gọi Meta thật.
Chạy: .venv\\Scripts\\python.exe -m tests.test_auth"""
import io
import json
import logging
import shutil
import tempfile
import time
from pathlib import Path

from app import auth
from app import config as cfg
from app import db
from app import meta_client as meta
from app.logs import log

TMP = Path(tempfile.mkdtemp(prefix="rap_auth_"))
cfg.PAGES_FILE = TMP / "pages.yaml"
cfg.TOKENS_FILE = TMP / "page_tokens.json"
cfg.APP_SECRET_FILE = TMP / "meta_app_secret.txt"
auth.VIA_APPS_FILE = TMP / "via_apps.json"   # không đụng config thật
db.DB_PATH = TMP / "app.db"
db._initialized = False
_real = cfg.load_settings
cfg.load_settings = lambda: {**_real(), "meta_app_id": "999", "graph_version": "v27.0"}

SECRET = "appsecretabcdef123456"
SHORT, LONG = "EAAshortUSERtoken000000000001", "EAAlongUSERtoken0000000000002"
PT = {"111": "EAApage111tokenXXXXXXXXXXXXXX", "222": "EAApage222tokenXXXXXXXXXXXXXX",
      "333": "EAApage333tokenXXXXXXXXXXXXXX", "444": "EAApage444tokenXXXXXXXXXXXXXX"}
CALLS = []
FUTURE = int(time.time()) + 80 * 86400


def accounts():
    return [
        {"id": "111", "name": "Chị Em Phối Đồ", "access_token": PT["111"], "tasks": ["ANALYZE", "CREATE_CONTENT", "MODERATE"]},
        {"id": "222", "name": "Tủ Đồ Có Gu", "access_token": PT["222"], "tasks": ["ANALYZE", "MODERATE"]},
        {"id": "333", "name": "Nàng Mặc Đẹp", "access_token": PT["333"], "tasks": ["CREATE_CONTENT"]},
        {"id": "444", "name": "Page Lạ", "access_token": PT["444"], "tasks": ["CREATE_CONTENT"]},
    ]


DEBUG = {}


def f_exchange(app_id, secret, short, version, timeout):
    CALLS.append(("exchange", app_id, secret == SECRET, short == SHORT))
    if short != SHORT:
        return 400, {"error": {"code": 190, "message": "Error validating access token: Session has expired"}}
    return 200, {"access_token": LONG, "token_type": "bearer", "expires_in": 5183944}


def f_accounts(user_token, version, timeout):
    CALLS.append(("accounts", user_token == LONG))
    return 200, {"data": accounts()}


def f_debug(tok, app_id, secret, version, timeout):
    CALLS.append(("debug", tok))
    if tok == LONG:  # User token dài hạn: đủ 4 quyền
        return 200, {"data": {"app_id": "999", "type": "USER", "is_valid": True, "expires_at": FUTURE,
                              "data_access_expires_at": FUTURE, "scopes": list(auth.REQUIRED_SCOPES) + ["public_profile"]}}
    pid = next(k for k, v in PT.items() if v == tok)
    d = {"app_id": "999", "type": "PAGE", "profile_id": pid, "is_valid": True, "expires_at": 0,
         "data_access_expires_at": FUTURE}
    d.update(DEBUG.get(pid, {}))
    return 200, {"data": d}


meta.exchange_long_lived, meta.me_accounts, meta.debug_token = f_exchange, f_accounts, f_debug


def setup():
    CALLS.clear()
    DEBUG.clear()
    db.set_state("vias", "[]")
    for k in ("111", "222", "333", "444"):
        db.set_state("token_meta:" + k, "")
    db.set_state("via_apps_migrated", "x")
    for f in (cfg.TOKENS_FILE, cfg.APP_SECRET_FILE, auth.VIA_APPS_FILE):
        f.unlink(missing_ok=True)
    cfg.save_pages([
        {"drive_folder": "8.Chị Em Phối Đồ", "page_name": "Chị Em Phối Đồ", "page_id": "111", "enabled": True, "slots": [1, 2]},
        {"drive_folder": "7.Tủ Đồ Có Gu", "page_name": "Tủ Đồ Có Gu", "page_id": "222", "enabled": True, "slots": [1, 2]},
        {"drive_folder": "3.Nàng Mặc Đẹp", "page_name": "Nàng  Mặc đẹp", "page_id": "", "enabled": True, "slots": [1, 2]},
        {"drive_folder": "5.Không Có Quyền", "page_name": "Không Có Quyền", "page_id": "", "enabled": True, "slots": [1]},
    ], deleted=[], deleted_configs={})


def give_app(app_id="999", secret=None):
    """Via 1 (tự tạo như khi chủ shop bấm đổi token lần đầu) có App ID + App Secret riêng."""
    if not auth.load_vias():
        auth.add_via("Via 1")
    return auth.set_via_app(auth.load_vias()[0]["id"], app_id, secret or SECRET, check=False)


def by_folder(r):
    return {x["drive_folder"]: x for x in r["results"]}


def test_1_needs_app_id_secret_and_token():
    setup()
    r = auth.exchange_and_import(SHORT)
    assert not r["ok"] and r["code"] == "NO_APP_ID" and "Via 1" in r["message"] and "Lưu app" in r["message"]
    # file App Secret chung cũ: chỉ chép 1 lần sang via đã có rồi XÓA file (chốt 10/12/2026)
    cfg.APP_SECRET_FILE.write_text(SECRET, encoding="utf-8")
    assert auth.via_app(auth.load_vias()[0]["id"]) == ("999", SECRET) and not cfg.APP_SECRET_FILE.exists()
    auth.add_via("Via mới")
    assert auth.via_app(auth.load_vias()[1]["id"]) == ("", "")             # via mới không dùng app chung
    auth.delete_via(auth.load_vias()[1]["id"])
    assert give_app()["ok"]
    assert auth.exchange_and_import("")["code"] == "NO_USER_TOKEN"
    assert not CALLS


def test_2_two_step_exchange_and_verification():
    setup()
    give_app()
    r = auth.exchange_and_import("  " + SHORT + " ")
    assert r["ok"], r
    # bước 1 dùng App Secret + short token, bước 2 dùng LONG-lived user token (không dùng short)
    assert CALLS[0] == ("exchange", "999", True, True) and CALLS[1] == ("debug", LONG) and CALLS[2] == ("accounts", True)
    res = by_folder(r)
    assert res["8.Chị Em Phối Đồ"]["ok"] and res["8.Chị Em Phối Đồ"]["code"] == "TOKEN_LONG_LIVED"
    # thiếu CREATE_CONTENT -> báo tên Page + thiếu quyền, không lưu, không gọi debug_token
    t = res["7.Tủ Đồ Có Gu"]
    assert not t["ok"] and t["code"] == "MISSING_CREATE_CONTENT" and "Tủ Đồ Có Gu" in t["message"] \
        and "CREATE_CONTENT" in t["message"]
    assert ("debug", PT["222"]) not in CALLS
    # tự điền page_id theo tên (khớp đúng 1 Page chưa có ID, không phân biệt hoa thường / khoảng trắng)
    assert res["3.Nàng Mặc Đẹp"]["ok"] and res["3.Nàng Mặc Đẹp"]["filled_id"]
    assert {p["drive_folder"]: p["page_id"] for p in cfg.load_pages()}["3.Nàng Mặc Đẹp"] == "333"
    assert r["unmatched"] == [{"page_id": "444", "name": "Page Lạ"}]
    saved = json.loads(cfg.TOKENS_FILE.read_text(encoding="utf-8"))
    assert saved == {"111": PT["111"], "333": PT["333"]}
    assert LONG not in cfg.TOKENS_FILE.read_text(encoding="utf-8") and LONG not in json.dumps(r)  # không lưu user token
    assert not any(v in json.dumps(r, ensure_ascii=False) for v in PT.values())  # không trả token về giao diện


def test_3_short_lived_page_token_is_rejected():
    setup()
    give_app()
    DEBUG["111"] = {"expires_at": int(time.time()) + 3600}
    r = auth.exchange_and_import(SHORT)
    t = by_folder(r)["8.Chị Em Phối Đồ"]
    assert not t["ok"] and t["code"] == "TOKEN_SHORT_LIVED" and "token ngắn hạn, làm lại bước đổi token" in t["message"].lower()
    assert "111" not in cfg.load_tokens()


def test_4_other_checks_from_debug_token():
    setup()
    give_app()
    DEBUG["111"] = {"is_valid": False, "error": {"message": "bad"}}
    DEBUG["333"] = {"app_id": "12345"}
    r = by_folder(auth.exchange_and_import(SHORT))
    assert r["8.Chị Em Phối Đồ"]["code"] == "TOKEN_NOT_VALID" and r["3.Nàng Mặc Đẹp"]["code"] == "TOKEN_OTHER_APP"
    assert not r["3.Nàng Mặc Đẹp"]["filled_id"] and cfg.load_tokens() == {}
    assert {p["drive_folder"]: p["page_id"] for p in cfg.load_pages()}["3.Nàng Mặc Đẹp"] == ""


def test_5_expired_short_user_token_message():
    setup()
    give_app()
    r = auth.exchange_and_import("EAAold")
    assert not r["ok"] and r["code"] == "EXCHANGE_FAILED" and "Graph API Explorer" in r["message"]


def test_6_page_token_info_levels():
    setup()
    give_app()
    auth.exchange_and_import(SHORT)
    pages = {p["drive_folder"]: p for p in cfg.load_pages()}
    ok = auth.page_token_info(pages["8.Chị Em Phối Đồ"])
    assert ok["level"] == "OK" and ok["long_lived"] and ok["days_left"] >= 79
    assert auth.page_token_info(pages["7.Tủ Đồ Có Gu"])["level"] == "NONE"
    m = auth.token_meta("111")
    m["data_access_expires_at"] = int(time.time()) + 5 * 86400
    db.set_state("token_meta:111", json.dumps(m))
    w = auth.page_token_info(pages["8.Chị Em Phối Đồ"])
    assert w["level"] == "WARN" and "Quyền đọc dữ liệu" in w["message"] and "đăng nhập lại" in w["message"]
    m["data_access_expires_at"] = int(time.time()) - 86400
    db.set_state("token_meta:111", json.dumps(m))
    e = auth.page_token_info(pages["8.Chị Em Phối Đồ"])
    assert e["level"] == "ERROR" and "90 ngày" in e["message"] and "cấp lại" in e["message"]
    # token dán tay kiểu cũ (không có meta dài hạn) -> cảnh báo
    cfg.save_tokens({**cfg.load_tokens(), "222": "EAAoldmanualXXXXXXXXXXXXXXXX"})
    assert auth.page_token_info(pages["7.Tủ Đồ Có Gu"])["level"] == "WARN"


def test_7_error_190_reasons_are_specific():
    R = meta.token_error_reason
    assert R({"code": 190, "error_subcode": 460, "message": "The session has been invalidated because the user changed their password"})[0] == "TOKEN_PASSWORD_CHANGED"
    assert R({"code": 190, "error_subcode": 458, "message": "Error validating access token: The user has not authorized application 999."})[0] == "TOKEN_APP_REMOVED"
    assert R({"code": 190, "message": "The user must be an administrator, editor, or moderator of the page"})[0] == "TOKEN_ROLE_LOST"
    assert R({"code": 190, "message": "Data access has expired for this user"})[0] == "TOKEN_DATA_ACCESS_EXPIRED"
    assert R({"code": 190, "error_subcode": 463, "message": "Session has expired"})[0] == "TOKEN_EXPIRED"
    code, msg = R({"code": 190, "message": "Malformed"})
    assert code == "TOKEN_INVALID" and "đổi token" in msg
    for c in ("TOKEN_PASSWORD_CHANGED", "TOKEN_APP_REMOVED", "TOKEN_ROLE_LOST"):
        assert "hết hạn" not in dict([R({"error_subcode": 460, "message": ""}), R({"error_subcode": 458, "message": ""}),
                                     R({"message": "role"})])[c]


def test_8_manual_token_paste_blocked_and_logs_masked():
    src = Path("app/main.py").read_text(encoding="utf-8")
    assert "Không dán token Page trực tiếp nữa" in src and "/api/auth/exchange" in src
    buf = io.StringIO()
    h = logging.StreamHandler(buf)
    from app.logs import _MaskFilter
    h.addFilter(_MaskFilter())
    log.addHandler(h)
    try:
        log.warning("url ?client_secret=%s&fb_exchange_token=%s&input_token=%s", SECRET, SHORT, PT["111"])
    finally:
        log.removeHandler(h)
    out = buf.getvalue()
    assert SECRET not in out and SHORT not in out and PT["111"] not in out
    ui = Path("app/static/index.html").read_text(encoding="utf-8")
    assert 'id="pmTok"' not in ui
    import re
    # App Secret chỉ nhập ở dòng từng via: ô password, không tự điền, không bao giờ trả lại giao diện
    secs = [i for i in re.findall(r"<input[^>]*>", ui) if "secret" in i.lower()]
    assert len(secs) == 1 and 'type="password"' in secs[0] and "data-viasec" in secs[0] and 'autocomplete="new-password"' in secs[0]


if __name__ == "__main__":
    n = 0
    try:
        for name, fn in [(k, v) for k, v in globals().items() if k.startswith("test_")]:
            fn()
            n += 1
            print("PASS", name)
        print(f"{n} test PASS")
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
