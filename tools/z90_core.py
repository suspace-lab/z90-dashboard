#!/usr/bin/env python3
import hashlib
import json
import os
import time
from pathlib import Path

from z90_api import Api352, AliyunIoT, DEFAULT_IOT_ID, OpenAccountClient, compact_device


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CACHE_FILE = ROOT / ".z90-cache.json"

MODE_NAMES = {
    0: "待机",
    1: "自动",
    2: "睡眠",
    3: "Skin",
    4: "手动",
    5: "风干",
}

CONTROL_PAYLOADS = {
    "power_on": {"PowerSwitch": 1},
    "power_off": {"PowerSwitch": 0},
    "auto": {"WorkMode": 1},
    "sleep": {"WorkMode": 2},
    "skin": {"WorkMode": 3},
    "manual": {"WorkMode": 4},
    "drying": {"WorkMode": 5},
    "screen_on": {"illumination": 1},
    "screen_off": {"illumination": 0},
    "uv_on": {"UVLEDSwitch": 1},
    "uv_off": {"UVLEDSwitch": 0},
    "pci_on": {"PCISwitch": 1},
    "pci_off": {"PCISwitch": 0},
    "child_lock_on": {"ChildLockSwitch": 1},
    "child_lock_off": {"ChildLockSwitch": 0},
    "voice_on": {"voicesettings": 1},
    "voice_off": {"voicesettings": 0},
    "smart_on": {"SmartModeSwitch": 1},
    "smart_off": {"SmartModeSwitch": 0},
    "standby_sensor_on": {"StandbySensorSwitch": 1},
    "standby_sensor_off": {"StandbySensorSwitch": 0},
}

HISTORY_RANGES = {
    "24h": ("hour", 24),
    "7d": ("hour", 168),
    "7d_day": ("day", 7),
}


def cache_path() -> Path:
    return Path(os.getenv("Z90_CACHE_FILE", str(DEFAULT_CACHE_FILE))).expanduser()


def load_cache() -> dict:
    path = cache_path()
    if not path.exists():
        return {}
    try:
        with path.open("r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def save_cache(cache: dict) -> None:
    path = cache_path()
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
        "cache_file": str(cache_path()),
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


def is_352_auth_error(raw: dict) -> bool:
    return str(raw.get("code")) in {"10004", "401", "403"}


def get_352_client() -> Api352:
    cache = prepare_account_cache()
    data352 = cache.get("352") if isinstance(cache.get("352"), dict) else {}
    token = data352.get("access_token", "") or os.getenv("Z90_352_TOKEN", "")
    api = Api352(token)
    if api.token:
        return api

    account = os.getenv("Z90_352_ACCOUNT")
    password = os.getenv("Z90_352_PASSWORD")
    if not account or not password:
        raise RuntimeError("missing 352 token cache; source env.sh or run ./tools/z90.py login")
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


def read_state() -> dict:
    api = get_352_client()
    raw = api.device_info(os.getenv("Z90_IOT_ID", DEFAULT_IOT_ID))
    if is_352_auth_error(raw):
        api = refresh_352_client(api)
        raw = api.device_info(os.getenv("Z90_IOT_ID", DEFAULT_IOT_ID))
    return normalize_state(compact_device(raw))


def normalize_state(device: dict) -> dict:
    sensors = device.get("sensors") if isinstance(device.get("sensors"), dict) else {}
    work_mode = sensors.get("work_mode")
    power = sensors.get("power")
    return {
        **device,
        "online": device.get("status") == 1,
        "power_on": power == 1,
        "mode_name": MODE_NAMES.get(work_mode, str(work_mode) if work_mode is not None else "--"),
        "air": {
            "pm25": sensors.get("pm25"),
            "pm10": sensors.get("pm10"),
            "hcho": sensors.get("hcho"),
            "tvoc": sensors.get("tvoc"),
            "temperature": sensors.get("temperature"),
            "humidity": sensors.get("humidity"),
            "quality_grade": sensors.get("air_quality_grade"),
        },
        "fan": {
            "power": power,
            "work_mode": work_mode,
            "mode_name": MODE_NAMES.get(work_mode, "--"),
            "wind_speed": sensors.get("wind_speed"),
            "wind_value": sensors.get("wind_value"),
        },
        "switches": {
            "screen": sensors.get("illumination"),
            "uv": sensors.get("uv_led"),
            "pci": sensors.get("pci"),
            "child_lock": sensors.get("child_lock"),
            "voice": sensors.get("voice"),
            "smart": sensors.get("smart_mode"),
            "standby_sensor": sensors.get("standby_sensor"),
            "aal": sensors.get("aal"),
        },
        "filters": {
            "filter_1": sensors.get("filter_1_percent"),
            "filter_2": sensors.get("filter_2_percent"),
            "filter_3": sensors.get("filter_3_percent"),
        },
    }


def read_history(
    metric: str,
    *,
    range_name: str = "24h",
    size: int | None = None,
    category: str | None = None,
) -> dict:
    if range_name in HISTORY_RANGES:
        default_category, default_size = HISTORY_RANGES[range_name]
    else:
        default_category, default_size = "hour", 24
        range_name = "custom"

    category = category or default_category
    size = max(1, min(168, int(size or default_size)))
    api = get_352_client()
    raw = api.history(metric, os.getenv("Z90_IOT_ID", DEFAULT_IOT_ID), category, size)
    if is_352_auth_error(raw):
        api = refresh_352_client(api)
        raw = api.history(metric, os.getenv("Z90_IOT_ID", DEFAULT_IOT_ID), category, size)
    return normalize_history(raw, metric, range_name, category, size)


def normalize_history(raw: dict, metric: str, range_name: str, category: str, size: int) -> dict:
    data = raw.get("data") if isinstance(raw.get("data"), dict) else {}
    rows = data.get("statistics") if isinstance(data.get("statistics"), list) else []
    points = [
        row
        for row in rows
        if not isinstance(row, dict) or str(row.get("type", "")).lower() != "missing"
    ]
    keys = ["temperature", "humidity"] if metric == "temperature_humidity" else [metric]
    series = [
        {
            "key": key,
            "values": [
                {"time": row.get("date_time", ""), "value": row.get(key)}
                for row in points
                if isinstance(row, dict) and key in row
            ],
        }
        for key in keys
    ]
    return {
        "metric": metric,
        "range": range_name,
        "category": category,
        "size": size,
        "points": points,
        "statistics": points,
        "series": series,
    }


def set_properties(items: dict) -> dict:
    if not items:
        raise RuntimeError("items must not be empty")
    aliyun = get_iot_client()
    iot_id = os.getenv("Z90_IOT_ID", DEFAULT_IOT_ID)
    result = aliyun.properties_set(iot_id, items)
    refresh = aliyun.refresh_all(iot_id)
    return {"set": result, "refresh": refresh, "items": items}


def control(action: str, payload: dict | None = None) -> dict:
    items = payload or CONTROL_PAYLOADS.get(action)
    if not items:
        raise RuntimeError(f"unknown control action: {action}")
    if "WindSpeed" in items:
        wind_speed = int(items["WindSpeed"])
        if not 1 <= wind_speed <= 6:
            raise RuntimeError("Z90 wind speed level must be between 1 and 6")
        items = {**items, "WorkMode": 4, "WindSpeed": wind_speed}
    return set_properties(items)
