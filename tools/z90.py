#!/usr/bin/env python3
import argparse
import getpass
import hashlib
import json
import os
import time
import sys
from pathlib import Path

from z90_api import Api352, AliyunIoT, OpenAccountClient, DEFAULT_IOT_ID, compact_device, redact_raw


MODE_ALIASES = {
    "standby": 0,
    "auto": 1,
    "automatic": 1,
    "sleep": 2,
    "skin": 3,
    "manual": 4,
    "drying": 5,
    "dry": 5,
}

PROPERTY_ALIASES = {
    "power": "PowerSwitch",
    "mode": "WorkMode",
    "wind": "WindSpeed",
    "wind_speed": "WindSpeed",
    "screen": "illumination",
    "display": "illumination",
    "illumination": "illumination",
    "smart": "SmartModeSwitch",
    "smart_mode": "SmartModeSwitch",
    "standby_sensor": "StandbySensorSwitch",
    "sensor": "StandbySensorSwitch",
    "pci": "PCISwitch",
    "uv": "UVLEDSwitch",
    "uv_led": "UVLEDSwitch",
    "child_lock": "ChildLockSwitch",
    "lock": "ChildLockSwitch",
    "voice": "voicesettings",
}

DEFAULT_CACHE_FILE = Path(__file__).resolve().parents[1] / ".z90-cache.json"


def print_json(data: dict) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True))


def cache_path(args: argparse.Namespace) -> Path:
    return Path(args.cache_file).expanduser()


def load_cache(args: argparse.Namespace) -> dict:
    if getattr(args, "no_cache", False):
        return {}
    path = cache_path(args)
    if not path.exists():
        return {}
    try:
        with path.open("r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def save_cache(args: argparse.Namespace, cache: dict) -> None:
    if getattr(args, "no_cache", False):
        return
    path = cache_path(args)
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


def prepare_account_cache(args: argparse.Namespace, account: str | None) -> dict:
    cache = load_cache(args)
    if not account:
        return cache
    fingerprint = account_fingerprint(account, args.area)
    cached_fingerprint = cache.get("account_fingerprint")
    has_sessions = any(key in cache for key in ("352", "openaccount", "aliyun"))
    if cached_fingerprint != fingerprint and (cached_fingerprint or has_sessions):
        cache = {}
    if cache.get("account_fingerprint") != fingerprint:
        cache["account_fingerprint"] = fingerprint
        save_cache(args, cache)
    return cache


def save_352_login(
    args: argparse.Namespace,
    cache: dict,
    login_response: dict,
    account: str | None = None,
) -> None:
    if account:
        cache = prepare_account_cache(args, account)
    data = login_response.get("data") or {}
    cache["352"] = {
        "access_token": data.get("access_token", ""),
        "refresh_token": data.get("refresh_token", ""),
        "air_token": data.get("air_token", ""),
        "expires_at": data.get("expires_at", ""),
        "expires_in": data.get("expires_in", ""),
        "saved_at": int(time.time()),
    }
    save_cache(args, cache)


def save_iot_session(args: argparse.Namespace, cache: dict, session_response: dict) -> None:
    data = session_response.get("data") or {}
    now = int(time.time())
    cache["aliyun"] = {
        "iot_token": data.get("iotToken", ""),
        "refresh_token": data.get("refreshToken", ""),
        "identity_id": data.get("identityId", ""),
        "iot_token_expire": data.get("iotTokenExpire", ""),
        "refresh_token_expire": data.get("refreshTokenExpire", ""),
        "saved_at": now,
    }
    save_cache(args, cache)


def save_openaccount_session(args: argparse.Namespace, cache: dict, login_response: dict) -> None:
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
    save_cache(args, cache)


def cached_token(cache: dict) -> str:
    data = cache.get("352")
    return data.get("access_token", "") if isinstance(data, dict) else ""


def cached_iot_token(cache: dict) -> str:
    data = cache.get("aliyun")
    return data.get("iot_token", "") if isinstance(data, dict) else ""


def cached_iot_refresh(cache: dict) -> tuple[str, str]:
    data = cache.get("aliyun")
    if not isinstance(data, dict):
        return "", ""
    return data.get("refresh_token", ""), data.get("identity_id", "")


def cached_openaccount_sid(cache: dict) -> str:
    data = cache.get("openaccount")
    return data.get("sid", "") if isinstance(data, dict) else ""


def cached_iot_token_needs_refresh(cache: dict) -> bool:
    data = cache.get("aliyun")
    if not isinstance(data, dict) or not data.get("iot_token"):
        return True
    try:
        ttl = int(data.get("iot_token_expire") or 0)
        saved_at = int(data.get("saved_at") or 0)
    except (TypeError, ValueError):
        return False
    if ttl <= 0 or saved_at <= 0:
        return False
    return int(time.time()) >= saved_at + ttl - 300


def refresh_cached_iot_session(args: argparse.Namespace, cache: dict, aliyun: AliyunIoT) -> bool:
    refresh_token, identity_id = cached_iot_refresh(cache)
    if not refresh_token or not identity_id:
        return False
    session_response = aliyun.refresh_session(refresh_token, identity_id)
    save_iot_session(args, cache, session_response)
    return True


def bootstrap_openaccount_session(args: argparse.Namespace, cache: dict, api352: Api352) -> str:
    sid = cached_openaccount_sid(cache)
    if sid:
        return sid
    login_response = OpenAccountClient().login_by_oauth(api352.token)
    save_openaccount_session(args, cache, login_response)
    return cached_openaccount_sid(load_cache(args))


def is_352_auth_error(response: dict) -> bool:
    return str(response.get("code")) in {"10004", "401", "403"}


def is_iot_auth_error(response: dict) -> bool:
    return str(response.get("code")) in {"401", "2401", "2405", "2460"}


def bool_int(value: str) -> int:
    lowered = value.strip().lower()
    if lowered in ("1", "on", "true", "yes", "open", "enable", "enabled"):
        return 1
    if lowered in ("0", "off", "false", "no", "close", "disable", "disabled"):
        return 0
    raise argparse.ArgumentTypeError("expected one of: on/off/1/0/true/false")


def int_or_mode(value: str) -> int:
    lowered = value.strip().lower()
    if lowered in MODE_ALIASES:
        return MODE_ALIASES[lowered]
    try:
        return int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"unknown mode: {value}") from exc


