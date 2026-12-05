#!/usr/bin/env python3
import json
import os
import sys
import urllib.parse
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
STATIC = Path(__file__).resolve().parent / "static"
DEFAULT_PORT = 8765
DEFAULT_HOST = "127.0.0.1"

sys.path.insert(0, str(TOOLS))

from z90_core import cache_status, control, read_history, read_state  # noqa: E402


class DashboardHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(STATIC), **kwargs)

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def log_message(self, fmt, *args):
        print(f"[dashboard] {self.address_string()} {fmt % args}", file=sys.stderr)

    def send_json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        try:
            if parsed.path == "/api/state":
                return self.send_json(200, {"ok": True, "data": read_state(), "cache": cache_status()})
            if parsed.path == "/api/history":
                query = urllib.parse.parse_qs(parsed.query)
                metric = query.get("metric", ["pm25"])[0]
                range_name = query.get("range", ["24h"])[0]
                size = int(query["size"][0]) if "size" in query else None
                category = query.get("category", [None])[0]
                return self.send_json(
                    200,
                    {
                        "ok": True,
                        "data": read_history(
                            metric,
                            range_name=range_name,
                            size=size,
                            category=category,
                        ),
                    },
                )
            if parsed.path == "/api/cache":
                return self.send_json(200, {"ok": True, "data": cache_status()})
        except Exception as exc:
            return self.send_json(500, {"ok": False, "error": str(exc)})
        return super().do_GET()

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        length = int(self.headers.get("Content-Length", "0"))
        try:
            payload = json.loads(self.rfile.read(length).decode() or "{}")
            if parsed.path == "/api/control":
                action = payload.get("action", "")
                items = payload.get("items")
                if items is not None and not isinstance(items, dict):
                    raise RuntimeError("items must be an object")
                return self.send_json(200, {"ok": True, "data": control(action, items)})
        except Exception as exc:
            return self.send_json(500, {"ok": False, "error": str(exc)})
        return self.send_json(404, {"ok": False, "error": "not found"})


def main() -> int:
    port = int(os.getenv("Z90_DASHBOARD_PORT", str(DEFAULT_PORT)))
    host = os.getenv("Z90_DASHBOARD_HOST", DEFAULT_HOST)
    server = ThreadingHTTPServer((host, port), DashboardHandler)
    print(f"Z90 dashboard: http://{host}:{port}")
    if host == "0.0.0.0":
        print("LAN access is enabled. Anyone on the trusted LAN can control this purifier.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print()
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
