import unittest

from plat_optics.domain.models import SerialEndpoint
from plat_optics.hardware.serial_server import SerialServerClient, SerialServerManager
from plat_optics.hardware.virtual_serial_server import TcpSerialEndpointServer, VirtualSerialProfile
from plat_optics.services.command_service import COMMAND_REGISTRY, CommandService


def tcp_endpoint(device_key, display_name, port):
    return SerialEndpoint(
        device_key=device_key,
        display_name=display_name,
        transport="tcp",
        host="127.0.0.1",
        port=port,
        connect_timeout_ms=1000,
        response_timeout_ms=2000,
        idle_timeout_ms=20,
    )


class SingleReplySocket:
    def __init__(self, response):
        self.response = response

    def recv(self, _size):
        return self.response


class TcpResponseRegressionTests(unittest.TestCase):
    def test_wait_response_returns_received_bytes(self):
        endpoint = SerialEndpoint(
            device_key="test",
            display_name="测试设备",
            transport="tcp",
            host="127.0.0.1",
            port=1,
            connect_timeout_ms=1000,
            response_timeout_ms=2000,
            idle_timeout_ms=0,
        )
        client = SerialServerClient(endpoint)
        client._socket = SingleReplySocket(b"device reply")

        self.assertEqual(client.wait_response(), b"device reply")


class TcpDeviceWorkflowTests(unittest.TestCase):
    DEVICE_NAMES = {
        "light_source": "光源",
        "three_axis_motor": "三轴电机",
        "delay_module": "延时模块",
    }

    def setUp(self):
        self.servers = []
        self.endpoints = {}
        for device_key, display_name in self.DEVICE_NAMES.items():
            profile = VirtualSerialProfile(
                device_key=device_key,
                display_name=display_name,
                unknown_mode="echo",
                fixed_response=b"",
            )
            server = TcpSerialEndpointServer("127.0.0.1", 0, profile, verbose=False)
            server.start()
            self.servers.append(server)
            self.endpoints[device_key] = tcp_endpoint(device_key, display_name, server.port)
        self.manager = SerialServerManager(self.endpoints)
        self.service = CommandService(self.manager, self.endpoints)

    def tearDown(self):
        self.manager.disconnect_all()
        for server in self.servers:
            server.stop()

    def assert_command_success(self, device_key, command_key, params=None):
        result = self.service.execute(device_key, command_key, params or {})
        self.assertTrue(result.success, "{}.{}: {}".format(device_key, command_key, result.message))
        self.assertIsInstance(result.response_bytes, bytes)
        self.assertTrue(result.response_bytes)
        return result

    def test_all_light_source_commands(self):
        commands = [
            ("set_indicator_laser_power", {"power": 15}),
            ("set_indicator_laser_power", {"power": 0}),
            ("set_visible_light_power", {"light": 25}),
            ("set_visible_light_power", {"light": 0}),
            ("set_blackbody_temperature", {"temperature": 30}),
            ("set_blackbody_temperature", {"temperature": 0}),
        ]
        self.assertEqual({key for key, _params in commands}, set(COMMAND_REGISTRY["light_source"]))
        for command_key, params in commands:
            with self.subTest(command=command_key):
                self.assert_command_success("light_source", command_key, params)

    def test_all_delay_module_commands(self):
        commands = [
            ("open", {}),
            ("close", {}),
            ("delay_time_add_4ns", {}),
            ("set_delay_time", {"delay_time_us": 10}),
        ]
        self.assertEqual({key for key, _params in commands}, set(COMMAND_REGISTRY["delay_module"]))
        for command_key, params in commands:
            with self.subTest(command=command_key):
                self.assert_command_success("delay_module", command_key, params)

    def test_all_three_axis_motor_commands(self):
        commands = [
            ("set_horizontal_axis_pos_zero", {}),
            ("set_vertical_axis_pos_zero", {}),
            ("set_rotation_axis_pos_zero", {}),
            ("set_horizontal_axis_pos", {"pos": 100}),
            ("set_vertical_axis_pos", {"pos": 200}),
            ("set_rotation_axis_pos", {"pos": 300}),
            ("set_horizontal_axis_forword_move", {"distance": 10}),
            ("set_horizontal_axis_backword_move", {"distance": 5}),
            ("set_vertical_axis_forword_move", {"distance": 10}),
            ("set_vertical_axis_backword_move", {"distance": 5}),
            ("set_rotation_axis_forword_rotate", {"angle": 10}),
            ("set_rotation_axis_backword_rotate", {"angle": 5}),
            ("read_absolute_positions", {}),
            (
                "centering_1064nm_laser",
                {
                    "horizontal_home_distance": 1000,
                    "vertical_home_distance": 1000,
                    "horizontal_axis_pos": 120,
                    "vertical_axis_pos": 220,
                },
            ),
        ]
        self.assertEqual({key for key, _params in commands}, set(COMMAND_REGISTRY["three_axis_motor"]))
        for command_key, params in commands:
            with self.subTest(command=command_key):
                self.assert_command_success("three_axis_motor", command_key, params)


if __name__ == "__main__":
    unittest.main()
