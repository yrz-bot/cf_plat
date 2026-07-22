import threading
from typing import Dict, List, Tuple

from plat_optics.domain.errors import CommandError, SerialServerError
from plat_optics.domain.models import CommandResult


RAIL_DEVICE_KEY = "rail_motor"


MODBUS_ERROR_CODES = {
    0x01: "功能码错误",
    0x02: "访问地址错误",
    0x03: "错误的数据",
    0x08: "CRC 校验错误",
}


def modbus_crc(data: bytes) -> int:
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            if crc & 0x0001:
                crc = (crc >> 1) ^ 0xA001
            else:
                crc >>= 1
    return crc & 0xFFFF


def build_write_single_register(slave_id: int, address: int, value: int) -> bytes:
    body = bytes([
        slave_id & 0xFF,
        0x06,
        (address >> 8) & 0xFF,
        address & 0xFF,
        (value >> 8) & 0xFF,
        value & 0xFF,
    ])
    crc = modbus_crc(body)
    return body + bytes([crc & 0xFF, (crc >> 8) & 0xFF])


def split_signed_32(value: int) -> Tuple[int, int]:
    unsigned = int(value) & 0xFFFFFFFF
    return (unsigned >> 16) & 0xFFFF, unsigned & 0xFFFF


class RailMotorService:
    def __init__(self, serial_manager, endpoints, config_provider) -> None:
        self.serial_manager = serial_manager
        self.endpoints = endpoints
        self.config_provider = config_provider
        self._operation_lock = threading.Lock()
        self._send_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._operation_generation = 0
        self._pending_stop_requests = 0

    def reserve_operation(self) -> int:
        with self._state_lock:
            return self._operation_generation

    def request_stop(self) -> int:
        with self._state_lock:
            self._operation_generation += 1
            self._pending_stop_requests += 1
            return self._operation_generation

    def run_continuous(self, direction: str, speed_rpm: int = None, operation_token: int = None) -> CommandResult:
        if operation_token is None:
            operation_token = self.reserve_operation()
        cfg = self.config_provider()
        continuous = cfg["continuous"]
        sign = self._direction_sign(direction, continuous)
        speed = self._positive_int(
            speed_rpm if speed_rpm is not None else continuous["default_speed_rpm"],
            "speed_rpm",
        )
        accel = self._positive_int(continuous["default_accel_ms_per_1000rpm"], "accel")
        decel = self._positive_int(continuous["default_decel_ms_per_1000rpm"], "decel")
        signed_speed = sign * speed
        return self._execute_steps(
            "continuous_{}".format(direction),
            "导轨{}连续运行".format("左移" if direction == "left" else "右移"),
            {
                "direction": direction,
                "speed_rpm": speed,
                "signed_speed_rpm": signed_speed,
                "accel_ms_per_1000rpm": accel,
                "decel_ms_per_1000rpm": decel,
            },
            [
                (0x6200, 0x0002),
                (0x6203, signed_speed),
                (0x6204, accel),
                (0x6205, decel),
                (0x6002, 0x0010),
            ],
            operation_token=operation_token,
        )

    def move_relative(self, direction: str, pulses: int, operation_token: int = None) -> CommandResult:
        if operation_token is None:
            operation_token = self.reserve_operation()
        cfg = self.config_provider()
        continuous = cfg["continuous"]
        jog = cfg["jog"]
        sign = self._direction_sign(direction, continuous)
        distance = sign * self._positive_int(pulses, "pulses")
        high, low = split_signed_32(distance)
        speed = self._positive_int(jog["speed_rpm"], "speed_rpm")
        accel = self._positive_int(jog["accel_ms_per_1000rpm"], "accel")
        decel = self._positive_int(jog["decel_ms_per_1000rpm"], "decel")
        return self._execute_steps(
            "relative_{}".format(direction),
            "导轨{}一步".format("左移" if direction == "left" else "右移"),
            {
                "direction": direction,
                "pulses": abs(int(pulses)),
                "signed_pulses": distance,
                "speed_rpm": speed,
                "accel_ms_per_1000rpm": accel,
                "decel_ms_per_1000rpm": decel,
            },
            [
                (0x6200, 0x0041),
                (0x6201, high),
                (0x6202, low),
                (0x6203, speed),
                (0x6204, accel),
                (0x6205, decel),
                (0x6002, 0x0010),
            ],
            operation_token=operation_token,
        )

    def stop(self, stop_request: int = None) -> CommandResult:
        return self._execute_stop("stop", "导轨停止", stop_request)

    def emergency_stop(self, stop_request: int = None) -> CommandResult:
        return self._execute_stop("emergency_stop", "导轨急停", stop_request)

    def home(self, operation_token: int = None) -> CommandResult:
        if operation_token is None:
            operation_token = self.reserve_operation()
        cfg = self.config_provider()
        home = cfg["home"]
        mode = self._non_negative_int(home["mode"], "mode")
        high = self._positive_int(home["high_speed_rpm"], "high_speed_rpm")
        low = self._positive_int(home["low_speed_rpm"], "low_speed_rpm")
        accel = self._positive_int(home["accel_ms_per_1000rpm"], "accel")
        decel = self._positive_int(home["decel_ms_per_1000rpm"], "decel")
        return self._execute_steps(
            "home",
            "导轨回零",
            {
                "mode": mode,
                "high_speed_rpm": high,
                "low_speed_rpm": low,
                "accel_ms_per_1000rpm": accel,
                "decel_ms_per_1000rpm": decel,
            },
            [
                (0x600A, mode),
                (0x600F, high),
                (0x6010, low),
                (0x6011, accel),
                (0x6012, decel),
                (0x6002, 0x0020),
            ],
            operation_token=operation_token,
        )

    def clear_alarm(self, operation_token: int = None) -> CommandResult:
        if operation_token is None:
            operation_token = self.reserve_operation()
        return self._execute_steps(
            "clear_alarm",
            "导轨清报警",
            {},
            [(0x0033, 0x1111)],
            operation_token=operation_token,
        )

    def _execute_stop(self, command_key: str, command_label: str, stop_request: int = None) -> CommandResult:
        if stop_request is None:
            stop_request = self.request_stop()
        try:
            return self._execute_steps(
                command_key,
                command_label,
                {},
                [(0x6002, 0x0040)],
                interrupt=True,
            )
        finally:
            self._complete_stop_request()

    def _execute_steps(
        self,
        command_key: str,
        command_label: str,
        params: Dict,
        steps: List[Tuple[int, int]],
        operation_token: int = None,
        interrupt: bool = False,
    ) -> CommandResult:
        endpoint = self.endpoints[RAIL_DEVICE_KEY]
        requests = []
        responses = []
        success = True
        message = "命令执行成功"
        try:
            client = self.serial_manager.client(RAIL_DEVICE_KEY)
            if interrupt:
                for address, value in steps:
                    self._write_register(client, endpoint.slave_id, address, value, requests, responses)
            else:
                if operation_token is None:
                    operation_token = self.reserve_operation()
                with self._operation_lock:
                    self._ensure_operation_current(operation_token)
                    for address, value in steps:
                        self._write_register(
                            client,
                            endpoint.slave_id,
                            address,
                            value,
                            requests,
                            responses,
                            operation_token,
                        )
        except (CommandError, SerialServerError) as exc:
            success = False
            message = str(exc)
        return CommandResult(
            device_key=RAIL_DEVICE_KEY,
            device_name=endpoint.display_name,
            command_key=command_key,
            command_label=command_label,
            params=params,
            request_bytes=b"".join(requests),
            response_bytes=b"".join(responses),
            success=success,
            message=message,
            parsed={
                "requests": [item.hex(" ") for item in requests],
                "responses": [item.hex(" ") for item in responses],
            },
        )

    def _write_register(
        self,
        client,
        slave_id: int,
        address: int,
        value: int,
        requests: List[bytes],
        responses: List[bytes],
        operation_token: int = None,
    ) -> None:
        request = build_write_single_register(slave_id, address, int(value) & 0xFFFF)
        with self._send_lock:
            if operation_token is not None:
                self._ensure_operation_current(operation_token)
            requests.append(request)
            response = client.send(request, wait_response=True)
        responses.append(response)
        self._validate_write_response(request, response)

    def _ensure_operation_current(self, operation_token: int) -> None:
        with self._state_lock:
            if self._pending_stop_requests or operation_token != self._operation_generation:
                raise CommandError("导轨命令已被停止指令取消")

    def _complete_stop_request(self) -> None:
        with self._state_lock:
            self._pending_stop_requests = max(0, self._pending_stop_requests - 1)

    @staticmethod
    def _validate_write_response(request: bytes, response: bytes) -> None:
        if len(response) >= 5 and response[0] == request[0] and response[1] == (request[1] | 0x80):
            RailMotorService._validate_crc(response)
            code = response[2]
            raise CommandError("导轨电机返回错误 {}: {}".format(code, MODBUS_ERROR_CODES.get(code, "未知错误")))
        RailMotorService._validate_crc(response)
        if response != request:
            raise CommandError(
                "导轨电机返回值不匹配，期望 {}，实际 {}".format(
                    request.hex(" "),
                    response.hex(" "),
                )
            )

    @staticmethod
    def _validate_crc(frame: bytes) -> None:
        if len(frame) < 4:
            raise CommandError("导轨电机返回包过短: {}".format(frame.hex(" ")))
        expected = modbus_crc(frame[:-2])
        actual = frame[-2] | (frame[-1] << 8)
        if expected != actual:
            raise CommandError("导轨电机返回 CRC 错误: {}".format(frame.hex(" ")))

    @staticmethod
    def _direction_sign(direction: str, cfg: Dict) -> int:
        if direction == "left":
            return int(cfg["left_direction"])
        if direction == "right":
            return int(cfg["right_direction"])
        raise CommandError("未知导轨方向: {}".format(direction))

    @staticmethod
    def _positive_int(value, name: str) -> int:
        try:
            parsed = int(value)
        except (TypeError, ValueError):
            raise CommandError("{} 必须是整数".format(name))
        if parsed <= 0:
            raise CommandError("{} 必须为正整数".format(name))
        return parsed

    @staticmethod
    def _non_negative_int(value, name: str) -> int:
        try:
            parsed = int(value)
        except (TypeError, ValueError):
            raise CommandError("{} 必须是整数".format(name))
        if parsed < 0:
            raise CommandError("{} 必须为非负整数".format(name))
        return parsed
