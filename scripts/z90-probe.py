#!/usr/bin/env python3
import argparse
import socket
import time
from datetime import datetime


UDP_PORT = 11530

COMMANDS = {
    "query": "0000",
    "on": "5E35",
    "off": "5E11",
    "speed_1": "5201",
    "speed_2": "5202",
    "speed_3": "5203",
    "speed_4": "5204",
    "speed_5": "5205",
    "speed_6": "5206",
    "light_on": "5600",
    "light_off": "5611",
    "auto": "5101",
    "sleep": "5102",
    "turbo": "5103",
    "manual": "5105",
}


def normalize_mac(mac: str) -> str:
    cleaned = mac.replace(":", "").replace("-", "").replace(".", "").upper()
    if len(cleaned) != 12:
        raise ValueError(f"MAC must contain 12 hex digits, got {mac!r}")
    int(cleaned, 16)
    return cleaned


def make_wakeup(mac: str, dev_type: str) -> bytes:
    return bytes.fromhex(f"A104{mac}08000000F1{dev_type}050423")


def make_command(mac: str, dev_type: str, seq: int, command_hex: str) -> bytes:
    header = bytes.fromhex(f"A104{mac}0E00")
    seq_bytes = seq.to_bytes(2, "big")
    body = bytes.fromhex(f"F1{dev_type}050401A5A0{command_hex}0000")
    return header + seq_bytes + body


def parse_packet(data: bytes) -> dict:
    result = {
        "length": len(data),
        "hex": data.hex(),
        "looks_like_352": len(data) >= 2 and data[0] == 0xA1 and data[1] == 0x04,
    }
    if len(data) < 30 or data[0] != 0xA1:
        result["parsed"] = False
        result["reason"] = "short_or_invalid_header"
        return result

    seq = int.from_bytes(data[10:12], "big")
    dev_byte = data[13]
    if dev_byte == 2:
        model = "x83"
        base = 16
    elif dev_byte == 3:
        model = "x50"
        base = 24
    else:
        model = f"unknown_dev_type_{dev_byte}"
        base = 16

    result.update({"parsed": True, "seq": seq, "model_guess": model, "base": base})
    try:
        val_b3 = data[base + 3]
        mode_map = {1: "auto", 2: "sleep", 3: "turbo", 5: "manual"}
        pur_exp = data[base + 24] if data[base + 24] < 4 else 0
        pur_base = (data[base + 25] << 8) | data[base + 26]
        result["status"] = {
            "power": "ON" if data[base + 9] == 0x00 else "OFF",
            "speed": data[base + 4],
            "mode": mode_map.get(val_b3 & 0x0F, "None"),
            "pm25": (data[base + 12] << 8) | data[base + 13],
            "light": data[base + 8] == 0x00,
            "filter_installed": ((val_b3 & 0xF0) >> 4) in [1, 2],
            "total_purification": pur_base * (10**pur_exp),
        }
    except IndexError as exc:
        result["parse_error"] = f"packet too short for known offsets: {exc}"
    return result


def print_packet(prefix: str, data: bytes, addr=None) -> None:
    now = datetime.now().strftime("%H:%M:%S")
    where = f" from {addr[0]}:{addr[1]}" if addr else ""
    print(f"[{now}] {prefix}{where} len={len(data)} hex={data.hex()}", flush=True)
    parsed = parse_packet(data)
    if parsed.get("status"):
        print(f"  parsed: {parsed['status']}", flush=True)
    elif parsed.get("reason"):
        print(f"  parsed: no ({parsed['reason']})", flush=True)
    elif parsed.get("parse_error"):
        print(f"  parsed: partial {parsed}", flush=True)


def drain(sock: socket.socket, seconds: float, ignore_self_hex: set[str]) -> int:
    deadline = time.time() + seconds
    received = 0
    while time.time() < deadline:
        remaining = max(0.05, deadline - time.time())
        sock.settimeout(remaining)
        try:
            data, addr = sock.recvfrom(4096)
        except socket.timeout:
            break
        if data.hex() in ignore_self_hex:
            print_packet("recv self/broadcast echo", data, addr)
            continue
        received += 1
        print_packet("recv", data, addr)
    return received


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Probe a 352 purifier with the X83/X50 local UDP protocol, without Home Assistant."
    )
    parser.add_argument("--host", default="192.168.50.112")
    parser.add_argument("--mac", default="68:79:C4:DD:EA:CF")
    parser.add_argument("--model", choices=["x83", "x50", "both"], default="both")
    parser.add_argument("--command", choices=sorted(COMMANDS), default="query")
    parser.add_argument("--port", type=int, default=UDP_PORT)
    parser.add_argument("--timeout", type=float, default=3.0)
    parser.add_argument("--loops", type=int, default=3)
    parser.add_argument("--listen-only", action="store_true")
    args = parser.parse_args()

    mac = normalize_mac(args.mac)
    models = ["x83", "x50"] if args.model == "both" else [args.model]
    dev_types = {"x83": "02", "x50": "03"}

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
    except OSError:
        pass
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    sock.bind(("0.0.0.0", args.port))
    print(f"listening on 0.0.0.0:{args.port}")
    print(f"target host={args.host} mac={mac} command={args.command}")

    if args.listen_only:
        while True:
            data, addr = sock.recvfrom(4096)
            print_packet("recv", data, addr)

    seq = 1
    total_received = 0
    self_packets = set()
    for loop_idx in range(1, args.loops + 1):
        print(f"\n--- loop {loop_idx}/{args.loops} ---", flush=True)
        for model in models:
            dev_type = dev_types[model]
            wake = make_wakeup(mac, dev_type)
            cmd = make_command(mac, dev_type, seq, COMMANDS[args.command])
            seq += 1
            self_packets.update({wake.hex(), cmd.hex()})

            print_packet(f"send wakeup {model} to 255.255.255.255:{args.port}", wake)
            sock.sendto(wake, ("255.255.255.255", args.port))
            total_received += drain(sock, args.timeout, self_packets)

            print_packet(f"send {args.command} {model} to {args.host}:{args.port}", cmd)
            sock.sendto(cmd, (args.host, args.port))
            total_received += drain(sock, args.timeout, self_packets)

    if total_received == 0:
        print("\nNo non-echo UDP response received.")
        return 1
    print(f"\nReceived {total_received} non-echo UDP packet(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
