import ctypes
import logging
import os
import socket
import threading
import time
from ctypes import wintypes
from typing import Optional

from plat_optics.domain.errors import SerialServerError
from plat_optics.domain.models import SerialEndpoint


LOGGER = logging.getLogger(__name__)


class _Win32SerialPort:
    def __init__(self, endpoint: SerialEndpoint) -> None:
        self.endpoint = endpoint
        self._handle = None

    @property
    def is_open(self) -> bool:
        return self._handle is not None

    @property
    def in_waiting(self) -> int:
        if self._handle is None:
            return 0
        import ctypes
        from ctypes import wintypes

        errors = wintypes.DWORD()
        stat = _COMSTAT()
        if not ctypes.windll.kernel32.ClearCommError(self._handle, ctypes.byref(errors), ctypes.byref(stat)):
            raise OSError(ctypes.WinError())
        return int(stat.cbInQue)

    def open(self) -> None:
        if os.name != "nt":
            raise OSError("本机串口后备实现仅支持 Windows")
        if self._handle is not None:
            return
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.windll.kernel32
        kernel32.CreateFileW.argtypes = [
            wintypes.LPCWSTR,
            wintypes.DWORD,
            wintypes.DWORD,
            wintypes.LPVOID,
            wintypes.DWORD,
            wintypes.DWORD,
            wintypes.HANDLE,
        ]
        kernel32.CreateFileW.restype = wintypes.HANDLE
        path = "\\\\.\\{}".format(self.endpoint.port_name)
        handle = kernel32.CreateFileW(
            path,
            0xC0000000,
            0,
            None,
            3,
            0,
            None,
        )
        if handle == wintypes.HANDLE(-1).value:
            raise OSError(ctypes.WinError())
        self._handle = handle
        try:
            self._configure()
        except Exception:
            self.close()
            raise

    def close(self) -> None:
        if self._handle is None:
            return
        import ctypes

        ctypes.windll.kernel32.CloseHandle(self._handle)
        self._handle = None

    def reset_input_buffer(self) -> None:
        if self._handle is None:
            return
        import ctypes

        if not ctypes.windll.kernel32.PurgeComm(self._handle, 0x0008 | 0x0002):
            raise OSError(ctypes.WinError())

    def write(self, payload: bytes) -> int:
        if self._handle is None:
            raise OSError("串口未打开")
        import ctypes
        from ctypes import wintypes

        written = wintypes.DWORD()
        data = ctypes.create_string_buffer(bytes(payload))
        if not ctypes.windll.kernel32.WriteFile(self._handle, data, len(payload), ctypes.byref(written), None):
            raise OSError(ctypes.WinError())
        return int(written.value)

    def flush(self) -> None:
        if self._handle is None:
            return
        import ctypes

        ctypes.windll.kernel32.FlushFileBuffers(self._handle)

    def read(self, size: int) -> bytes:
        if self._handle is None:
            raise OSError("串口未打开")
        import ctypes
        from ctypes import wintypes

        size = max(1, int(size))
        buffer = ctypes.create_string_buffer(size)
        count = wintypes.DWORD()
        if not ctypes.windll.kernel32.ReadFile(self._handle, buffer, size, ctypes.byref(count), None):
            raise OSError(ctypes.WinError())
        return buffer.raw[:count.value]

    def _configure(self) -> None:
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.windll.kernel32
        dcb = _DCB()
        dcb.DCBlength = ctypes.sizeof(_DCB)
        if not kernel32.GetCommState(self._handle, ctypes.byref(dcb)):
            raise OSError(ctypes.WinError())
        dcb.BaudRate = int(self.endpoint.baudrate)
        dcb.ByteSize = int(self.endpoint.bytesize)
        dcb.Parity = {"N": 0, "O": 1, "E": 2, "M": 3, "S": 4}.get(self.endpoint.parity, 0)
        dcb.StopBits = {1: 0, 1.5: 1, 2: 2}.get(self.endpoint.stopbits, 2)
        dcb.fBitFields |= 0x00000001
        if not kernel32.SetCommState(self._handle, ctypes.byref(dcb)):
            raise OSError(ctypes.WinError())
        timeouts = _COMMTIMEOUTS()
        timeouts.ReadIntervalTimeout = 50
        timeouts.ReadTotalTimeoutMultiplier = 0
        timeouts.ReadTotalTimeoutConstant = 50
        timeouts.WriteTotalTimeoutMultiplier = 0
        timeouts.WriteTotalTimeoutConstant = int(self.endpoint.connect_timeout_ms)
        if not kernel32.SetCommTimeouts(self._handle, ctypes.byref(timeouts)):
            raise OSError(ctypes.WinError())
        kernel32.SetupComm(self._handle, 4096, 4096)
        kernel32.ClearCommError(self._handle, ctypes.byref(wintypes.DWORD()), ctypes.byref(_COMSTAT()))


