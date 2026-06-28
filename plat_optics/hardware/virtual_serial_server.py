import json
import re
import socket
import threading
import time
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Tuple


DELAY_RESPONSES = {
    bytes.fromhex("5a ad 01 00 ae"): bytes.fromhex("aa bb cc dd 01"),
    bytes.fromhex("5a ad 00 00 ad"): bytes.fromhex("aa bb cc dd 00"),
    bytes.fromhex("5a ac 0a 00 b6"): bytes.fromhex("aa bb cc dd 02"),
}


def normalize_hex(data: bytes) -> str:
    return data.hex(" ")


class VirtualSerialProfile:
    def __init__(
        self,
        device_key: str,
        display_name: str,
        unknown_mode: str,
        fixed_response: bytes,
        rules: Dict[Tuple[str, str], Optional[bytes]] = None,
        rules_lock: threading.RLock = None,
    ) -> None:
        self.device_key = device_key
        self.display_name = display_name
        self.unknown_mode = unknown_mode
        self.fixed_response = fixed_response
        self.rules = rules if rules is not None else {}
        self.rules_lock = rules_lock or threading.RLock()
        self._motor_lock = threading.RLock()
        self._motor_axis = 1
        self._motor_positions = {1: 0, 2: 0, 3: 0, 4: 0}
        self._motor_busy_until = {1: 0.0, 2: 0.0, 3: 0.0, 4: 0.0}

    def response_for(self, request: bytes) -> Optional[bytes]:
        response, _source = self.resolve_response(request)
        return response

    def resolve_response(self, request: bytes) -> Tuple[Optional[bytes], str]:
        custom = self._custom_response(request)
        if custom is not None:
            return custom
        if self.device_key == "light_source":
            return self._light_source_response(request)
        if self.device_key == "delay_module":
            return self._delay_module_response(request)
        if self.device_key == "three_axis_motor":
            return self._three_axis_motor_response(request)
        return self._fallback_response(request)

    def _custom_response(self, request: bytes) -> Optional[Tuple[Optional[bytes], str]]:
        request_hex = normalize_hex(request)
        with self.rules_lock:
            if (self.device_key, request_hex) in self.rules:
                response = self.rules[(self.device_key, request_hex)]
                return response, "指定回复" if response is not None else "指定不回复"
            if ("*", request_hex) in self.rules:
                response = self.rules[("*", request_hex)]
                return response, "指定回复" if response is not None else "指定不回复"
        return None

    def _light_source_response(self, request: bytes) -> Tuple[Optional[bytes], str]:
        if re.match(br"^\*\d{4}[@!]$", request):
            return request, "协议回显"
        match = re.match(br"^\*(\d{6})#$", request)
        if match:
            value = match.group(1)
            return b"*" + value + b"H" + value + b"#", "黑体温度协议"
        return self._fallback_response(request)

    def _delay_module_response(self, request: bytes) -> Tuple[Optional[bytes], str]:
        if request in DELAY_RESPONSES:
            return DELAY_RESPONSES[request], "延时模块ACK"
        if self._is_delay_time_request(request):
            return bytes.fromhex("aa bb cc dd 03"), "延时设置ACK"
        return self._fallback_response(request)

    def _three_axis_motor_response(self, request: bytes) -> Tuple[Optional[bytes], str]:
        if not request.startswith(b"/1") or not request.endswith(b"\r"):
            return self._fallback_response(request)
        with self._motor_lock:
            text = request.decode("ascii", errors="ignore")
            if text == "/1?aS\r":
                busy = self._motor_busy_mask()
                status = 0x20 if busy == 0 else 0x00
                return self._motor_response(status, str(busy).encode("ascii")), "三轴忙状态"
            if text == "/1?0\r":
                position = self._motor_positions.get(self._motor_axis, 0)
                return self._motor_response(0x20, str(position).encode("ascii")), "三轴当前位置"
            if re.fullmatch(r"/1aM[1-5]R\r", text):
                self._motor_axis = int(text[4])
                return self._motor_response(0x00), "三轴选轴"
            if "?0R" in text:
                return self._motor_response(0x23), "三轴错误操作数"
            if self._apply_motor_command(text):
                return self._motor_response(0x00), "三轴运动ACK"
        return self._fallback_response(request)

    def _motor_busy_mask(self) -> int:
        now = time.time()
        mask = 0
        for axis, busy_until in self._motor_busy_until.items():
            if busy_until > now:
                mask |= 1 << (axis - 1)
        return mask

    @staticmethod
    def _motor_response(status: int, data: bytes = b"") -> bytes:
        return b"\xff/0" + bytes([status]) + data + b"\x03\r\n\xff"

    def _apply_motor_command(self, text: str) -> bool:
        body = text[2:-1]
        if body.endswith("R"):
            body = body[:-1]
        axis = self._motor_axis
        moved_axes = set()
        index = 0
        while index < len(body):
            axis_match = re.match(r"aM([1-5])", body[index:])
            if axis_match:
                axis = int(axis_match.group(1))
                self._motor_axis = axis
                index += len(axis_match.group(0))
                continue
            command_match = re.match(r"([ZABCE])(-?\d+)", body[index:])
            if command_match:
                command = command_match.group(1)
                value = int(command_match.group(2))
                if command == "Z":
                    self._motor_positions[axis] = 0
                elif command in ("A", "B"):
                    self._motor_positions[axis] = value
                elif command == "C":
                    self._motor_positions[axis] = self._motor_positions.get(axis, 0) + value
                elif command == "E":
                    self._motor_positions[axis] = self._motor_positions.get(axis, 0) - value
                moved_axes.add(axis)
                index += len(command_match.group(0))
                continue
            wait_match = re.match(r"W[1-5]", body[index:])
            if wait_match:
                index += len(wait_match.group(0))
                continue
            if body[index].isspace():
                index += 1
                continue
            index += 1
        if not moved_axes:
            return body.startswith("aM")
        busy_until = time.time() + 0.35
        for moved_axis in moved_axes:
            self._motor_busy_until[moved_axis] = busy_until
        return True

    @staticmethod
    def _is_delay_time_request(request: bytes) -> bool:
        if len(request) != 5 or request[0] != 0x5A or request[1] != 0xAB:
            return False
        checksum = (0xAB + request[2] + request[3]) % 256
        return request[4] == checksum

    def _fallback_response(self, request: bytes) -> Tuple[Optional[bytes], str]:
        if self.unknown_mode == "echo":
            return request, "未知指令回显"
        if self.unknown_mode == "fixed":
            return self.fixed_response, "未知指令固定回复"
        return None, "未知指令不回复"


