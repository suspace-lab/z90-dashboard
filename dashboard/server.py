#!/usr/bin/env python3
import json
import hashlib
import os
import sys
import time
import urllib.parse
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
STATIC = Path(__file__).resolve().parent / "static"
DEFAULT_CACHE_FILE = ROOT / ".z90-cache.json"
DEFAULT_PORT = 8765

sys.path.insert(0, str(TOOLS))

from z90_api import Api352, AliyunIoT, OpenAccountClient, DEFAULT_IOT_ID, compact_device  # noqa: E402


def load_cache() -> dict:
    path = Path(os.getenv("Z90_CACHE_FILE", str(DEFAULT_CACHE_FILE))).expanduser()
    if not path.exists():
        return {}
    try:
        with path.open("r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def save_cache(cache: dict) -> None:
    path = Path(os.getenv("Z90_CACHE_FILE", str(DEFAULT_CACHE_FILE))).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as fh:
        json.dump(cache, fh, ensure_ascii=False, indent=2, sort_keys=True)
        fh.write("\n")
    os.chmod(tmp, 0o600)
    tmp.replace(path)
    os.chmod(path, 0o600)


def account_fingerprint(account: str, area: str) -> str:
    identity = f"{area.lstrip('+').strip()}:{account.strip().casefold()}"
    return hashlib.sha256(identity.encode()).hexdigest()


def prepare_account_cache() -> dict:
    cache = load_cache()
    account = os.getenv("Z90_352_ACCOUNT")
    if not account:
        return cache
    fingerprint = account_fingerprint(account, os.getenv("Z90_352_AREA", "+86"))
    cached_fingerprint = cache.get("account_fingerprint")
    has_sessions = any(key in cache for key in ("352", "openaccount", "aliyun"))
    if cached_fingerprint != fingerprint and (cached_fingerprint or has_sessions):
        cache = {}
    if cache.get("account_fingerprint") != fingerprint:
        cache["account_fingerprint"] = fingerprint
        save_cache(cache)
    return cache


def cache_status() -> dict:
    cache = prepare_account_cache()
    data352 = cache.get("352") if isinstance(cache.get("352"), dict) else {}
    data_oa = cache.get("openaccount") if isinstance(cache.get("openaccount"), dict) else {}
    data_iot = cache.get("aliyun") if isinstance(cache.get("aliyun"), dict) else {}
    return {
        "has_352_access_token": bool(data352.get("access_token")),
        "has_openaccount_sid": bool(data_oa.get("sid")),
        "has_iot_token": bool(data_iot.get("iot_token")),
        "has_iot_refresh_token": bool(data_iot.get("refresh_token")),
        "iot_saved_at": data_iot.get("saved_at", ""),
        "iot_token_expire": data_iot.get("iot_token_expire", ""),
    }


def save_352_login(cache: dict, login_response: dict) -> None:
    data = login_response.get("data") or {}
    cache["352"] = {
        "access_token": data.get("access_token", ""),
        "refresh_token": data.get("refresh_token", ""),
        "air_token": data.get("air_token", ""),
        "expires_at": data.get("expires_at", ""),
        "expires_in": data.get("expires_in", ""),
        "saved_at": int(time.time()),
    }
    save_cache(cache)


def save_openaccount_session(cache: dict, login_response: dict) -> None:
    data = login_response.get("data") or {}
    result = ((data.get("data") or {}).get("loginSuccessResult") or {})
    cache["openaccount"] = {
        "sid": result.get("sid", ""),
        "refresh_token": result.get("refreshToken", ""),
        "token": result.get("token", ""),
        "sid_expire_in": result.get("sidExpireIn", ""),
        "sid_creation_time": result.get("sidCreationTime", ""),
        "refresh_token_expire_in": result.get("reTokenExpireIn", ""),
        "refresh_token_creation_time": result.get("reTokenCreationTime", ""),
        "saved_at": int(time.time()),
    }
    save_cache(cache)


def save_iot_session(cache: dict, session_response: dict) -> None:
    data = session_response.get("data") or {}
    cache["aliyun"] = {
        "iot_token": data.get("iotToken", ""),
        "refresh_token": data.get("refreshToken", ""),
        "identity_id": data.get("identityId", ""),
        "iot_token_expire": data.get("iotTokenExpire", ""),
        "refresh_token_expire": data.get("refreshTokenExpire", ""),
        "saved_at": int(time.time()),
    }
    save_cache(cache)


def get_352_client() -> Api352:
    cache = prepare_account_cache()
    token = ((cache.get("352") or {}).get("access_token") if isinstance(cache.get("352"), dict) else "") or os.getenv("Z90_352_TOKEN", "")
    api = Api352(token)
    if api.token:
        return api

    account = os.getenv("Z90_352_ACCOUNT")
    password = os.getenv("Z90_352_PASSWORD")
    if not account or not password:
        raise RuntimeError("missing 352 token cache; run ./tools/z90.py login first")
    login_response = api.login(account, password, os.getenv("Z90_352_AREA", "+86"))
    cache = load_cache()
    save_352_login(cache, login_response)
    return api


def refresh_352_client(api: Api352) -> Api352:
    account = os.getenv("Z90_352_ACCOUNT")
    password = os.getenv("Z90_352_PASSWORD")
    if not account or not password:
        raise RuntimeError("352 token expired; source env.sh and run ./tools/z90.py login")
    login_response = api.login(account, password, os.getenv("Z90_352_AREA", "+86"))
    cache = load_cache()
    save_352_login(cache, login_response)
    return api


def get_iot_client() -> AliyunIoT:
    cache = prepare_account_cache()
    data_iot = cache.get("aliyun") if isinstance(cache.get("aliyun"), dict) else {}
    aliyun = AliyunIoT(os.getenv("Z90_IOT_TOKEN", "") or data_iot.get("iot_token", ""))
    if data_iot.get("refresh_token") and data_iot.get("identity_id"):
        try:
            session_response = aliyun.refresh_session(data_iot["refresh_token"], data_iot["identity_id"])
            cache = load_cache()
            save_iot_session(cache, session_response)
            return aliyun
        except Exception:
            pass
    if aliyun.iot_token:
        return aliyun

    api352 = get_352_client()
    cache = load_cache()
    data_oa = cache.get("openaccount") if isinstance(cache.get("openaccount"), dict) else {}
    sid = data_oa.get("sid", "")
    if not sid:
        login_response = OpenAccountClient().login_by_oauth(api352.token)
        cache = load_cache()
        save_openaccount_session(cache, login_response)
        sid = ((load_cache().get("openaccount") or {}).get("sid")) or ""
    if not sid:
        raise RuntimeError("failed to acquire OpenAccount sid")
    session_response = aliyun.create_session_by_auth_code(sid)
    cache = load_cache()
    save_iot_session(cache, session_response)
    return aliyun


def is_352_auth_error(raw: dict) -> bool:
    return str(raw.get("code")) in {"10004", "401", "403"}


def device_state() -> dict:
    api = get_352_client()
    raw = api.device_info(os.getenv("Z90_IOT_ID", DEFAULT_IOT_ID))
    if is_352_auth_error(raw):
        api = refresh_352_client(api)
        raw = api.device_info(os.getenv("Z90_IOT_ID", DEFAULT_IOT_ID))
    return compact_device(raw)


def history(metric: str, size: int = 24, category: str = "hour") -> dict:
    api = get_352_client()
    raw = api.history(metric, os.getenv("Z90_IOT_ID", DEFAULT_IOT_ID), category, size)
    if is_352_auth_error(raw):
        api = refresh_352_client(api)
        raw = api.history(metric, os.getenv("Z90_IOT_ID", DEFAULT_IOT_ID), category, size)
    data = raw.get("data")
    if not isinstance(data, dict) or not isinstance(data.get("statistics"), list):
        return raw
    cleaned = dict(raw)
    cleaned_data = dict(data)
    cleaned_data["statistics"] = [
        row
        for row in data["statistics"]
        if not isinstance(row, dict) or str(row.get("type", "")).lower() != "missing"
    ]
    cleaned["data"] = cleaned_data
    return cleaned


CONTROL_PAYLOADS = {
    "power_on": {"PowerSwitch": 1},
    "power_off": {"PowerSwitch": 0},
    "auto": {"WorkMode": 1},
    "manual": {"WorkMode": 4},
    "screen_on": {"illumination": 1},
    "screen_off": {"illumination": 0},
    "uv_on": {"UVLEDSwitch": 1},
    "uv_off": {"UVLEDSwitch": 0},
    "pci_on": {"PCISwitch": 1},
    "pci_off": {"PCISwitch": 0},
}


def control(action: str, payload: dict | None = None) -> dict:
    items = payload or CONTROL_PAYLOADS.get(action)
    if not items:
        raise RuntimeError(f"unknown control action: {action}")
    aliyun = get_iot_client()
    result = aliyun.properties_set(os.getenv("Z90_IOT_ID", DEFAULT_IOT_ID), items)
    refresh = aliyun.refresh_all(os.getenv("Z90_IOT_ID", DEFAULT_IOT_ID))
    return {"set": result, "refresh": refresh}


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
                return self.send_json(200, {"ok": True, "data": device_state(), "cache": cache_status()})
            if parsed.path == "/api/history":
                query = urllib.parse.parse_qs(parsed.query)
                metric = query.get("metric", ["pm25"])[0]
                size = max(1, min(168, int(query.get("size", ["24"])[0])))
                category = query.get("category", ["hour"])[0]
                return self.send_json(200, {"ok": True, "data": history(metric, size, category)})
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
    server = ThreadingHTTPServer(("127.0.0.1", port), DashboardHandler)
    print(f"Z90 dashboard: http://127.0.0.1:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print()
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