def parse_kv(values: list[str]) -> dict:
    items = {}
    for value in values:
        if "=" not in value:
            raise argparse.ArgumentTypeError(f"expected key=value, got {value}")
        key, raw = value.split("=", 1)
        key = PROPERTY_ALIASES.get(key, key)
        lowered = raw.lower()
        if lowered in ("true", "on"):
            parsed = 1
        elif lowered in ("false", "off"):
            parsed = 0
        else:
            try:
                parsed = int(raw)
            except ValueError:
                try:
                    parsed = float(raw)
                except ValueError:
                    parsed = raw
        items[key] = parsed
    return items


def account_password(args: argparse.Namespace) -> tuple[str, str]:
    account = args.account or os.getenv("Z90_352_ACCOUNT")
    password = args.password or os.getenv("Z90_352_PASSWORD")
    if not account:
        account = input("352 account: ").strip()
    if not password:
        password = getpass.getpass("352 password: ")
    if not account or not password:
        raise RuntimeError("missing account or password")
    return account, password


def make_clients(args: argparse.Namespace, *, need_iot: bool = False) -> tuple[Api352, AliyunIoT | None]:
    account = args.account or os.getenv("Z90_352_ACCOUNT")
    password = args.password or os.getenv("Z90_352_PASSWORD")
    cache = prepare_account_cache(args, account)
    explicit_token = args.token or os.getenv("Z90_352_TOKEN")
    api352 = Api352(explicit_token or cached_token(cache))
    if not api352.token:
        account, password = account_password(args)
        login_response = api352.login(account, password, args.area)
        save_352_login(args, cache, login_response, account)
        cache = load_cache(args)

    if not need_iot:
        return api352, None

    explicit_iot_token = args.iot_token or os.getenv("Z90_IOT_TOKEN")
    aliyun = AliyunIoT(explicit_iot_token or cached_iot_token(cache))
    if not explicit_iot_token and cached_iot_token_needs_refresh(cache):
        try:
            if refresh_cached_iot_session(args, cache, aliyun):
                cache = load_cache(args)
                aliyun = AliyunIoT(cached_iot_token(cache))
        except Exception:
            if aliyun.iot_token:
                pass
            else:
                raise
    if not aliyun.iot_token:
        try:
            sid = bootstrap_openaccount_session(args, cache, api352)
            session_response = aliyun.create_session_by_auth_code(sid)
            save_iot_session(args, cache, session_response)
        except Exception:
            cache = load_cache(args)
            cache.pop("openaccount", None)
            try:
                sid = bootstrap_openaccount_session(args, cache, api352)
                session_response = aliyun.create_session_by_auth_code(sid)
                save_iot_session(args, cache, session_response)
            except Exception:
                if not account or not password:
                    raise
                login_response = api352.login(account, password, args.area)
                save_352_login(args, cache, login_response, account)
                cache = load_cache(args)
                cache.pop("openaccount", None)
                sid = bootstrap_openaccount_session(args, cache, api352)
                session_response = aliyun.create_session_by_auth_code(sid)
                save_iot_session(args, cache, session_response)
    return api352, aliyun


