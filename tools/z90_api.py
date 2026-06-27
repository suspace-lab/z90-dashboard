#!/usr/bin/env python3
import base64
import email.utils
import hashlib
import hmac
import json
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid


APP352_ID = "8d5018f2bc0f11ea8e6388e9fe5ac5b6"
APP352_HOST = "https://app.352air.com"
ALIYUN_HOST = "https://api.link.aliyun.com"
OPENACCOUNT_HOST = "https://living-account.cn-shanghai.aliyuncs.com"
ALIYUN_APP_KEY = "27554844"
ALIYUN_APP_SECRET = "b66d2c9767cd15a7c5a088341055d134"
DEFAULT_IOT_ID = "LtlyiXdwb293jO8Q4Brm000000"


def _json_bytes(payload: dict) -> bytes:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()


def _read_json(req: urllib.request.Request, timeout: int = 20) -> dict:
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(errors="replace")
        raise RuntimeError(f"HTTP {exc.code}: {detail}") from exc


def sign_352(path: str, ts: str) -> str:
    return hashlib.md5(f"{APP352_ID}{path}{ts}".encode()).hexdigest()


class Api352:
    def __init__(self, token: str | None = None):
        self.token = token or ""

    def request(self, method: str, path: str, payload: dict | None = None) -> dict:
        ts = str(int(time.time()))
        headers = {
            "Content-Type": "application/json;charset=utf-8",
            "ts": ts,
            "sign": sign_352(path, ts),
            "User-Agent": "okhttp/4.5.0",
        }
        if self.token:
            headers["Authorization"] = f"Token {self.token}"
        body = None if payload is None else _json_bytes(payload)
        req = urllib.request.Request(f"{APP352_HOST}{path}", data=body, method=method, headers=headers)
        return _read_json(req)

    def login(self, account: str, password: str, area: str = "+86") -> dict:
        data = self.request(
            "POST",
            "/api/v1/enduser/login",
            {"account": account, "password": password, "area": area.lstrip("+")},
        )
        if data.get("code") not in (0, 200, "0", "200"):
            raise RuntimeError(json.dumps(data, ensure_ascii=False))
        token = (data.get("data") or {}).get("access_token")
        if not token:
            raise RuntimeError(f"login response did not contain access_token: {data}")
        self.token = token
        return data

    def device_info(self, iot_id: str = DEFAULT_IOT_ID) -> dict:
        return self.request("GET", f"/api/device/info/{iot_id}")

    def history(self, metric: str, iot_id: str = DEFAULT_IOT_ID, category: str = "hour", size: int = 24) -> dict:
        path_by_metric = {
            "pm25": "/api/v1/statistics/pm25",
            "pm10": "/api/v1/statistics/pm10",
            "hcho": "/api/v1/statistics/hcho",
            "tvoc": "/api/v1/statistics/tvoc",
            "temperature_humidity": "/api/v1/statistics/temperature_humidity",
            "outdoor_pm25": "/api/statistics/outdoor_pm25",
        }
        path = path_by_metric[metric]
        query = urllib.parse.urlencode({"iot_id": iot_id, "size": size, "category": category})
        return self.request("GET", f"{path}?{query}")


