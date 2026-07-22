import json
import re
import time
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Optional, Tuple

from plat_optics.domain.enums import CommandEncoding
from plat_optics.domain.errors import CommandError, SerialServerError
from plat_optics.domain.models import CommandParameter, CommandResult, CommandSpec
from plat_optics.hardware.serial_server import SerialServerManager


def _to_int(value: Any, name: str) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        raise CommandError("{} 必须是整数".format(name))


def _validate_range(value: int, name: str, minimum: int, maximum: int) -> None:
    if not (minimum <= value <= maximum):
        raise CommandError("{} 必须在 {} 到 {} 之间".format(name, minimum, maximum))


def _format_ascii(template: str, params: Dict[str, Any]) -> bytes:
    return template.format(**params).encode("ascii")


def _hex_template(template: str, params: Dict[str, Any]) -> bytes:
    return bytes.fromhex(template.format(**params))


def _echo_validator(request: bytes, response: bytes) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
    if request == response:
        return True, "返回值回显校验通过", None
    return False, "返回值不匹配，期望 {}，实际 {}".format(request.hex(" "), response.hex(" ")), None


def _exact_hex_validator(hex_text: str):
    expected = bytes.fromhex(hex_text)

    def validator(_request: bytes, response: bytes) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
        if response == expected:
            return True, "返回值精确校验通过", None
        return False, "返回值不匹配，期望 {}，实际 {}".format(expected.hex(" "), response.hex(" ")), None

    return validator


def _blackbody_validator(_request: bytes, response: bytes) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
    try:
        text = response.decode("ascii")
    except UnicodeDecodeError:
        return False, "黑体温度返回值不是ASCII", None
    match = re.match(r"^\*(\d{6})([HL])(\d{6})#$", text)
    if not match:
        return False, "黑体温度返回格式错误: {}".format(text), None
    return True, "黑体温度返回格式校验通过", {
        "set_temperature": int(match.group(1)) / 1000.0,
        "sign": match.group(2),
        "current_temperature": int(match.group(3)) / 1000.0,
    }


MOTOR_RESPONSE_TIMEOUT_SECONDS = 30.0
MOTOR_POLL_INTERVAL_SECONDS = 0.2
MOTOR_READY_BIT = 0x20
MOTOR_AXIS_BUSY_BITS = {1: 0x01, 2: 0x02, 3: 0x04, 4: 0x08}
MOTOR_ERROR_CODES = {
    0: "无错误",
    1: "初始化错误",
    2: "错误命令",
    3: "错误操作数",
    5: "通信错误",
    7: "未初始化",
    9: "过载错误",
    15: "命令溢出(命令字符串长度超过256)",
}


def _motor_parse_response(response: bytes) -> Dict[str, Any]:
    raw = bytes(response or b"")
    parsed = {"raw_hex": raw.hex(" ")}
    if not raw:
        raise CommandError("三轴电机无返回")
    frame = raw
    if frame.startswith(b"\xff"):
        frame = frame[1:]
    if frame.endswith(b"\xff"):
        frame = frame[:-1]
    if frame.endswith(b"\r\n"):
        frame = frame[:-2]
    if not frame.startswith(b"/0"):
        raise CommandError("三轴电机返回包格式错误: {}".format(raw.hex(" ")))
    body = frame[2:]
    if not body:
        raise CommandError("三轴电机返回包缺少状态字节: {}".format(raw.hex(" ")))
    status = body[0]
    data = body[1:]
    if data.endswith(b"\x03"):
        data = data[:-1]
    data_text = data.decode("ascii", errors="replace")
    data_int = None
    if data_text and data_text.lstrip("-").isdigit():
        data_int = int(data_text)
    error_code = status & 0x0F
    parsed.update({
        "status": status,
        "status_hex": "{:02x}".format(status),
        "ready": bool(status & MOTOR_READY_BIT),
        "error_code": error_code,
        "error_text": MOTOR_ERROR_CODES.get(error_code, "未知错误码"),
        "data_hex": data.hex(" "),
        "data_text": data_text,
        "data_int": data_int,
    })
    return parsed


