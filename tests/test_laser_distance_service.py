import unittest
from collections import defaultdict
from types import SimpleNamespace
from unittest.mock import patch

from plat_optics.domain.models import CommandResult
from plat_optics.services.command_service import COMMAND_REGISTRY, CommandService
from plat_optics.services.laser_distance_service import (
    MODULE_STATE_CLOSED,
    MODULE_STATE_OPEN,
    MODULE_STATE_UNKNOWN,
    SPEED_OF_LIGHT,
    SYSTEM_DELAY_COMPENSATION_NS,
    LaserDistanceService,
)
from plat_optics.ui.views.laser_distance_view import LaserDistanceView


class ScriptedCommandService:
    def __init__(self, failures=None):
        self.failures = failures or {}
        self.counts = defaultdict(int)
        self.calls = []

    def execute(self, device, command, params):
        self.counts[command] += 1
        occurrence = self.counts[command]
        self.calls.append((device, command, dict(params)))
        success = occurrence not in self.failures.get(command, set())
        return CommandResult(
            device_key=device,
            device_name=device,
            command_key=command,
            command_label=command,
            params=dict(params),
            request_bytes=command.encode("ascii"),
            response_bytes=b"ok" if success else b"error",
            success=success,
            message="ok" if success else "injected failure",
        )


class MemorySerialLogs:
    def __init__(self):
        self.results = []

    def add(self, result):
        self.results.append(result)


class FakeStyle:
    def unpolish(self, _button):
        pass

    def polish(self, _button):
        pass


class FakeButton:
    def __init__(self):
        self.enabled = True
        self.text = ""
        self.object_name = ""
        self._style = FakeStyle()

    def setEnabled(self, enabled):
        self.enabled = bool(enabled)

    def setText(self, text):
        self.text = text

    def setObjectName(self, name):
        self.object_name = name

    def style(self):
        return self._style


class LaserDistanceCalculationTests(unittest.TestCase):
    def setUp(self):
        self.service = LaserDistanceService(None, None)

    @staticmethod
    def distance_for_delay_us(delay_us):
        return SPEED_OF_LIGHT * delay_us / 2_000_000.0

    def test_calculation_subtracts_44ns_before_building_command_plan(self):
        plan = self.service.calculate(self.distance_for_delay_us(5.0))

        self.assertEqual(SYSTEM_DELAY_COMPENSATION_NS, 44)
        self.assertAlmostEqual(plan.equivalent_time_us, 5.0)
        self.assertAlmostEqual(plan.rounded_total_us, 4.956)
        self.assertAlmostEqual(plan.base_delay_us, 4.94)
        self.assertEqual(plan.count_4ns_adds, 4)
        self.assertAlmostEqual(plan.applied_total_us, 4.956)

    def test_300m_plan_is_compensated_and_uses_protocol_steps(self):
        plan = self.service.calculate(300.0)

        self.assertAlmostEqual(plan.rounded_total_us, 1.956)
        self.assertAlmostEqual(plan.base_delay_us, 1.94)
        self.assertEqual(plan.count_4ns_adds, 4)


class DelayCommandEncodingTests(unittest.TestCase):
    def setUp(self):
        self.service = CommandService(None, {})
        self.spec = COMMAND_REGISTRY["delay_module"]["set_delay_time"]

    def test_fixed_delay_accepts_protocol_20ns_steps(self):
        request = self.service.build_request(self.spec, {"delay_time_us": 1.94})

        self.assertEqual(request.hex(" "), "5a ab 00 61 0c")

    def test_existing_integer_microsecond_command_is_unchanged(self):
        request = self.service.build_request(self.spec, {"delay_time_us": 10})

        self.assertEqual(request.hex(" "), "5a ab 01 f4 a0")


class StartSimulationRecalculationTests(unittest.TestCase):
    def test_start_recalculates_and_captures_plan_from_current_input(self):
        started_plans = []
        queued = []

        class FakeService:
            def start_simulation(self, plan, _progress):
                started_plans.append(plan)

        view = SimpleNamespace(
            is_simulating=False,
            plan=object(),
            distance=SimpleNamespace(value=lambda: 1000.0),
            container=SimpleNamespace(laser_distance_service=FakeService()),
            bridge=SimpleNamespace(message=SimpleNamespace(emit=lambda _message: None)),
            _started=lambda _result: None,
        )

        def calculate_delay():
            view.plan = ("distance_m", view.distance.value())

        view.calculate_delay = calculate_delay
        view._run_busy = lambda fn, _callback: queued.append(fn)

        LaserDistanceView.handle_simulation_toggle(view)
        view.plan = object()
        queued[0]()

        self.assertEqual(started_plans, [("distance_m", 1000.0)])


