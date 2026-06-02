import logging
import socket
import threading
import time
from typing import Optional

from plat_optics.domain.errors import SerialServerError
from plat_optics.domain.models import SerialEndpoint


LOGGER = logging.getLogger(__name__)


class SerialServerClient:
    """TCP transparent-mode client for a ZLAN5143 serial server channel."""

    def __init__(self, endpoint: SerialEndpoint) -> None:
        self.endpoint = endpoint
        self._socket: Optional[socket.socket] = None
        self._lock = threading.RLock()

    def connect(self) -> None:
        with self._lock:
            if self.is_connected():
                return
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(self.endpoint.connect_timeout_ms / 1000.0)
            try:
                sock.connect((self.endpoint.host, self.endpoint.port))
                sock.settimeout(0.05)
            except OSError as exc:
                sock.close()
                raise SerialServerError(
                    "{} 连接失败: {}".format(self.endpoint.endpoint_label, exc)
                )
            self._socket = sock
            LOGGER.info("serial server connected: %s", self.endpoint.endpoint_label)

    def disconnect(self) -> None:
        with self._lock:
            sock = self._socket
            self._socket = None
            if sock is None:
                return
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            sock.close()
            LOGGER.info("serial server disconnected: %s", self.endpoint.endpoint_label)

    def is_connected(self) -> bool:
        return self._socket is not None

    def send(self, payload: bytes, wait_response: bool = True) -> bytes:
        if not isinstance(payload, (bytes, bytearray)):
            raise SerialServerError("payload 必须是 bytes")
        with self._lock:
            if not self.is_connected():
                self.connect()
            assert self._socket is not None
            try:
                self._socket.sendall(bytes(payload))
            except OSError as exc:
                self.disconnect()
                raise SerialServerError("发送失败: {}".format(exc))
            if not wait_response:
                return b""
            return self.wait_response()

    def wait_response(self) -> bytes:
        if self._socket is None:
            raise SerialServerError("尚未连接")
        deadline = time.time() + self.endpoint.response_timeout_ms / 1000.0
        idle_seconds = self.endpoint.idle_timeout_ms / 1000.0
        chunks = []
        last_received = None
        while time.time() < deadline:
            try:
                chunk = self._socket.recv(4096)
            except socket.timeout:
                if chunks and last_received is not None and time.time() - last_received >= idle_seconds:
                    break
                continue
            except OSError as exc:
                self.disconnect()
                raise SerialServerError("接收失败: {}".format(exc))
            if chunk == b"":
                self.disconnect()
                if chunks:
                    break
                raise SerialServerError("远端已断开")
            chunks.append(chunk)
            last_received = time.time()
            if idle_seconds <= 0:
                break
        if not chunks:
            raise SerialServerError("接收超时")
        return b"".join(chunks)


class SerialServerManager:
    def __init__(self, endpoints):
        self._clients = {key: SerialServerClient(endpoint) for key, endpoint in endpoints.items()}

    def client(self, device_key: str) -> SerialServerClient:
        if device_key not in self._clients:
            raise SerialServerError("未知设备: {}".format(device_key))
        return self._clients[device_key]

    def clients(self):
        return dict(self._clients)

    def connect_all(self):
        for client in self._clients.values():
            client.connect()

    def disconnect_all(self):
        for client in self._clients.values():
            client.disconnect()
