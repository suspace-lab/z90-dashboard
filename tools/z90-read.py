#!/usr/bin/env python3
import argparse
import getpass
import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.request


APP_ID = "8d5018f2bc0f11ea8e6388e9fe5ac5b6"
HOST = "https://app.352air.com"
DEFAULT_IOT_ID = "LtlyiXdwb293jO8Q4Brm000000"

FIELDS = {
    "PM25": "pm25",
    "PM10": "pm10",
    "HCHO": "hcho",
    "TVOC": "tvoc",
    "CurrentTemperature": "temperature",
    "RelativeHumidity": "humidity",
    "PowerSwitch": "power",
    "WindValue": "wind_value",
    "WindSpeed": "wind_speed",
    "WorkMode": "work_mode",
    "DeviceMode": "device_mode",
    "airQualityGrade": "air_quality_grade",
    "WiFI_RSSI": "wifi_rssi",
    "FilterLifeTimePercent_1": "filter_1_percent",
    "FilterLifeTimePercent_2": "filter_2_percent",
    "FilterLifeTimePercent_3": "filter_3_percent",
    "HardwareFirmwareVersion": "hardware_firmware_version",
}


def sign(path: str, ts: str) -> str:
    return hashlib.md5(f"{APP_ID}{path}{ts}".encode()).hexdigest()


def request_json(method: str, path: str, token: str, payload: dict | None = None) -> dict:
    ts = str(int(time.time()))
    body = None if payload is None else json.dumps(payload, ensure_ascii=False).encode()
    headers = {
        "Content-Type": "application/json;charset=utf-8",
        "ts": ts,
        "sign": sign(path, ts),
        "User-Agent": "okhttp/4.5.0",
    }
    if token:
        headers["Authorization"] = f"Token {token}"

    req = urllib.request.Request(f"{HOST}{path}", data=body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(errors="replace")
        raise RuntimeError(f"HTTP {exc.code}: {detail}") from exc


def login(account: str, password: str, area: str) -> str:
    data = request_json(
        "POST",
        "/api/v1/enduser/login",
        "",
        {"account": account, "password": password, "area": area.lstrip("+")},
    )
    if data.get("code") not in (0, 200, "0", "200"):
        raise RuntimeError(json.dumps(data, ensure_ascii=False))
    token = (data.get("data") or {}).get("access_token")
    if not token:
        raise RuntimeError(f"login response did not contain access_token: {data}")
    return token


def value_of(prop: dict, key: str) -> dict | None:
    item = prop.get(key)
    if not isinstance(item, dict):
        return None
    return {"value": item.get("value"), "time": item.get("time")}


def compact_device(raw: dict) -> dict:
    data = raw.get("data") or {}
    prop = data.get("property") or {}
    sensors = {}
    timestamps = {}
    for source, target in FIELDS.items():
        item = value_of(prop, source)
        if item is None:
            continue
        sensors[target] = item["value"]
        timestamps[target] = item["time"]

    return {
        "iot_id": data.get("iotId"),
        "product_key": data.get("productKey"),
        "device_key": data.get("deviceKey"),
        "name": data.get("name"),
        "status": data.get("status"),
        "region": data.get("region"),
        "sensors": sensors,
        "timestamps": timestamps,
    }


def redact_raw(raw: dict) -> dict:
    redacted = json.loads(json.dumps(raw, ensure_ascii=False))
    data = redacted.get("data")
    if isinstance(data, dict):
        for key in ("deviceSecret", "mac"):
            if key in data:
                data[key] = "<redacted>"
    return redacted


def main() -> int:
    parser = argparse.ArgumentParser(description="Read 352 Z90 data from the 352 cloud API.")
    parser.add_argument("--iot-id", default=os.getenv("Z90_IOT_ID", DEFAULT_IOT_ID))
    parser.add_argument("--token", default=os.getenv("Z90_352_TOKEN"))
    parser.add_argument("--account", default=os.getenv("Z90_352_ACCOUNT"))
    parser.add_argument("--password", default=os.getenv("Z90_352_PASSWORD"))
    parser.add_argument("--area", default=os.getenv("Z90_352_AREA", "+86"))
    parser.add_argument("--raw", action="store_true", help="print the full /api/device/info response, with secrets redacted")
    parser.add_argument("--show-secrets", action="store_true", help="do not redact secrets from --raw output")
    args = parser.parse_args()

    token = args.token
    if not token:
        account = args.account or input("352 account: ").strip()
        password = args.password or getpass.getpass("352 password: ")
        if not account or not password:
            print("missing token or account/password", file=sys.stderr)
            return 2
        token = login(account, password, args.area)

    raw = request_json("GET", f"/api/device/info/{args.iot_id}", token)
    if raw.get("code") not in (0, 200, "0", "200"):
        print(json.dumps(raw, ensure_ascii=False, indent=2))
        return 1

    output = redact_raw(raw) if args.raw and not args.show_secrets else raw if args.raw else compact_device(raw)
    print(json.dumps(output, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
