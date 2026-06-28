import argparse
import time
from pathlib import Path

from plat_optics.domain.models import SerialEndpoint
from plat_optics.hardware.virtual_serial_server import (
    TcpSerialEndpointServer,
    VirtualSerialProfile,
    load_devices,
    selected_keys,
)


def parse_args():
    parser = argparse.ArgumentParser(description="Virtual TCP serial server for PLAT Optics")
    parser.add_argument("--config", default="config/devices.json", help="devices.json path")
    parser.add_argument("--bind-host", default="127.0.0.1", help="local address to listen on")
    parser.add_argument("--devices", default="", help="comma-separated device keys; empty means all")
    parser.add_argument("--unknown-mode", choices=["echo", "fixed", "none"], default="echo")
    parser.add_argument("--fixed-response-hex", default="aa bb cc dd ff")
    parser.add_argument("--delay-ms", type=int, default=0, help="delay every response")
    parser.add_argument("--chunk-size", type=int, default=0, help="split responses into chunks")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    config_path = Path(args.config)
    devices = load_devices(config_path)
    fixed_response = bytes.fromhex(args.fixed_response_hex)
    servers = []
    try:
        for key in selected_keys(devices, args.devices):
            item = devices[key]
            if item.get("transport", "tcp") != "tcp":
                print("- skip {}: virtual TCP server only supports tcp devices".format(key))
                continue
            endpoint = SerialEndpoint(
                device_key=key,
                display_name=item.get("display_name", key),
                transport="tcp",
                host=args.bind_host,
                port=int(item["port"]),
                connect_timeout_ms=int(item.get("connect_timeout_ms", 1000)),
                response_timeout_ms=int(item.get("response_timeout_ms", 2000)),
                idle_timeout_ms=int(item.get("idle_timeout_ms", 100)),
            )
            profile = VirtualSerialProfile(
                endpoint.device_key,
                endpoint.display_name,
                args.unknown_mode,
                fixed_response,
            )
            server = TcpSerialEndpointServer(
                endpoint.host,
                endpoint.port,
                profile,
                delay_ms=args.delay_ms,
                chunk_size=args.chunk_size,
            )
            server.start()
            servers.append(server)
        print("virtual serial servers are listening:")
        for server in servers:
            print(
                "- {} ({}) on {}:{}".format(
                    server.profile.display_name,
                    server.profile.device_key,
                    server.host,
                    server.port,
                )
            )
        print("set GUI device host to {} and keep the configured ports above for local testing".format(args.bind_host))
        print("press Ctrl+C to stop")
        while True:
            time.sleep(0.5)
    except KeyboardInterrupt:
        print("\nstopping virtual serial servers")
    finally:
        for server in servers:
            server.stop()


if __name__ == "__main__":
    main()