def _motor_ensure_ok(response: bytes, context: str) -> Dict[str, Any]:
    parsed = _motor_parse_response(response)
    if parsed["error_code"] != 0:
        raise CommandError(
            "{}返回错误 {}: {}".format(
                context,
                parsed["error_code"],
                parsed["error_text"],
            )
        )
    return parsed


def _motor_axis_position_request(axis: int) -> bytes:
    return "/1aM{}R\r".format(axis).encode("ascii")


def _motor_command_plan(command_key: str, params: Dict[str, Any]) -> Tuple[List[int], Dict[int, int], bool]:
    if command_key == "set_horizontal_axis_pos_zero":
        return [1], {1: 0}, True
    if command_key == "set_vertical_axis_pos_zero":
        return [2], {2: 0}, True
    if command_key == "set_rotation_axis_pos_zero":
        return [3], {3: 0}, True
    if command_key == "set_horizontal_axis_pos":
        return [1], {1: _to_int(params.get("pos"), "pos")}, True
    if command_key == "set_vertical_axis_pos":
        return [2], {2: _to_int(params.get("pos"), "pos")}, True
    if command_key == "set_rotation_axis_pos":
        return [3], {3: _to_int(params.get("pos"), "pos")}, True
    if command_key in ("set_horizontal_axis_forword_move", "set_horizontal_axis_backword_move"):
        return [1], {}, True
    if command_key in ("set_vertical_axis_forword_move", "set_vertical_axis_backword_move"):
        return [2], {}, True
    if command_key in ("set_rotation_axis_forword_rotate", "set_rotation_axis_backword_rotate"):
        return [3], {}, True
    return [], {}, False


def _encode_delay_time(params: Dict[str, Any]) -> bytes:
    try:
        delay_time_us = Decimal(str(params.get("delay_time_us")))
    except (InvalidOperation, TypeError, ValueError):
        raise CommandError("delay_time_us 必须是有效数字")
    if not delay_time_us.is_finite():
        raise CommandError("delay_time_us 必须是有效数字")
    _validate_range(delay_time_us, "delay_time_us", Decimal("1"), Decimal("200"))
    delay_time_ns = delay_time_us * Decimal("1000")
    value_20ns = delay_time_ns / Decimal("20")
    if value_20ns != value_20ns.to_integral_value():
        raise CommandError("delay_time_us 必须以 0.02 us 为步进")
    value_16bit = int(value_20ns)
    byte2 = (value_16bit >> 8) & 0xFF
    byte3 = value_16bit & 0xFF
    checksum = (0xAB + byte2 + byte3) % 256
    return bytes([0x5A, 0xAB, byte2, byte3, checksum])


def _light_power_encoder(field_name: str, template: str):
    def encoder(params: Dict[str, Any]) -> bytes:
        value = _to_int(params.get(field_name), field_name)
        _validate_range(value, field_name, 0, 9999)
        return _format_ascii(template, {field_name: value})

    return encoder


def _temperature_encoder(params: Dict[str, Any]) -> bytes:
    celsius = _to_int(params.get("temperature"), "temperature")
    _validate_range(celsius, "temperature", 0, 999)
    protocol_value = celsius * 1000
    return _format_ascii("*{temperature:06d}#", {"temperature": protocol_value})


def _motor_text_encoder(field_name: str, template: str):
    def encoder(params: Dict[str, Any]) -> bytes:
        value = params.get(field_name)
        if value in (None, ""):
            raise CommandError("{} 不能为空".format(field_name))
        return _format_ascii(template, {field_name: value})

    return encoder


def _param(name: str, label: str, value_type: str = "str", minimum=None, maximum=None, default=None):
    return CommandParameter(name=name, label=label, value_type=value_type, minimum=minimum, maximum=maximum, default=default)


def _spec(device, key, label, encoding, template=None, params=None, wait_response=True, encoder=None, validator=None, desc=""):
    return CommandSpec(
        key=key,
        label=label,
        device_key=device,
        encoding=encoding,
        template=template,
        parameters=params or [],
        wait_response=wait_response,
        encoder=encoder,
        validator=validator,
        description=desc,
    )