class OpenAccountClient:
    def __init__(self, sid: str | None = None):
        self.sid = sid or ""

    def login_by_oauth(
        self,
        auth_code: str,
        *,
        device_id: str | None = None,
        utdid: str = "ffffffffffffffffffffffff",
        model: str = "V2329A",
        platform_version: str = "36",
    ) -> dict:
        login_request = {
            "country": "CN",
            "authCode": auth_code,
            "oauthPlateform": 23,
            "oauthAppKey": ALIYUN_APP_KEY,
            "riskControlInfo": self.risk_control_info(
                device_id=device_id,
                utdid=utdid,
                model=model,
                platform_version=platform_version,
            ),
        }
        raw = self.request(
            "loginbyoauth",
            {"loginByOauthRequest": json.dumps(login_request, ensure_ascii=False, separators=(",", ":"))},
        )
        data = raw.get("data") or {}
        if data.get("code") != 1:
            raise RuntimeError(json.dumps(redact_openaccount(raw), ensure_ascii=False))
        sid = (((data.get("data") or {}).get("loginSuccessResult") or {}).get("sid")) or ""
        if not sid:
            raise RuntimeError(f"loginbyoauth response did not contain sid: {redact_openaccount(raw)}")
        self.sid = sid
        return raw

    def request(self, target: str, form: dict[str, str], *, request_id: str | None = None) -> dict:
        path = f"/api/prd/{target}.json"
        request_id = request_id or str(uuid.uuid4())
        body = urllib.parse.urlencode(form).encode()
        headers = self._headers(path, form, request_id)
        req = urllib.request.Request(
            f"{OPENACCOUNT_HOST}{path}",
            data=body,
            method="POST",
            headers=headers,
        )
        return _read_json(req)

    @staticmethod
    def risk_control_info(
        *,
        device_id: str | None = None,
        utdid: str = "ffffffffffffffffffffffff",
        model: str = "V2329A",
        platform_version: str = "36",
    ) -> dict:
        return {
            "appVersion": "1070005",
            "USE_OA_PWD_ENCRYPT": "true",
            "utdid": utdid,
            "netType": "wifi",
            "umidToken": "",
            "locale": "zh_CN",
            "appVersionName": "1.7.5",
            "deviceId": device_id or str(uuid.uuid4()),
            "routerMac": "02:00:00:00:00:00",
            "platformVersion": platform_version,
            "appAuthToken": "",
            "appID": "com.mxchip.project352",
            "signType": "RSA",
            "sdkVersion": "3.4.2",
            "model": model,
            "USE_H5_NC": "true",
            "platformName": "android",
            "brand": "vivo",
            "yunOSId": "",
        }

    def _headers(self, path: str, form: dict[str, str], request_id: str) -> dict:
        now = time.time()
        date = email.utils.formatdate(now, usegmt=True)
        timestamp_ms = str(int(now * 1000))
        headers = {
            "date": date,
            "x-ca-nonce": request_id,
            "x-ca-key": ALIYUN_APP_KEY,
            "CA_VERSION": "1",
            "accept": "application/json; charset=utf-8",
            "x-ca-timestamp": timestamp_ms,
            "x-ca-signature-method": "HmacSHA1",
            "user-agent": "ALIYUN-ANDROID-DEMO",
            "host": urllib.parse.urlparse(OPENACCOUNT_HOST).netloc,
            "content-type": "application/x-www-form-urlencoded; charset=utf-8",
        }
        signed_names = sorted(name for name in headers if name.startswith("x-ca-"))
        headers["x-ca-signature-headers"] = ",".join(signed_names)
        headers["x-ca-signature"] = self._sign("POST", path, form, headers, signed_names)
        return headers

    @staticmethod
    def _sign(method: str, path: str, form: dict[str, str], headers: dict, signed_names: list[str]) -> str:
        canonical_headers = "".join(f"{name}:{headers[name]}\n" for name in signed_names)
        resource = path
        if form:
            resource += "?" + "&".join(
                key if form[key] == "" else f"{key}={form[key]}" for key in sorted(form)
            )
        string_to_sign = "\n".join(
            [
                method,
                headers.get("accept", ""),
                headers.get("content-md5", ""),
                headers.get("content-type", ""),
                headers.get("date", ""),
            ]
        )
        string_to_sign += "\n" + canonical_headers + resource
        digest = hmac.new(ALIYUN_APP_SECRET.encode(), string_to_sign.encode(), hashlib.sha1).digest()
        return base64.b64encode(digest).decode()