class _DCB(ctypes.Structure):
    _fields_ = [
        ("DCBlength", wintypes.DWORD),
        ("BaudRate", wintypes.DWORD),
        ("fBitFields", wintypes.DWORD),
        ("wReserved", wintypes.WORD),
        ("XonLim", wintypes.WORD),
        ("XoffLim", wintypes.WORD),
        ("ByteSize", wintypes.BYTE),
        ("Parity", wintypes.BYTE),
        ("StopBits", wintypes.BYTE),
        ("XonChar", ctypes.c_char),
        ("XoffChar", ctypes.c_char),
        ("ErrorChar", ctypes.c_char),
        ("EofChar", ctypes.c_char),
        ("EvtChar", ctypes.c_char),
        ("wReserved1", wintypes.WORD),
    ]


class _COMMTIMEOUTS(ctypes.Structure):
    _fields_ = [
        ("ReadIntervalTimeout", wintypes.DWORD),
        ("ReadTotalTimeoutMultiplier", wintypes.DWORD),
        ("ReadTotalTimeoutConstant", wintypes.DWORD),
        ("WriteTotalTimeoutMultiplier", wintypes.DWORD),
        ("WriteTotalTimeoutConstant", wintypes.DWORD),
    ]


class _COMSTAT(ctypes.Structure):
    _fields_ = [
        ("Flags", wintypes.DWORD),
        ("cbInQue", wintypes.DWORD),
        ("cbOutQue", wintypes.DWORD),
    ]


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


class SerialPortClient:
    """Local COM client for Modbus RTU devices connected to this PC."""

    def __init__(self, endpoint: SerialEndpoint) -> None:
        self.endpoint = endpoint
        self._serial = None
        self._lock = threading.RLock()

    def connect(self) -> None:
        with self._lock:
            if self.is_connected():
                return
            try:
                import serial
            except ImportError:
                port = _Win32SerialPort(self.endpoint)
            else:
                port = serial.Serial()
                port.port = self.endpoint.port_name
                port.baudrate = self.endpoint.baudrate
                port.bytesize = self.endpoint.bytesize
                port.parity = self.endpoint.parity
                port.stopbits = self.endpoint.stopbits
                port.timeout = 0.05
                port.write_timeout = self.endpoint.connect_timeout_ms / 1000.0
            try:
                port.open()
            except Exception as exc:
                raise SerialServerError(
                    "{} 打开失败: {}".format(self.endpoint.endpoint_label, exc)
                )
            self._serial = port
            LOGGER.info("serial port connected: %s", self.endpoint.endpoint_label)

    def disconnect(self) -> None:
        with self._lock:
            port = self._serial
            self._serial = None
            if port is None:
                return
            try:
                port.close()
            except Exception:
                pass
            LOGGER.info("serial port disconnected: %s", self.endpoint.endpoint_label)

    def is_connected(self) -> bool:
        return self._serial is not None and bool(getattr(self._serial, "is_open", False))

    def send(self, payload: bytes, wait_response: bool = True) -> bytes:
        if not isinstance(payload, (bytes, bytearray)):
            raise SerialServerError("payload 必须是 bytes")
        with self._lock:
            if not self.is_connected():
                self.connect()
            assert self._serial is not None
            try:
                self._serial.reset_input_buffer()
                self._serial.write(bytes(payload))
                self._serial.flush()
            except Exception as exc:
                self.disconnect()
                raise SerialServerError("发送失败: {}".format(exc))
            if not wait_response:
                return b""
            return self.wait_response()

    def wait_response(self) -> bytes:
        if self._serial is None:
            raise SerialServerError("尚未连接")
        deadline = time.time() + self.endpoint.response_timeout_ms / 1000.0
        idle_seconds = self.endpoint.idle_timeout_ms / 1000.0
        chunks = []
        last_received = None
        while time.time() < deadline:
            try:
                available = int(getattr(self._serial, "in_waiting", 0) or 0)
                chunk = self._serial.read(available if available > 0 else 1)
            except Exception as exc:
                self.disconnect()
                raise SerialServerError("接收失败: {}".format(exc))
            if not chunk:
                if chunks and last_received is not None and time.time() - last_received >= idle_seconds:
                    break
                continue
            chunks.append(chunk)
            last_received = time.time()
            if idle_seconds <= 0:
                break
        if not chunks:
            raise SerialServerError("接收超时")
        return b"".join(chunks)


class SerialServerManager:
    def __init__(self, endpoints):
        self._clients = {}
        for key, endpoint in endpoints.items():
            if endpoint.transport == "serial":
                self._clients[key] = SerialPortClient(endpoint)
            else:
                self._clients[key] = SerialServerClient(endpoint)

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