def command_read(args: argparse.Namespace) -> int:
    api352, _ = make_clients(args)
    raw = api352.device_info(args.iot_id)
    if is_352_auth_error(raw) and not (args.token or os.getenv("Z90_352_TOKEN")):
        cache = load_cache(args)
        account, password = account_password(args)
        login_response = api352.login(account, password, args.area)
        save_352_login(args, cache, login_response, account)
        raw = api352.device_info(args.iot_id)
    print_json(redact_raw(raw) if args.raw else compact_device(raw))
    return 0


def command_history(args: argparse.Namespace) -> int:
    api352, _ = make_clients(args)
    raw = api352.history(args.metric, args.iot_id, args.category, args.size)
    if is_352_auth_error(raw) and not (args.token or os.getenv("Z90_352_TOKEN")):
        cache = load_cache(args)
        account, password = account_password(args)
        login_response = api352.login(account, password, args.area)
        save_352_login(args, cache, login_response, account)
        raw = api352.history(args.metric, args.iot_id, args.category, args.size)
    print_json(raw)
    return 0


def command_iot_get(args: argparse.Namespace) -> int:
    _, aliyun = make_clients(args, need_iot=True)
    if args.kind == "properties":
        data = aliyun.properties_get(args.iot_id)
    elif args.kind == "status":
        data = aliyun.status_get(args.iot_id)
    else:
        data = aliyun.timing_list(args.iot_id)
    if is_iot_auth_error(data) and not (args.iot_token or os.getenv("Z90_IOT_TOKEN")):
        cache = load_cache(args)
        if refresh_cached_iot_session(args, cache, aliyun):
            if args.kind == "properties":
                data = aliyun.properties_get(args.iot_id)
            elif args.kind == "status":
                data = aliyun.status_get(args.iot_id)
            else:
                data = aliyun.timing_list(args.iot_id)
    print_json(data)
    return 0


def command_iot_refresh(args: argparse.Namespace) -> int:
    cache = load_cache(args)
    aliyun = AliyunIoT(cached_iot_token(cache))
    refreshed = refresh_cached_iot_session(args, cache, aliyun)
    cache = load_cache(args)
    data_iot = cache.get("aliyun") if isinstance(cache.get("aliyun"), dict) else {}
    print_json(
        {
            "refreshed": refreshed,
            "cache_file": str(cache_path(args)),
            "has_iot_token": bool(data_iot.get("iot_token")),
            "has_refresh_token": bool(data_iot.get("refresh_token")),
            "has_identity_id": bool(data_iot.get("identity_id")),
            "iot_token_expire": data_iot.get("iot_token_expire", ""),
            "refresh_token_expire": data_iot.get("refresh_token_expire", ""),
            "iot_saved_at": data_iot.get("saved_at", ""),
        }
    )
    return 0