class TcpSerialEndpointServer:
    def __init__(
        self,
        host: str,
        port: int,
        profile: VirtualSerialProfile,
        delay_ms: int = 0,
        chunk_size: int = 0,
        verbose: bool = True,
        event_callback: Optional[Callable[[dict], None]] = None,
    ) -> None:
        self.host = host
        self.port = int(port)
        self.profile = profile
        self.delay_ms = int(delay_ms)
        self.chunk_size = int(chunk_size)
        self.verbose = verbose
        self.event_callback = event_callback
        self._stop = threading.Event()
        self._sock = None
        self._thread = None

    def start(self) -> None:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((self.host, self.port))
        sock.listen(20)
        sock.settimeout(0.2)
        self._sock = sock
        self.port = sock.getsockname()[1]
        self._thread = threading.Thread(target=self._serve)
        self._thread.daemon = True
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
        if self._thread is not None:
            self._thread.join(1.0)

    def _serve(self) -> None:
        while not self._stop.is_set():
            try:
                assert self._sock is not None
                conn, addr = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            thread = threading.Thread(target=self._handle_client, args=(conn, addr))
            thread.daemon = True
            thread.start()

    def _handle_client(self, conn, addr) -> None:
        label = "{} {}:{} [{}]".format(self.profile.device_key, self.host, self.port, addr[0])
        self._log("client connected: {}".format(label))
        with conn:
            conn.settimeout(0.2)
            while not self._stop.is_set():
                try:
                    data = conn.recv(4096)
                except socket.timeout:
                    continue
                except OSError:
                    break
                if not data:
                    break
                self._log("[{}] rx: {}".format(self.profile.device_key, data.hex(" ")))
                response, source = self.profile.resolve_response(data)
                if response is None:
                    self._emit_event(addr, data, response, source)
                    self._log("[{}] tx: <none>".format(self.profile.device_key))
                    continue
                if self.delay_ms:
                    time.sleep(self.delay_ms / 1000.0)
                self._send_response(conn, response)
                self._emit_event(addr, data, response, source)
                self._log("[{}] tx: {}".format(self.profile.device_key, response.hex(" ")))
        self._log("client disconnected: {}".format(label))

    def _send_response(self, conn, response: bytes) -> None:
        if self.chunk_size <= 0:
            conn.sendall(response)
            return
        for index in range(0, len(response), self.chunk_size):
            conn.sendall(response[index:index + self.chunk_size])
            time.sleep(0.01)

    def _emit_event(self, addr, request: bytes, response: Optional[bytes], source: str) -> None:
        if self.event_callback is None:
            return
        self.event_callback({
            "timestamp": time.strftime("%H:%M:%S"),
            "device_key": self.profile.device_key,
            "display_name": self.profile.display_name,
            "endpoint": "{}:{}".format(self.host, self.port),
            "peer": "{}:{}".format(addr[0], addr[1]),
            "request": request,
            "response": response,
            "source": source,
        })

    def _log(self, message: str) -> None:
        if self.verbose:
            print(message)


