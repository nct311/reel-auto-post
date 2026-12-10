"""Key Botcake Public API theo từng Page + chỉ endpoint có trong OpenAPI botcake.yaml. HTTP giả lập, không gọi mạng.
Chạy: .venv\Scripts\python.exe -m tests.test_botcake_api"""
import io
import json
import re
import shutil
import tempfile
import urllib.error
from pathlib import Path

from app import botcake_api as bc
from app import db
from app.logs import mask_secrets

TMP = Path(tempfile.mkdtemp(prefix="rap_bc_"))
db.DB_PATH = TMP / "app.db"
db._initialized = False
bc.TOKENS_FILE = TMP / "botcake_tokens.json"
CALLS = []
REPLY = {}


class Resp(io.BytesIO):
    def __init__(self, status, body):
        super().__init__(json.dumps(body).encode())
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def fake_urlopen(req, timeout=0):
    CALLS.append((req.get_method(), req.full_url, dict(req.header_items()), req.data))
    status, body = REPLY.get(req.full_url, (200, {"success": True, "keywords": []}))
    if status not in (200, 201):
        raise urllib.error.HTTPError(req.full_url, status, "x", {}, io.BytesIO(json.dumps(body).encode()))
    return Resp(status, body)


bc.urllib.request.urlopen = fake_urlopen
PID, KEY = "1261999110338418", "bc_test_key_123456"
UTOK = "bc_user_token_987654321"
URL = f"https://botcake.io/api/public_api/v1/pages/{PID}/keywords"


def test_1_check_uses_get_keywords_with_access_token_header():
    REPLY[URL] = (200, {"success": True, "keywords": [{"id": 1}, {"id": 2}]})
    r = bc.check_key(PID, KEY)
    assert r["ok"] and r["keyword_count"] == 2
    m, url, h, data = CALLS[-1]
    assert m == "GET" and url == URL and data is None
    assert {k.lower(): v for k, v in h.items()}["access-token"] == KEY


def test_2_save_only_when_key_valid_and_never_exposed():
    REPLY[URL] = (401, {"success": False, "message": "invalid token"})
    r = bc.save_key(PID, "wrong_key_000000")
    assert not r["ok"] and r["code"] == "BOTCAKE_AUTH" and not bc.load_keys()
    REPLY[URL] = (200, {"success": False})
    assert not bc.save_key(PID, KEY)["ok"] and not bc.load_keys()     # 200 nhưng không success -> không lưu
    REPLY[URL] = (200, {"success": True, "keywords": []})
    assert bc.save_key(PID, KEY)["ok"] and bc.key_for(PID) == KEY
    info = bc.page_key_info(PID)
    assert info["has_key"] and info["ok"] and KEY not in json.dumps(info)
    assert not bc.save_key("", KEY)["ok"]                              # Page chưa có page_id
    assert KEY not in mask_secrets(f'header access-token={KEY} {{"access-token": "{KEY}"}}')


def test_3_keys_are_per_page():
    other = "1000000000000001"
    REPLY[f"https://botcake.io/api/public_api/v1/pages/{other}/keywords"] = (200, {"success": True, "keywords": []})
    assert bc.save_key(other, "bc_other_key_9999")["ok"]
    assert bc.key_for(PID) == KEY and bc.key_for(other) == "bc_other_key_9999"
    assert bc.delete_key(other)["ok"] and not bc.key_for(other) and bc.key_for(PID) == KEY


