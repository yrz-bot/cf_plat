import argparse
import json
import socket
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description="Smoke test ZLAN5143 TCP transparent serial endpoint")
    parser.add_argument("--config", default="config/devices.json")
    parser.add_argument("--device", default="light_source")
    parser.add_argument("--hex", default="5a ad 01 00 ae")
    args = parser.parse_args()
    data = json.loads(Path(args.config).read_text(encoding="utf-8"))
    device = data["serial_devices"][args.device]
    if device.get("transport", "tcp") != "tcp":
        raise SystemExit("{} is a local serial device; this script only tests TCP serial servers".format(args.device))
    payload = bytes.fromhex(args.hex)
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(device["connect_timeout_ms"] / 1000.0)
    print("connect {}:{} ...".format(device["host"], device["port"]))
    sock.connect((device["host"], device["port"]))
    sock.settimeout(device["response_timeout_ms"] / 1000.0)
    print("tx:", payload.hex(" "))
    sock.sendall(payload)
    try:
        response = sock.recv(4096)
        print("rx:", response.hex(" "))
    except socket.timeout:
        print("timeout waiting response")
    finally:
        sock.close()


if __name__ == "__main__":
    main()