COMMAND_REGISTRY = {
    "light_source": {
        "set_indicator_laser_power": _spec(
            "light_source", "set_indicator_laser_power", "设置指示激光功率", CommandEncoding.ASCII,
            params=[_param("power", "功率", "int", 0, 9999, 0)],
            encoder=_light_power_encoder("power", "*{power:04d}@"),
            validator=_echo_validator,
        ),
        "set_visible_light_power": _spec(
            "light_source", "set_visible_light_power", "设置可见光功率", CommandEncoding.ASCII,
            params=[_param("light", "功率", "int", 0, 9999, 0)],
            encoder=_light_power_encoder("light", "*{light:04d}!"),
            validator=_echo_validator,
        ),
        "set_blackbody_temperature": _spec(
            "light_source", "set_blackbody_temperature", "设置黑体温度", CommandEncoding.ASCII,
            params=[_param("temperature", "温度(℃)", "int", 0, 999, 0)],
            encoder=_temperature_encoder,
            validator=_blackbody_validator,
        ),
    },
    "three_axis_motor": {
        "set_horizontal_axis_pos_zero": _spec("three_axis_motor", "set_horizontal_axis_pos_zero", "水平轴归零", CommandEncoding.ASCII, template="/1aM1Z300000R\r"),
        "set_vertical_axis_pos_zero": _spec("three_axis_motor", "set_vertical_axis_pos_zero", "垂直轴归零", CommandEncoding.ASCII, template="/1aM2Z300000R\r"),
        "set_rotation_axis_pos_zero": _spec("three_axis_motor", "set_rotation_axis_pos_zero", "旋转轴归零", CommandEncoding.ASCII, template="/1aM3Z300000R\r"),
        "set_horizontal_axis_pos": _spec("three_axis_motor", "set_horizontal_axis_pos", "设置水平轴位置", CommandEncoding.ASCII, params=[_param("pos", "位置")], encoder=_motor_text_encoder("pos", "/1aM1B{pos}R\r")),
        "set_vertical_axis_pos": _spec("three_axis_motor", "set_vertical_axis_pos", "设置垂直轴位置", CommandEncoding.ASCII, params=[_param("pos", "位置")], encoder=_motor_text_encoder("pos", "/1aM2B{pos}R\r")),
        "set_rotation_axis_pos": _spec("three_axis_motor", "set_rotation_axis_pos", "设置旋转轴位置", CommandEncoding.ASCII, params=[_param("pos", "位置")], encoder=_motor_text_encoder("pos", "/1aM3B{pos}R\r")),
        "set_horizontal_axis_forword_move": _spec("three_axis_motor", "set_horizontal_axis_forword_move", "水平轴正向移动", CommandEncoding.ASCII, params=[_param("distance", "距离")], encoder=_motor_text_encoder("distance", "/1aM1C{distance}R\r")),
        "set_horizontal_axis_backword_move": _spec("three_axis_motor", "set_horizontal_axis_backword_move", "水平轴反向移动", CommandEncoding.ASCII, params=[_param("distance", "距离")], encoder=_motor_text_encoder("distance", "/1aM1E{distance}R\r")),
        "set_vertical_axis_forword_move": _spec("three_axis_motor", "set_vertical_axis_forword_move", "垂直轴正向移动", CommandEncoding.ASCII, params=[_param("distance", "距离")], encoder=_motor_text_encoder("distance", "/1aM2C{distance}R\r")),
        "set_vertical_axis_backword_move": _spec("three_axis_motor", "set_vertical_axis_backword_move", "垂直轴反向移动", CommandEncoding.ASCII, params=[_param("distance", "距离")], encoder=_motor_text_encoder("distance", "/1aM2E{distance}R\r")),
        "set_rotation_axis_forword_rotate": _spec("three_axis_motor", "set_rotation_axis_forword_rotate", "旋转轴正向旋转", CommandEncoding.ASCII, params=[_param("angle", "角度")], encoder=_motor_text_encoder("angle", "/1aM3C{angle}R\r")),
        "set_rotation_axis_backword_rotate": _spec("three_axis_motor", "set_rotation_axis_backword_rotate", "旋转轴反向旋转", CommandEncoding.ASCII, params=[_param("angle", "角度")], encoder=_motor_text_encoder("angle", "/1aM3E{angle}R\r")),
        "read_absolute_positions": _spec("three_axis_motor", "read_absolute_positions", "读取三轴绝对位置", CommandEncoding.DYNAMIC),
        "centering_1064nm_laser": _spec(
            "three_axis_motor",
            "centering_1064nm_laser",
            "1064nm激光对中",
            CommandEncoding.ASCII,
            params=[
                _param("horizontal_home_distance", "水平归零距离", "int"),
                _param("vertical_home_distance", "垂直归零距离", "int"),
                _param("horizontal_axis_pos", "水平位置", "int"),
                _param("vertical_axis_pos", "垂直位置", "int"),
            ],
        ),
    },
    "delay_module": {
        "open": _spec("delay_module", "open", "打开延时模块", CommandEncoding.HEX, template="5a ad 01 00 ae", validator=_exact_hex_validator("aa bb cc dd 01")),
        "close": _spec("delay_module", "close", "关闭延时模块", CommandEncoding.HEX, template="5a ad 00 00 ad", validator=_exact_hex_validator("aa bb cc dd 00")),
        "delay_time_add_4ns": _spec("delay_module", "delay_time_add_4ns", "延时增加4ns", CommandEncoding.HEX, template="5a ac 0a 00 b6", validator=_exact_hex_validator("aa bb cc dd 02")),
        "set_delay_time": _spec("delay_module", "set_delay_time", "设置延时时间", CommandEncoding.DYNAMIC, params=[_param("delay_time_us", "延时(us)", "float", 1, 200, 1)], encoder=_encode_delay_time, validator=_exact_hex_validator("aa bb cc dd 03")),
    },
    "rail_motor": {},
    "serial_laser": {},
}


