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
LOGIN_PATH = "/api/v1/enduser/login"


def sign(path: str, ts: str) -> str:
    return hashlib.md5(f"{APP_ID}{path}{ts}".encode()).hexdigest()


def redact(value: str | None) -> str:
    if not value:
        return ""
    if len(value) <= 12:
        return "***"
    return f"{value[:6]}...{value[-6:]}"


def post_json(path: str, token: str, payload: dict) -> dict:
    ts = str(int(time.time()))
    body = json.dumps(payload, ensure_ascii=False).encode()
    req = urllib.request.Request(
        f"{HOST}{path}",
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json;charset=utf-8",
            "Authorization": f"Token {token}",
            "ts": ts,
            "sign": sign(path, ts),
            "User-Agent": "z90-352-lab/0.1",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(errors="replace")
        raise RuntimeError(f"HTTP {exc.code}: {detail}") from exc


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Validate 352 account login signing extracted from the 352Life APK."
    )
    parser.add_argument("--account", default=os.getenv("Z90_352_ACCOUNT"))
    parser.add_argument("--password", default=os.getenv("Z90_352_PASSWORD"))
    parser.add_argument("--area", default=os.getenv("Z90_352_AREA", "+86"))
    parser.add_argument("--show-token", action="store_true")
    args = parser.parse_args()

    account = args.account or input("352 account: ").strip()
    password = args.password or getpass.getpass("352 password: ")
    if not account or not password:
        print("missing account or password", file=sys.stderr)
        return 2

    data = post_json(
        LOGIN_PATH,
        "",
        {"account": account, "password": password, "area": args.area.lstrip("+")},
    )
    if data.get("code") not in (0, 200, "0", "200"):
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return 1

    token_data = data.get("data") or {}
    access_token = token_data.get("access_token")
    refresh_token = token_data.get("refresh_token")
    print("352 login ok")
    print(f"open_id: {token_data.get('open_id', '')}")
    print(f"access_token: {access_token if args.show_token else redact(access_token)}")
    print(f"refresh_token: {refresh_token if args.show_token else redact(refresh_token)}")
    print(f"expires_in: {token_data.get('expires_in', '')}")
    print(f"expires_at: {token_data.get('expires_at', '')}")
    print()
    print("next: this access_token is passed by the app to Aliyun LoginBusiness.authCodeLogin().")
    print("      It is not the final iotToken used by /thing/properties/get.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