def command_openaccount_login(args: argparse.Namespace) -> int:
    api352, _ = make_clients(args)
    cache = load_cache(args)
    login_response = OpenAccountClient().login_by_oauth(api352.token)
    save_openaccount_session(args, cache, login_response)
    cache = load_cache(args)
    data_oa = cache.get("openaccount") if isinstance(cache.get("openaccount"), dict) else {}
    print_json(
        {
            "cached": True,
            "cache_file": str(cache_path(args)),
            "has_sid": bool(data_oa.get("sid")),
            "has_refresh_token": bool(data_oa.get("refresh_token")),
            "sid_expire_in": data_oa.get("sid_expire_in", ""),
            "refresh_token_expire_in": data_oa.get("refresh_token_expire_in", ""),
            "saved_at": data_oa.get("saved_at", ""),
        }
    )
    return 0


def send_items(args: argparse.Namespace, items: dict) -> int:
    if args.dry_run:
        print_json({"iot_id": args.iot_id, "items": items, "path": "/living/thing/properties/set"})
        return 0
    _, aliyun = make_clients(args, need_iot=True)
    data = aliyun.properties_set(args.iot_id, items, living=not args.legacy_path)
    if is_iot_auth_error(data) and not (args.iot_token or os.getenv("Z90_IOT_TOKEN")):
        cache = load_cache(args)
        if refresh_cached_iot_session(args, cache, aliyun):
            data = aliyun.properties_set(args.iot_id, items, living=not args.legacy_path)
    if args.refresh:
        refresh = aliyun.refresh_all(args.iot_id, living=not args.legacy_path)
        print_json({"set": data, "refresh": refresh})
    else:
        print_json(data)
    return 0


def command_set(args: argparse.Namespace) -> int:
    return send_items(args, parse_kv(args.items))


def command_power(args: argparse.Namespace) -> int:
    return send_items(args, {"PowerSwitch": args.value})


def command_mode(args: argparse.Namespace) -> int:
    return send_items(args, {"WorkMode": args.mode})


def command_auto(args: argparse.Namespace) -> int:
    return send_items(args, {"WorkMode": 1})


def command_manual(args: argparse.Namespace) -> int:
    return send_items(args, {"WorkMode": 4})


def command_wind(args: argparse.Namespace) -> int:
    if not 0 <= args.level <= 6:
        raise RuntimeError("Z90 wind speed level must be between 0 and 6")
    return send_items(args, {"WorkMode": 4, "WindSpeed": args.level})


def command_screen(args: argparse.Namespace) -> int:
    return send_items(args, {"illumination": args.value})


def command_toggle_property(args: argparse.Namespace) -> int:
    return send_items(args, {args.property: args.value})


def command_smart_settings(args: argparse.Namespace) -> int:
    items = {
        "PM25ThresholdOff": args.pm25_off,
        "PM25ThresholdOn": args.pm25_on,
        "HCHOThresholdOff": args.hcho_off,
        "HCHOThresholdOn": args.hcho_on,
        "TVOCThresholdOff": args.tvoc_off,
        "TVOCThresholdOn": args.tvoc_on,
        "MicrowaveSensor": args.microwave_sensor,
        "StandbySensorSwitch": args.standby_sensor,
    }
    if args.smart_mode is not None:
        items["SmartModeSwitch"] = args.smart_mode
    return send_items(args, items)


def command_invoke(args: argparse.Namespace) -> int:
    invoke_args = parse_kv(args.args)
    if args.dry_run:
        print_json({"iot_id": args.iot_id, "identifier": args.identifier, "args": invoke_args})
        return 0
    _, aliyun = make_clients(args, need_iot=True)
    print_json(aliyun.invoke_service(args.iot_id, args.identifier, invoke_args))
    return 0


