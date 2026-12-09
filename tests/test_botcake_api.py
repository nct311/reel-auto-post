"""Key Botcake Public API theo từng Page + chỉ 3 endpoint đã kiểm chứng. HTTP giả lập, không gọi mạng.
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
    if status != 200:
        raise urllib.error.HTTPError(req.full_url, status, "x", {}, io.BytesIO(json.dumps(body).encode()))
    return Resp(status, body)


bc.urllib.request.urlopen = fake_urlopen
PID, KEY = "1261999110338418", "bc_test_key_123456"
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
    REPLY.clear()
    bc.update_keyword(PID, KEY, 646, {"flow_id": 23})
    m, url, h, data = CALLS[-1]
    assert m == "POST" and url == URL + "/update" and json.loads(data) == {"keyword_id": 646, "update": {"flow_id": 23}}
    src = Path("app/botcake_api.py").read_text(encoding="utf-8")
    paths = set(re.findall(r'_request\("(?:GET|POST)", page_id, "([^"]+)"', src))
    assert paths == {"keywords", "keywords/create", "keywords/update"}, paths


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