class VirtualSerialServerManager:
    def __init__(self, event_callback: Optional[Callable[[dict], None]] = None) -> None:
        self.event_callback = event_callback
        self._rules: Dict[Tuple[str, str], Optional[bytes]] = {}
        self._rules_lock = threading.RLock()
        self._servers: List[TcpSerialEndpointServer] = []
        self._lock = threading.RLock()

    def is_running(self) -> bool:
        with self._lock:
            return bool(self._servers)

    def start(
        self,
        endpoints,
        host: str = "127.0.0.1",
        unknown_mode: str = "echo",
        fixed_response: bytes = None,
        delay_ms: int = 0,
        chunk_size: int = 0,
        verbose: bool = False,
    ) -> None:
        with self._lock:
            if self._servers:
                raise RuntimeError("虚拟串口服务器已在运行")
            fixed_response = fixed_response if fixed_response is not None else bytes.fromhex("aa bb cc dd ff")
            started = []
            try:
                for key, endpoint in endpoints.items():
                    if getattr(endpoint, "transport", "tcp") != "tcp":
                        continue
                    profile = VirtualSerialProfile(
                        key,
                        endpoint.display_name,
                        unknown_mode,
                        fixed_response,
                        self._rules,
                        self._rules_lock,
                    )
                    server = TcpSerialEndpointServer(
                        host,
                        endpoint.port,
                        profile,
                        delay_ms=delay_ms,
                        chunk_size=chunk_size,
                        verbose=verbose,
                        event_callback=self.event_callback,
                    )
                    server.start()
                    started.append(server)
                self._servers = started
            except Exception:
                for server in started:
                    server.stop()
                raise

    def stop(self) -> None:
        with self._lock:
            servers = self._servers
            self._servers = []
        for server in servers:
            server.stop()

    def listening_endpoints(self) -> List[str]:
        with self._lock:
            return [
                "{}({}) {}:{}".format(
                    server.profile.display_name,
                    server.profile.device_key,
                    server.host,
                    server.port,
                )
                for server in self._servers
            ]

    def set_rule(self, device_key: str, request_hex: str, response_hex: str) -> None:
        request = bytes.fromhex(request_hex)
        response = bytes.fromhex(response_hex) if response_hex.strip() else None
        with self._rules_lock:
            self._rules[(device_key, normalize_hex(request))] = response

    def remove_rule(self, device_key: str, request_hex: str) -> None:
        request = bytes.fromhex(request_hex)
        with self._rules_lock:
            self._rules.pop((device_key, normalize_hex(request)), None)

    def rules(self):
        with self._rules_lock:
            items = []
            for (device_key, request_hex), response in sorted(self._rules.items()):
                items.append({
                    "device_key": device_key,
                    "request_hex": request_hex,
                    "response_hex": "" if response is None else normalize_hex(response),
                })
            return items


def load_devices(path: Path) -> Dict[str, dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    devices = data.get("serial_devices")
    if not isinstance(devices, dict) or not devices:
        raise ValueError("{} must contain serial_devices".format(path))
    return devices


def selected_keys(devices: Dict[str, dict], value: str) -> Iterable[str]:
    if not value:
        return devices.keys()
    keys = [item.strip() for item in value.split(",") if item.strip()]
    unknown = [key for key in keys if key not in devices]
    if unknown:
        raise ValueError("unknown device key(s): {}".format(", ".join(unknown)))
    return keys