def command_login(args: argparse.Namespace) -> int:
    api352 = Api352()
    account, password = account_password(args)
    cache = prepare_account_cache(args, account)
    login_response = api352.login(account, password, args.area)
    save_352_login(args, cache, login_response, account)
    data = login_response.get("data") or {}
    print_json(
        {
            "cached": True,
            "cache_file": str(cache_path(args)),
            "expires_at": data.get("expires_at", ""),
            "expires_in": data.get("expires_in", ""),
            "has_access_token": bool(data.get("access_token")),
            "has_refresh_token": bool(data.get("refresh_token")),
            "has_air_token": bool(data.get("air_token")),
        }
    )
    return 0


def command_cache_status(args: argparse.Namespace) -> int:
    cache = load_cache(args)
    data352 = cache.get("352") if isinstance(cache.get("352"), dict) else {}
    data_oa = cache.get("openaccount") if isinstance(cache.get("openaccount"), dict) else {}
    data_iot = cache.get("aliyun") if isinstance(cache.get("aliyun"), dict) else {}
    print_json(
        {
            "cache_file": str(cache_path(args)),
            "has_352_access_token": bool(data352.get("access_token")),
            "has_352_refresh_token": bool(data352.get("refresh_token")),
            "352_expires_at": data352.get("expires_at", ""),
            "352_saved_at": data352.get("saved_at", ""),
            "has_openaccount_sid": bool(data_oa.get("sid")),
            "openaccount_saved_at": data_oa.get("saved_at", ""),
            "has_iot_token": bool(data_iot.get("iot_token")),
            "iot_token_expire": data_iot.get("iot_token_expire", ""),
            "iot_saved_at": data_iot.get("saved_at", ""),
        }
    )
    return 0


def command_cache_clear(args: argparse.Namespace) -> int:
    path = cache_path(args)
    if path.exists():
        path.unlink()
    print_json({"cache_file": str(path), "cleared": True})
    return 0


