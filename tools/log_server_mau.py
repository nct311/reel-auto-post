"""Server MẪU nhận log + phát bản cập nhật (dành cho Antigravity thử nghiệm).

    python tools/log_server_mau.py --port 9000 --dir server_mau
- POST bất kỳ đường dẫn (vd /logs): lưu gói .zip vào <dir>/logs/, trả {"receipt": "LOG-2026-1204-001"}.
- GET /releases/<file>: trả file trong <dir>/releases/ (manifest.json + gói .zip do tools/phat_hanh_ban_moi.py tạo).

Bản mẫu chạy http trên máy này để thử. Khi dùng thật phải đặt sau HTTPS (app chỉ chấp nhận https://,
riêng 127.0.0.1/localhost được http để thử).
"""
from __future__ import annotations

import argparse
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

MAX_MB = 100


def make_handler(base: Path):
    lock = threading.Lock()

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):  # noqa: D401 - yên lặng
            pass

        def _json(self, code: int, obj: dict) -> None:
            body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            if n <= 0 or n > MAX_MB * 1024 * 1024:
                return self._json(400, {"error": "empty or too large"})
            data = self.rfile.read(n)
            if not data.startswith(b"PK"):
                return self._json(400, {"error": "not a zip"})
            d = base / "logs"
            d.mkdir(parents=True, exist_ok=True)
            with lock:
                day = time.strftime("%Y-%m%d")
                k = len(list(d.glob(f"LOG-{day}-*.zip"))) + 1
                receipt = f"LOG-{day}-{k:03d}"
                (d / f"{receipt}.zip").write_bytes(data)
            meta = {h: self.headers.get(h) for h in ("X-Pack-Name", "X-App-Version", "X-Install-Id")}
            (d / f"{receipt}.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
            return self._json(200, {"receipt": receipt})

        def do_GET(self):
            rel = self.path.split("?", 1)[0].lstrip("/")
            if not rel.startswith("releases/") or ".." in rel:
                return self._json(404, {"error": "not found"})
            f = base / rel
            if not f.is_file():
                return self._json(404, {"error": "not found"})
            data = f.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "application/json" if f.suffix == ".json" else "application/zip")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
    return H


def serve(port: int, base: Path) -> ThreadingHTTPServer:
    base.mkdir(parents=True, exist_ok=True)
    return ThreadingHTTPServer(("127.0.0.1", port), make_handler(base))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=9000)
    ap.add_argument("--dir", default="server_mau")
    a = ap.parse_args()
    s = serve(a.port, Path(a.dir).resolve())
    print(f"Server mẫu: http://127.0.0.1:{a.port}  (POST log bất kỳ đường dẫn, GET /releases/...)")
    s.serve_forever()
