import threading
import unittest
from pathlib import Path

from plat_optics.domain.models import SerialEndpoint
from plat_optics.services.config_service import ConfigService
from plat_optics.services.rail_motor_service import (
    RailMotorService,
    build_write_single_register,
    modbus_crc,
)


class EchoClient:
    def __init__(self):
        self.requests = []

    def send(self, payload, wait_response=True):
        self.requests.append(bytes(payload))
        return bytes(payload)


class BlockingEchoClient(EchoClient):
    def __init__(self, block_on_request):
        super().__init__()
        self.block_on_request = int(block_on_request)
        self.blocked = threading.Event()
        self.release = threading.Event()

    def send(self, payload, wait_response=True):
        self.requests.append(bytes(payload))
        if len(self.requests) == self.block_on_request:
            self.blocked.set()
            if not self.release.wait(2.0):
                raise RuntimeError("test client release timed out")
        return bytes(payload)


class FakeManager:
    def __init__(self, client=None):
        self.echo = client or EchoClient()

    def client(self, device_key):
        return self.echo


def rail_config():
    return {
        "continuous": {
            "default_speed_rpm": 600,
            "default_accel_ms_per_1000rpm": 50,
            "default_decel_ms_per_1000rpm": 50,
            "left_direction": -1,
            "right_direction": 1,
        },
        "jog": {
            "default_step_pulses": 100,
            "preset_steps_pulses": [100, 1000, 10000],
            "speed_rpm": 600,
            "accel_ms_per_1000rpm": 50,
            "decel_ms_per_1000rpm": 50,
        },
        "home": {
            "mode": 0,
            "high_speed_rpm": 100,
            "low_speed_rpm": 30,
            "accel_ms_per_1000rpm": 100,
            "decel_ms_per_1000rpm": 100,
        },
    }


def rail_service(client=None):
    manager = FakeManager(client)
    endpoints = {
        "rail_motor": SerialEndpoint(
            device_key="rail_motor",
            display_name="导轨电机",
            transport="serial",
            port_name="COM3",
            baudrate=38400,
            bytesize=8,
            parity="N",
            stopbits=2,
            slave_id=1,
            connect_timeout_ms=1000,
            response_timeout_ms=2000,
            idle_timeout_ms=100,
        )
    }
    return RailMotorService(manager, endpoints, rail_config), manager