def add_common_auth(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--iot-id", default=os.getenv("Z90_IOT_ID", DEFAULT_IOT_ID))
    parser.add_argument("--token", default=None, help="352 access_token; defaults to Z90_352_TOKEN")
    parser.add_argument("--iot-token", default=None, help="Aliyun iotToken; defaults to Z90_IOT_TOKEN")
    parser.add_argument("--account", default=None, help="352 account; defaults to Z90_352_ACCOUNT")
    parser.add_argument("--password", default=None, help="352 password; defaults to Z90_352_PASSWORD")
    parser.add_argument("--area", default=os.getenv("Z90_352_AREA", "+86"))
    parser.add_argument("--cache-file", default=os.getenv("Z90_CACHE_FILE", str(DEFAULT_CACHE_FILE)))
    parser.add_argument("--no-cache", action="store_true", help="do not read or write the local token cache")


def add_write_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--dry-run", action="store_true", help="show the property write without sending it")
    parser.add_argument("--refresh", action="store_true", help="send SetResearchAll=1 after the write")
    parser.add_argument("--legacy-path", action="store_true", help="use /thing/properties/set instead of /living/thing/properties/set")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="352 Z90 command line client.")
    sub = parser.add_subparsers(dest="command", required=True)

    login = sub.add_parser("login", help="login to 352 and store tokens in the local cache")
    add_common_auth(login)
    login.set_defaults(func=command_login)

    openaccount_login = sub.add_parser("openaccount-login", help="login to Aliyun OpenAccount with cached/current 352 token")
    add_common_auth(openaccount_login)
    openaccount_login.set_defaults(func=command_openaccount_login)

    cache_status = sub.add_parser("cache-status", help="show local token cache status without printing tokens")
    add_common_auth(cache_status)
    cache_status.set_defaults(func=command_cache_status)

    cache_clear = sub.add_parser("cache-clear", help="delete the local token cache")
    add_common_auth(cache_clear)
    cache_clear.set_defaults(func=command_cache_clear)

    read = sub.add_parser("read", help="read Z90 state through 352 cloud")
    add_common_auth(read)
    read.add_argument("--raw", action="store_true")
    read.set_defaults(func=command_read)

    history = sub.add_parser("history", help="read 352 history statistics")
    add_common_auth(history)
    history.add_argument("metric", choices=["pm25", "pm10", "hcho", "tvoc", "temperature_humidity", "outdoor_pm25"])
    history.add_argument("--category", default="hour")
    history.add_argument("--size", type=int, default=24)
    history.set_defaults(func=command_history)

    iot_get = sub.add_parser("iot-get", help="read Aliyun IoT properties/status/timers")
    add_common_auth(iot_get)
    iot_get.add_argument("kind", choices=["properties", "status", "timers"])
    iot_get.set_defaults(func=command_iot_get)

    iot_refresh = sub.add_parser("iot-refresh", help="refresh cached Aliyun iotToken with cached refreshToken")
    add_common_auth(iot_refresh)
    iot_refresh.set_defaults(func=command_iot_refresh)

    setp = sub.add_parser("set", help="write raw Z90 properties: key=value ...")
    add_common_auth(setp)
    add_write_options(setp)
    setp.add_argument("items", nargs="+")
    setp.set_defaults(func=command_set)

    power = sub.add_parser("power", help="turn Z90 power on/off")
    add_common_auth(power)
    add_write_options(power)
    power.add_argument("value", type=bool_int)
    power.set_defaults(func=command_power)

    mode = sub.add_parser("mode", help="set WorkMode, e.g. standby/auto/sleep/skin/manual/drying or an integer")
    add_common_auth(mode)
    add_write_options(mode)
    mode.add_argument("mode", type=int_or_mode)
    mode.set_defaults(func=command_mode)

    auto = sub.add_parser("auto", help="set automatic mode")
    add_common_auth(auto)
    add_write_options(auto)
    auto.set_defaults(func=command_auto)

    manual = sub.add_parser("manual", help="set manual mode")
    add_common_auth(manual)
    add_write_options(manual)
    manual.set_defaults(func=command_manual)

    wind = sub.add_parser("wind", help="set fan speed level")
    add_common_auth(wind)
    add_write_options(wind)
    wind.add_argument("level", type=int)
    wind.set_defaults(func=command_wind)

    screen = sub.add_parser("screen", help="turn display/screen on/off")
    add_common_auth(screen)
    add_write_options(screen)
    screen.add_argument("value", type=bool_int)
    screen.set_defaults(func=command_screen)

    for name, prop, help_text in (
        ("smart", "SmartModeSwitch", "turn smart mode on/off"),
        ("standby-sensor", "StandbySensorSwitch", "turn standby sensor on/off"),
        ("pci", "PCISwitch", "turn PCI/ion function on/off"),
        ("uv", "UVLEDSwitch", "turn UV LED on/off"),
        ("child-lock", "ChildLockSwitch", "turn child lock on/off"),
        ("voice", "voicesettings", "turn voice setting on/off"),
    ):
        p = sub.add_parser(name, help=help_text)
        add_common_auth(p)
        add_write_options(p)
        p.add_argument("value", type=bool_int)
        p.set_defaults(func=command_toggle_property, property=prop)

    smart_settings = sub.add_parser("smart-settings", help="write bundled smart threshold settings")
    add_common_auth(smart_settings)
    add_write_options(smart_settings)
    smart_settings.add_argument("--pm25-on", type=int, default=35)
    smart_settings.add_argument("--pm25-off", type=int, default=5)
    smart_settings.add_argument("--hcho-on", type=int, default=80)
    smart_settings.add_argument("--hcho-off", type=int, default=30)
    smart_settings.add_argument("--tvoc-on", type=int, default=600)
    smart_settings.add_argument("--tvoc-off", type=int, default=300)
    smart_settings.add_argument("--microwave-sensor", type=bool_int, default=1)
    smart_settings.add_argument("--standby-sensor", type=bool_int, default=1)
    smart_settings.add_argument("--smart-mode", type=bool_int, default=None)
    smart_settings.set_defaults(func=command_smart_settings)

    invoke = sub.add_parser("invoke", help="call raw /thing/service/invoke")
    add_common_auth(invoke)
    invoke.add_argument("--dry-run", action="store_true")
    invoke.add_argument("identifier")
    invoke.add_argument("args", nargs="*")
    invoke.set_defaults(func=command_invoke)

    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    try:
        return args.func(args)
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