class CommandService:
    def __init__(self, serial_manager: SerialServerManager, endpoints) -> None:
        self.serial_manager = serial_manager
        self.endpoints = endpoints

    def list_devices(self) -> List[str]:
        return list(COMMAND_REGISTRY.keys())

    def list_commands(self, device_key: str) -> List[CommandSpec]:
        return list(COMMAND_REGISTRY.get(device_key, {}).values())

    def get_command(self, device_key: str, command_key: str) -> CommandSpec:
        try:
            return COMMAND_REGISTRY[device_key][command_key]
        except KeyError:
            raise CommandError("未知命令: {}.{}".format(device_key, command_key))

    def build_request(self, spec: CommandSpec, params: Dict[str, Any]) -> bytes:
        params = params or {}
        if spec.encoder is not None:
            return spec.encoder(params)
        if spec.encoding == CommandEncoding.ASCII:
            return _format_ascii(spec.template or "", params)
        if spec.encoding == CommandEncoding.HEX:
            return _hex_template(spec.template or "", params)
        raise CommandError("命令缺少动态编码器: {}".format(spec.key))

    def execute(
        self,
        device_key: str,
        command_key: str,
        params: Dict[str, Any] = None,
        wait_response: Optional[bool] = None,
    ) -> CommandResult:
        spec = self.get_command(device_key, command_key)
        endpoint = self.endpoints[device_key]
        request = b""
        response = b""
        success = True
        message = "命令执行成功"
        parsed = None
        should_wait = spec.wait_response if wait_response is None else bool(wait_response)
        try:
            if device_key == "three_axis_motor":
                return self._execute_three_axis_motor(spec, params or {}, endpoint)
            request = self.build_request(spec, params or {})
            response = self.serial_manager.client(device_key).send(request, wait_response=should_wait)
            if spec.validator is not None and should_wait:
                success, message, parsed = spec.validator(request, response)
        except (CommandError, SerialServerError) as exc:
            success = False
            message = str(exc)
        return CommandResult(
            device_key=device_key,
            device_name=endpoint.display_name,
            command_key=command_key,
            command_label=spec.label,
            params=params or {},
            request_bytes=request,
            response_bytes=response,
            success=success,
            message=message,
            parsed=parsed,
        )

    def execute_raw(self, device_key: str, payload: bytes, wait_response: bool = True) -> CommandResult:
        endpoint = self.endpoints[device_key]
        response = b""
        success = True
        message = "原始指令发送成功"
        parsed = None
        try:
            response = self.serial_manager.client(device_key).send(payload, wait_response=wait_response)
            if device_key == "three_axis_motor" and wait_response and response:
                parsed = _motor_parse_response(response)
                if parsed["error_code"] != 0:
                    success = False
                    message = "三轴电机返回错误 {}: {}".format(parsed["error_code"], parsed["error_text"])
        except SerialServerError as exc:
            success = False
            message = str(exc)
        except CommandError as exc:
            success = False
            message = str(exc)
        return CommandResult(
            device_key=device_key,
            device_name=endpoint.display_name,
            command_key="raw",
            command_label="原始指令",
            params={"raw": payload.hex(" ")},
            request_bytes=payload,
            response_bytes=response,
            success=success,
            message=message,
            parsed=parsed,
        )

    def _execute_three_axis_motor(self, spec: CommandSpec, params: Dict[str, Any], endpoint) -> CommandResult:
        request = b""
        responses = []
        parsed = {"ack": None, "polls": [], "positions": {}, "expected_positions": {}}
        success = True
        message = "三轴电机执行并校验通过"
        try:
            client = self.serial_manager.client("three_axis_motor")
            if spec.key == "centering_1064nm_laser":
                request, responses, parsed = self._execute_motor_centering_1064(client, params or {})
            elif spec.key == "read_absolute_positions":
                request, responses, parsed = self._execute_motor_read_absolute_positions(client)
            else:
                request = self.build_request(spec, params)
                ack = client.send(request, wait_response=True)
                responses.append(ack)
                parsed["ack"] = _motor_ensure_ok(ack, spec.label)
                axes, expected_positions, read_positions = _motor_command_plan(spec.key, params)
                if axes:
                    poll_responses, polls = self._wait_motor_idle(client, axes)
                    responses.extend(poll_responses)
                    parsed["polls"] = polls
                parsed["expected_positions"] = expected_positions
                if read_positions:
                    position_responses, positions = self._read_motor_positions(client, axes)
                    responses.extend(position_responses)
                    parsed["positions"] = positions
                    self._verify_motor_positions(expected_positions, positions)
        except (CommandError, SerialServerError) as exc:
            success = False
            message = str(exc)
        return CommandResult(
            device_key="three_axis_motor",
            device_name=endpoint.display_name,
            command_key=spec.key,
            command_label=spec.label,
            params=params,
            request_bytes=request,
            response_bytes=b"\n".join(responses),
            success=success,
            message=message,
            parsed=parsed,
        )

    def _execute_motor_centering_1064(self, client, params: Dict[str, Any]):
        horizontal_home_distance = _to_int(params.get("horizontal_home_distance"), "horizontal_home_distance")
        vertical_home_distance = _to_int(params.get("vertical_home_distance"), "vertical_home_distance")
        horizontal_axis_pos = _to_int(params.get("horizontal_axis_pos"), "horizontal_axis_pos")
        vertical_axis_pos = _to_int(params.get("vertical_axis_pos"), "vertical_axis_pos")
        expected_positions = {1: horizontal_axis_pos, 2: vertical_axis_pos}
        steps = [
            (
                "归零",
                "/1aM1Z{}aM2Z{}W1W2R\r".format(horizontal_home_distance, vertical_home_distance).encode("ascii"),
                [1, 2],
                {1: 0, 2: 0},
            ),
            (
                "到位",
                "/1aM1B{}aM2B{}W1W2R\r".format(horizontal_axis_pos, vertical_axis_pos).encode("ascii"),
                [1, 2],
                expected_positions,
            ),
        ]
        request_parts = []
        responses = []
        parsed = {"steps": [], "positions": {}, "expected_positions": expected_positions}
        for label, payload, axes, _expected_after_step in steps:
            request_parts.append(payload)
            ack = client.send(payload, wait_response=True)
            responses.append(ack)
            step = {"label": label, "ack": _motor_ensure_ok(ack, "1064nm激光对中{}".format(label))}
            poll_responses, polls = self._wait_motor_idle(client, axes)
            responses.extend(poll_responses)
            step["polls"] = polls
            parsed["steps"].append(step)
        position_responses, positions = self._read_motor_positions(client, [1, 2])
        responses.extend(position_responses)
        parsed["positions"] = positions
        self._verify_motor_positions(expected_positions, positions)
        return b"\n".join(request_parts), responses, parsed

    def _execute_motor_read_absolute_positions(self, client):
        requests, responses, positions = self._read_motor_absolute_positions(client, [1, 2, 3])
        parsed = {
            "positions": positions,
            "axis_labels": {
                1: "水平绝对位置",
                2: "竖直绝对位置",
                3: "旋转绝对位置",
            },
        }
        return b"\n".join(requests), responses, parsed

    def _wait_motor_idle(self, client, axes: List[int]) -> Tuple[List[bytes], List[Dict[str, Any]]]:
        deadline = time.monotonic() + MOTOR_RESPONSE_TIMEOUT_SECONDS
        responses = []
        polls = []
        busy_bits = [MOTOR_AXIS_BUSY_BITS[axis] for axis in axes if axis in MOTOR_AXIS_BUSY_BITS]
        while time.monotonic() < deadline:
            raw = client.send(b"/1?aS\r", wait_response=True)
            responses.append(raw)
            parsed = _motor_ensure_ok(raw, "三轴电机忙状态查询")
            polls.append(parsed)
            busy_value = parsed.get("data_int")
            if busy_value is None:
                raise CommandError("三轴电机忙状态返回缺少数值: {}".format(raw.hex(" ")))
            if parsed.get("ready") and all((busy_value & bit) == 0 for bit in busy_bits):
                return responses, polls
            time.sleep(MOTOR_POLL_INTERVAL_SECONDS)
        raise CommandError("三轴电机执行超时，30秒内未返回空闲状态")

    def _read_motor_positions(self, client, axes: List[int]) -> Tuple[List[bytes], Dict[int, int]]:
        _requests, responses, positions = self._read_motor_absolute_positions(client, axes)
        return responses, positions

    def _read_motor_absolute_positions(self, client, axes: List[int]) -> Tuple[List[bytes], List[bytes], Dict[int, int]]:
        requests = []
        responses = []
        positions = {}
        for axis in axes:
            select_request = _motor_axis_position_request(axis)
            requests.append(select_request)
            select_response = client.send(select_request, wait_response=True)
            responses.append(select_response)
            _motor_ensure_ok(select_response, "选择三轴电机轴{}".format(axis))
            position_request = b"/1?0\r"
            requests.append(position_request)
            position_response = client.send(position_request, wait_response=True)
            responses.append(position_response)
            parsed = _motor_ensure_ok(position_response, "读取三轴电机轴{}位置".format(axis))
            position = parsed.get("data_int")
            if position is None:
                raise CommandError("读取三轴电机轴{}位置失败: {}".format(axis, position_response.hex(" ")))
            positions[axis] = position
        return requests, responses, positions

    @staticmethod
    def _verify_motor_positions(expected: Dict[int, int], positions: Dict[int, int]) -> None:
        mismatches = []
        for axis, target in expected.items():
            actual = positions.get(axis)
            if actual != target:
                mismatches.append("轴{}期望{}实际{}".format(axis, target, actual))
        if mismatches:
            raise CommandError("三轴电机位置校验失败: {}".format("；".join(mismatches)))

    @staticmethod
    def result_params_json(result: CommandResult) -> str:
        return json.dumps(result.params, ensure_ascii=False)