class RailMotorProtocolTests(unittest.TestCase):
    def test_modbus_crc_matches_protocol_examples(self):
        self.assertEqual(modbus_crc(bytes.fromhex("01 06 62 00 00 41")), 0x4256)
        self.assertEqual(build_write_single_register(1, 0x6200, 0x0041).hex(" "), "01 06 62 00 00 41 56 42")
        self.assertEqual(build_write_single_register(1, 0x6002, 0x0040).hex(" "), "01 06 60 02 00 40 37 fa")

    def test_relative_right_10000_matches_protocol_example(self):
        service, _manager = rail_service()
        result = service.move_relative("right", 10000)
        frames = result.parsed["requests"]
        self.assertTrue(result.success)
        self.assertEqual(frames[0], "01 06 62 00 00 41 56 42")
        self.assertEqual(frames[1], "01 06 62 01 00 00 c7 b2")
        self.assertEqual(frames[2], "01 06 62 02 27 10 2d 8e")
        self.assertEqual(frames[3], "01 06 62 03 02 58 66 e8")
        self.assertEqual(frames[-1], "01 06 60 02 00 10 37 c6")

        left = service.move_relative("left", 10000)
        self.assertTrue(left.success)
        self.assertEqual(left.params["signed_pulses"], -10000)

    def test_continuous_right_and_safety_commands(self):
        service, _manager = rail_service()
        continuous = service.run_continuous("right", 600)
        frames = continuous.parsed["requests"]
        self.assertTrue(continuous.success)
        self.assertEqual(frames[0], "01 06 62 00 00 02 17 b3")
        self.assertEqual(frames[1], "01 06 62 03 02 58 66 e8")
        self.assertEqual(frames[-1], "01 06 60 02 00 10 37 c6")

        left = service.run_continuous("left", 600)
        self.assertTrue(left.success)
        self.assertEqual(left.params["signed_speed_rpm"], -600)

        stop = service.stop()
        self.assertEqual(stop.request_bytes.hex(" "), "01 06 60 02 00 40 37 fa")
        emergency_stop = service.emergency_stop()
        self.assertEqual(emergency_stop.request_bytes.hex(" "), "01 06 60 02 00 40 37 fa")
        clear_alarm = service.clear_alarm()
        self.assertEqual(clear_alarm.request_bytes.hex(" "), "01 06 00 33 11 11 b5 99")

    def test_home_sequence_starts_with_protocol_example(self):
        service, _manager = rail_service()
        result = service.home()
        frames = result.parsed["requests"]
        self.assertTrue(result.success)
        self.assertEqual(frames[0], "01 06 60 0a 00 00 b7 c8")
        self.assertEqual(frames[1], "01 06 60 0f 00 64 a6 22")
        self.assertEqual(frames[2], "01 06 60 10 00 1e 16 07")
        self.assertEqual(frames[-1], "01 06 60 02 00 20 37 d2")

    def test_stop_cancels_active_sequence_before_final_start_frame(self):
        client = BlockingEchoClient(block_on_request=4)
        service, _manager = rail_service(client)
        operation_token = service.reserve_operation()
        results = {}

        normal_thread = threading.Thread(
            target=lambda: results.setdefault("normal", service.run_continuous("right", 600, operation_token))
        )
        normal_thread.start()
        self.assertTrue(client.blocked.wait(1.0))

        stop_request = service.request_stop()
        stop_thread = threading.Thread(
            target=lambda: results.setdefault("stop", service.stop(stop_request))
        )
        stop_thread.start()
        client.release.set()
        normal_thread.join(2.0)
        stop_thread.join(2.0)

        start_frame = build_write_single_register(1, 0x6002, 0x0010)
        stop_frame = build_write_single_register(1, 0x6002, 0x0040)
        self.assertFalse(results["normal"].success)
        self.assertIn("停止指令取消", results["normal"].message)
        self.assertNotIn(start_frame, client.requests)
        self.assertEqual(client.requests[-1], stop_frame)
        self.assertTrue(results["stop"].success)

    def test_stop_cancels_operation_waiting_for_sequence_lock(self):
        client = BlockingEchoClient(block_on_request=1)
        service, _manager = rail_service(client)
        first_token = service.reserve_operation()
        second_token = service.reserve_operation()
        results = {}

        first_thread = threading.Thread(
            target=lambda: results.setdefault("first", service.home(first_token))
        )
        second_thread = threading.Thread(
            target=lambda: results.setdefault("second", service.move_relative("right", 100, second_token))
        )
        first_thread.start()
        self.assertTrue(client.blocked.wait(1.0))
        second_thread.start()

        stop_request = service.request_stop()
        stop_thread = threading.Thread(
            target=lambda: results.setdefault("stop", service.emergency_stop(stop_request))
        )
        stop_thread.start()
        client.release.set()
        first_thread.join(2.0)
        second_thread.join(2.0)
        stop_thread.join(2.0)

        self.assertFalse(results["first"].success)
        self.assertFalse(results["second"].success)
        self.assertEqual(results["second"].request_bytes, b"")
        self.assertEqual(client.requests[-1], build_write_single_register(1, 0x6002, 0x0040))


class ConfigServiceRailTests(unittest.TestCase):
    def test_default_config_loads_serial_rail_endpoint(self):
        service = ConfigService(Path("config"))
        service.reload()
        endpoint = service.serial_endpoints()["rail_motor"]
        self.assertEqual(endpoint.transport, "serial")
        self.assertIn(endpoint.port_name, ("COM1", "COM2", "COM3", "COM4"))
        self.assertEqual(endpoint.endpoint_label, "{} @38400 8N2".format(endpoint.port_name))

    def test_legacy_tcp_device_shape_still_validates(self):
        service = ConfigService(Path("config"))
        service._validate_devices({
            "serial_devices": {
                "legacy": {
                    "display_name": "旧 TCP 设备",
                    "host": "127.0.0.1",
                    "port": 4001,
                    "connect_timeout_ms": 1000,
                    "response_timeout_ms": 2000,
                    "idle_timeout_ms": 100,
                }
            }
        })

    def test_serial_device_requires_port_name(self):
        service = ConfigService(Path("config"))
        with self.assertRaises(Exception):
            service._validate_devices({
                "serial_devices": {
                    "rail_motor": {
                        "display_name": "导轨电机",
                        "transport": "serial",
                        "baudrate": 38400,
                        "bytesize": 8,
                        "parity": "N",
                        "stopbits": 2,
                        "slave_id": 1,
                        "connect_timeout_ms": 1000,
                        "response_timeout_ms": 2000,
                        "idle_timeout_ms": 100,
                    }
                }
            })


if __name__ == "__main__":
    unittest.main()