class DelayModuleCleanupTests(unittest.TestCase):
    def service(self, failures=None):
        commands = ScriptedCommandService(failures)
        logs = MemorySerialLogs()
        return LaserDistanceService(commands, logs), commands, logs

    def test_start_setting_failure_automatically_closes_module(self):
        service, commands, logs = self.service({"set_delay_time": {1}})
        plan = service.calculate(300.0)

        with patch("plat_optics.services.laser_distance_service.time.sleep", return_value=None):
            with self.assertRaisesRegex(RuntimeError, "设定基础延时时长失败"):
                service.start_simulation(plan, lambda _message: None)

        self.assertEqual(commands.calls[-1][1], "close")
        self.assertEqual(service.module_state, MODULE_STATE_CLOSED)
        self.assertEqual(len(logs.results), len(commands.calls))

    def test_successful_start_keeps_module_open(self):
        service, commands, _logs = self.service()
        plan = service.calculate(300.0)

        with patch("plat_optics.services.laser_distance_service.time.sleep", return_value=None):
            service.start_simulation(plan, lambda _message: None)

        self.assertNotIn("close", [command for _device, command, _params in commands.calls])
        self.assertEqual(service.module_state, MODULE_STATE_OPEN)

    def test_open_failure_still_attempts_safety_close(self):
        service, commands, _logs = self.service({"open": {1}})
        plan = service.calculate(300.0)

        with patch("plat_optics.services.laser_distance_service.time.sleep", return_value=None):
            with self.assertRaisesRegex(RuntimeError, "延时模块打开失败"):
                service.start_simulation(plan, lambda _message: None)

        self.assertEqual(commands.calls[-1][1], "close")
        self.assertEqual(service.module_state, MODULE_STATE_CLOSED)

    def test_start_micro_adjustment_failure_automatically_closes_module(self):
        service, commands, _logs = self.service({"delay_time_add_4ns": {2}})
        plan = service.calculate(300.0)

        with patch("plat_optics.services.laser_distance_service.time.sleep", return_value=None):
            with self.assertRaisesRegex(RuntimeError, "第2次增加4ns"):
                service.start_simulation(plan, lambda _message: None)

        self.assertEqual(commands.calls[-1][1], "close")
        self.assertEqual(service.module_state, MODULE_STATE_CLOSED)

    def test_cleanup_failure_marks_module_state_unknown(self):
        service, commands, _logs = self.service({"set_delay_time": {1}, "close": {1}})
        plan = service.calculate(300.0)

        with patch("plat_optics.services.laser_distance_service.time.sleep", return_value=None):
            with self.assertRaisesRegex(RuntimeError, "自动关闭延时模块失败"):
                service.start_simulation(plan, lambda _message: None)

        self.assertEqual(commands.calls[-1][1], "close")
        self.assertEqual(service.module_state, MODULE_STATE_UNKNOWN)
        self.assertTrue(service.module_may_be_open)

    def test_temporary_test_always_closes_after_success(self):
        service, commands, _logs = self.service()

        with patch("plat_optics.services.laser_distance_service.time.sleep", return_value=None):
            results = service.temporary_test(lambda _message: None)

        self.assertEqual(commands.calls[-1][1], "close")
        self.assertEqual(results[-1].command_key, "close")
        self.assertEqual(service.module_state, MODULE_STATE_CLOSED)

    def test_temporary_test_closes_after_command_failure(self):
        service, commands, _logs = self.service({"set_delay_time": {1}})

        with patch("plat_optics.services.laser_distance_service.time.sleep", return_value=None):
            with self.assertRaisesRegex(RuntimeError, "set_delay_time"):
                service.temporary_test(lambda _message: None)

        self.assertEqual(commands.calls[-1][1], "close")
        self.assertEqual(service.module_state, MODULE_STATE_CLOSED)

    def test_ui_keeps_stop_action_when_module_state_is_unknown(self):
        messages = []
        view = SimpleNamespace(
            is_simulating=False,
            toggle_button=FakeButton(),
            temp_button=FakeButton(),
            container=SimpleNamespace(laser_distance_service=SimpleNamespace(module_may_be_open=True)),
            add_log=lambda message, **_kwargs: messages.append(message),
            log=lambda _message: None,
        )
        view._set_simulation_state = lambda active, unknown=False: LaserDistanceView._set_simulation_state(
            view, active, unknown
        )

        LaserDistanceView._failed(view, "close failed")

        self.assertTrue(view.is_simulating)
        self.assertEqual(view.toggle_button.text, "停止模拟 (状态未知)")
        self.assertTrue(any("状态未知" in message for message in messages))


if __name__ == "__main__":
    unittest.main()