def test_4_only_documented_endpoints():
    """Chỉ list_keywords, create_flow, create_keyword (lệnh mới), set_keyword_status; không dùng lệnh deprecated."""
    REPLY.clear()
    REPLY[f"{bc.BASE}/{PID}/flows"] = (201, {"success": True, "data": {"flow_id": 77, "name": "x"}})
    REPLY[URL] = (201, {"success": True, "data": {"id": 901, "active": False}})
    REPLY[f"{URL}/901/status"] = (200, {"success": True, "data": {"id": 901, "active": True}})
    bc._save_user_token(UTOK)
    assert bc.create_flow(PID, KEY, "Váy 9.12.2", "Dạ link", "Mua ngay", "https://s.shopee.vn/A") == "77"
    m, url, h, data = CALLS[-1]
    body = json.loads(data)
    assert m == "POST" and url.endswith("/flows") and "send_method" not in body
    assert body["blocks"][0]["cards"][0]["buttons"][0] == {"type": "url", "title": "Mua ngay", "url": "https://s.shopee.vn/A"}
    assert h.get("Access-token") == KEY and h.get("User-access-token") == UTOK   # create_flow: pageToken + userToken
    assert bc.create_keyword(PID, KEY, ["váy dài"], "77") == "901"
    m, url, h, data = CALLS[-1]
    assert "User-access-token" not in h                                       # keyword: chỉ key Page
    assert url == URL and json.loads(data) == {"match_type": "contains", "phrases": ["váy dài"], "flow_id": 77,
                                               "audience": "customer", "repeat": "always"}
    bc.set_keyword_active(PID, KEY, "901")
    m, url, h, data = CALLS[-1]
    assert url == URL + "/901/status" and json.loads(data) == {"active": True}
    # 200 thay vì 201 khi tạo -> KHÔNG coi là thành công
    REPLY[f"{bc.BASE}/{PID}/flows"] = (200, {"success": True, "data": {"flow_id": 78}})
    try:
        bc.create_flow(PID, KEY, "n", "t", "Mua ngay", "https://s.shopee.vn/A")
        raise AssertionError("200 phải bị từ chối")
    except bc.BotcakeError as e:
        assert e.code == "BOTCAKE_HTTP_200"
    # lỗi dạng envelope -> mã lỗi = error_code của Botcake
    REPLY[URL] = (422, {"success": False, "error_code": "keyword_limit_reached", "message": "300",
                        "llm_hint": "", "retryable": False})
    try:
        bc.create_keyword(PID, KEY, ["a"], "77")
        raise AssertionError("phải lỗi")
    except bc.BotcakeError as e:
        assert e.code == "keyword_limit_reached" and e.http_status == 422
    src = Path("app/botcake_api.py").read_text(encoding="utf-8")
    paths = set(re.findall(r'_request\("(?:GET|POST)", page_id, f?"([^"]+)"', src))
    assert paths == {"keywords", "flows", "keywords/{keyword_id}/status"}, paths
    assert "keywords/create" not in src.split('"""', 2)[2] and "keywords/update" not in src.split('"""', 2)[2]



def test_5_user_token_for_create_flow():
    """Tài liệu: create_flow security [pageToken + userToken]; list_pages chỉ userToken. Token không lộ ra log / UI."""
    REPLY.clear()
    CALLS.clear()
    bc._save_keys({PID: KEY})
    bc._save_user_token(None)
    try:
        bc.create_flow(PID, KEY, "x", "y", "Mua", "https://s.shopee.vn/A")
        raise AssertionError("phải báo thiếu user token")
    except bc.BotcakeError as e:
        assert e.code == "user_token_required" and "Cài đặt" in e.message
    assert CALLS == []                                                        # thiếu token: không gọi Botcake
    pages_url = f"{bc.BASE}?limit=100"
    REPLY[pages_url] = (401, {"success": False, "error_code": "invalid_token", "message": "bad"})
    r = bc.save_user_token("wrong_user_tok_1")
    assert not r["ok"] and not bc.user_token()
    REPLY[pages_url] = (200, {"success": True, "data": [{"page_id": PID, "name": "HDL"}]})
    r = bc.save_user_token(UTOK)
    assert r["ok"] and bc.user_token() == UTOK and r["missing"] == []
    m, url, h, data = CALLS[-1]
    assert m == "GET" and url == pages_url and h.get("User-access-token") == UTOK and "Access-token" not in h
    assert bc.load_keys() == {PID: KEY}                                        # user token không lẫn vào key Page
    bc._save_keys({PID: KEY, "222222": "k2_000000000"})
    assert bc.user_token() == UTOK                                            # lưu key Page không xóa user token
    from app import main
    assert main.botcake_user_token_info() == {"has_token": True}
    assert UTOK not in json.dumps(main.botcake_user_token_check(), ensure_ascii=False)
    log_txt = "".join(p.read_text(encoding="utf-8", errors="ignore") for p in Path("logs").glob("*.log")) if Path("logs").exists() else ""
    assert UTOK not in log_txt
    assert bc.delete_user_token()["ok"] and not bc.user_token() and bc.load_keys()[PID] == KEY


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