class AliyunIoT:
    def __init__(self, iot_token: str | None = None):
        self.iot_token = iot_token or ""

    def create_session_by_auth_code(self, auth_code: str) -> dict:
        data = self.request(
            "/account/createSessionByAuthCode",
            "1.0.4",
            {
                "request": {
                    "authCode": auth_code,
                    "accountType": "OA_SESSION",
                    "appKey": ALIYUN_APP_KEY,
                }
            },
            use_iot_token=False,
        )
        if data.get("code") != 200:
            raise RuntimeError(json.dumps(data, ensure_ascii=False))
        token = (data.get("data") or {}).get("iotToken")
        if not token:
            raise RuntimeError(f"createSessionByAuthCode response did not contain iotToken: {data}")
        self.iot_token = token
        return data

    def refresh_session(self, refresh_token: str, identity_id: str) -> dict:
        data = self.request(
            "/account/checkOrRefreshSession",
            "1.0.4",
            {
                "request": {
                    "refreshToken": refresh_token,
                    "identityId": identity_id,
                }
            },
            use_iot_token=False,
        )
        if data.get("code") != 200:
            raise RuntimeError(json.dumps(data, ensure_ascii=False))
        token = (data.get("data") or {}).get("iotToken")
        if not token:
            raise RuntimeError(f"checkOrRefreshSession response did not contain iotToken: {data}")
        self.iot_token = token
        return data

    def request(
        self,
        path: str,
        api_ver: str,
        params: dict,
        *,
        use_iot_token: bool = True,
        request_id: str | None = None,
    ) -> dict:
        request_id = request_id or str(uuid.uuid4())
        request_meta = {"apiVer": api_ver, "language": "zh-CN"}
        if use_iot_token:
            if not self.iot_token:
                raise RuntimeError("missing iotToken")
            request_meta["iotToken"] = self.iot_token

        body = _json_bytes(
            {
                "a": request_id,
                "b": "1.0",
                "c": request_meta,
                "d": params,
                "id": request_id,
                "params": {"$ref": "$.d"},
                "request": {"$ref": "$.c"},
                "version": "1.0",
            }
        )
        headers = self._headers(path, request_id, body)
        req = urllib.request.Request(
            f"{ALIYUN_HOST}{path}?x-ca-request-id={request_id}",
            data=body,
            method="POST",
            headers=headers,
        )
        return _read_json(req)

    def _headers(self, path: str, request_id: str, body: bytes) -> dict:
        now = time.time()
        date = email.utils.formatdate(now, usegmt=True)
        timestamp_ms = str(int(now * 1000))
        nonce = str(uuid.uuid4())
        content_md5 = base64.b64encode(hashlib.md5(body).digest()).decode()
        headers = {
            "date": date,
            "x-ca-nonce": nonce,
            "x-ca-key": ALIYUN_APP_KEY,
            "ca_version": "1",
            "accept": "application/json; charset=utf-8",
            "content-md5": content_md5,
            "x-ca-timestamp": timestamp_ms,
            "x-ca-signature-headers": "x-ca-nonce,x-ca-timestamp,x-ca-key,x-ca-signature-method",
            "x-ca-signature-method": "HmacSHA1",
            "user-agent": "ALIYUN-ANDROID-DEMO",
            "content-type": "application/octet-stream; charset=utf-8",
        }
        headers["x-ca-signature"] = self._sign("POST", path, request_id, headers)
        return headers

    @staticmethod
    def _sign(method: str, path: str, request_id: str, headers: dict) -> str:
        signed_headers = ["x-ca-key", "x-ca-nonce", "x-ca-signature-method", "x-ca-timestamp"]
        canonical_headers = "".join(f"{name}:{headers[name]}\n" for name in signed_headers)
        string_to_sign = "\n".join(
            [
                method,
                headers.get("accept", ""),
                headers.get("content-md5", ""),
                headers.get("content-type", ""),
                headers.get("date", ""),
            ]
        )
        string_to_sign += "\n" + canonical_headers + f"{path}?x-ca-request-id={request_id}"
        digest = hmac.new(ALIYUN_APP_SECRET.encode(), string_to_sign.encode(), hashlib.sha1).digest()
        return base64.b64encode(digest).decode()

    def properties_get(self, iot_id: str = DEFAULT_IOT_ID) -> dict:
        return self.request("/thing/properties/get", "1.0.0", {"iotId": iot_id})

    def status_get(self, iot_id: str = DEFAULT_IOT_ID) -> dict:
        return self.request("/thing/status/get", "1.0.0", {"iotId": iot_id})

    def properties_set(self, iot_id: str, items: dict, *, living: bool = True) -> dict:
        path = "/living/thing/properties/set" if living else "/thing/properties/set"
        return self.request(path, "1.0.0", {"items": items, "iotId": iot_id})

    def refresh_all(self, iot_id: str, *, living: bool = True) -> dict:
        return self.properties_set(iot_id, {"SetResearchAll": 1}, living=living)

    def invoke_service(self, iot_id: str, identifier: str, args: dict) -> dict:
        return self.request(
            "/thing/service/invoke",
            "1.0.2",
            {"iotId": iot_id, "identifier": identifier, "args": args},
        )

    def timing_list(self, iot_id: str = DEFAULT_IOT_ID, page_no: int = 1, page_size: int = 20) -> dict:
        return self.request(
            "/scene/timing/list/get",
            "1.0.5",
            {
                "associatedId": iot_id,
                "pageSize": page_size,
                "iotId": iot_id,
                "idType": "DEVICE",
                "pageNo": page_no,
            },
        )


def compact_device(raw: dict) -> dict:
    fields = {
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
        "PCISwitch": "pci",
        "UVLEDSwitch": "uv_led",
        "illumination": "illumination",
        "SmartModeSwitch": "smart_mode",
        "StandbySensorSwitch": "standby_sensor",
        "ChildLockSwitch": "child_lock",
        "voicesettings": "voice",
        "AAL": "aal",
    }
    data = raw.get("data") or {}
    prop = data.get("property") or data
    sensors = {}
    timestamps = {}
    for source, target in fields.items():
        item = prop.get(source)
        if isinstance(item, dict) and "value" in item:
            sensors[target] = item.get("value")
            timestamps[target] = item.get("time")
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


def redact_openaccount(raw: dict) -> dict:
    redacted = json.loads(json.dumps(raw, ensure_ascii=False))

    def walk(value):
        if isinstance(value, dict):
            for key, child in list(value.items()):
                if key in {"sid", "token", "refreshToken", "uidToken"}:
                    value[key] = "<redacted>"
                else:
                    walk(child)
        elif isinstance(value, list):
            for item in value:
                walk(item)

    walk(redacted)
    return redacted
