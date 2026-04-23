import json
import os
import time
from copy import deepcopy
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from provider_spx_public import build_payload, load_config

BASE_DIR = Path(__file__).resolve().parent
SAMPLE_PATH = BASE_DIR / "sample_data.json"
INDEX_PATH = BASE_DIR / "templates" / "index.html"
CACHE_TTL_SEC = int(os.getenv("CACHE_TTL_SEC", "12"))
HOST = os.getenv("HOST", "0.0.0.0")
PORT = int(os.getenv("PORT", "8000"))

_cache = {"ts": 0.0, "payload": None}


def load_sample():
    return json.loads(SAMPLE_PATH.read_text(encoding="utf-8"))


def get_payload():
    now = time.time()
    if _cache["payload"] is not None and (now - _cache["ts"]) < CACHE_TTL_SEC:
        return deepcopy(_cache["payload"])

    try:
        cfg = load_config()
        payload = build_payload(cfg)
    except Exception as e:
        payload = load_sample()
        payload.setdefault("meta", {})
        payload["meta"]["provider"] = payload["meta"].get("provider", "sample")
        payload["meta"]["fallback"] = True
        payload["meta"]["fallback_reason"] = str(e)

    payload.setdefault("meta", {})
    payload["meta"]["served_at_utc"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    payload["meta"]["cache_ttl_sec"] = CACHE_TTL_SEC

    _cache["ts"] = now
    _cache["payload"] = deepcopy(payload)
    return payload


class Handler(BaseHTTPRequestHandler):
    def _send_bytes(self, body: bytes, content_type: str = "text/plain; charset=utf-8", status: int = 200):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, obj, status: int = 200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self._send_bytes(body, "application/json; charset=utf-8", status=status)

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/" or path == "/index.html":
            self._send_bytes(INDEX_PATH.read_bytes(), "text/html; charset=utf-8")
            return
        if path == "/api/snapshot":
            self._send_json(get_payload())
            return
        if path == "/api/health":
            payload = get_payload()
            self._send_json({
                "ok": True,
                "provider": payload.get("meta", {}).get("provider"),
                "fallback": bool(payload.get("meta", {}).get("fallback")),
                "served_at_utc": payload.get("meta", {}).get("served_at_utc"),
            })
            return
        self._send_json({"ok": False, "error": "not_found"}, status=404)

    def log_message(self, format, *args):
        return


if __name__ == "__main__":
    httpd = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"SPX 0DTE dashboard online em http://{HOST}:{PORT}")
    httpd.serve_forever()
