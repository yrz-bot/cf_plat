import time
from dataclasses import dataclass
from typing import Callable, List

from plat_optics.domain.models import CommandResult


MIN_SET_DELAY_US = 1
MAX_SET_DELAY_US = 200
SPEED_OF_LIGHT = 299792458


@dataclass
class LaserDistancePlan:
    distance_m: float
    equivalent_time_us: float
    rounded_total_us: float
    base_delay_us: int
    count_4ns_adds: int

    @property
    def applied_total_us(self) -> float:
        return float(self.base_delay_us) + (self.count_4ns_adds * 4.0) / 1000.0


class LaserDistanceService:
    def __init__(self, command_service, serial_logs, motion_positions_provider=None) -> None:
        self.command_service = command_service
        self.serial_logs = serial_logs
        self.motion_positions_provider = motion_positions_provider

    def calculate(self, distance_m: float) -> LaserDistancePlan:
        if distance_m is None or float(distance_m) < 0:
            raise ValueError("请输入一个有效的非负距离值。")
        distance_m = float(distance_m)
        equivalent_time_us = (2.0 * distance_m / SPEED_OF_LIGHT) * 1000000.0
        rounded_total_ns = round(equivalent_time_us * 1000.0 / 4.0) * 4
        rounded_total_us = rounded_total_ns / 1000.0
        if rounded_total_ns <= 0:
            return LaserDistancePlan(distance_m, equivalent_time_us, rounded_total_us, 0, 0)
        remaining_ns = rounded_total_ns
        if remaining_ns < MIN_SET_DELAY_US * 1000:
            raise ValueError("延时模块：依据所输入距离，计算的延时时长结果小于1us，无法执行。")
        base_us = int(remaining_ns // 1000)
        base_us = max(MIN_SET_DELAY_US, min(MAX_SET_DELAY_US, base_us))
        remaining_ns -= base_us * 1000
        count_4ns_adds = int(round(remaining_ns / 4.0)) if remaining_ns > 0 else 0
        return LaserDistancePlan(distance_m, equivalent_time_us, rounded_total_us, base_us, count_4ns_adds)

    def start_simulation(self, plan: LaserDistancePlan, progress: Callable[[str], None]) -> List[CommandResult]:
        results = []
        progress("步骤1/3: 正在将 1064nm 激光器移动到中心...")
        results.append(self._execute("three_axis_motor", "centering_1064nm_laser", self._laser_1064_params()))
        self._ensure_success(results[-1], "1064nm激光器到位失败")
        time.sleep(0.1)

        progress("步骤2/3: 正在打开延时模块...")
        results.append(self._execute("delay_module", "open", {}))
        self._ensure_success(results[-1], "延时模块打开失败")

        progress("步骤3/3: 正在发送延时设置指令...")
        if plan.base_delay_us > 0:
            results.append(self._execute("delay_module", "set_delay_time", {"delay_time_us": plan.base_delay_us}))
            self._ensure_success(results[-1], "设定基础延时时长失败")
        for index in range(plan.count_4ns_adds):
            results.append(self._execute("delay_module", "delay_time_add_4ns", {}))
            self._ensure_success(results[-1], "第{}次增加4ns微调延时时长失败".format(index + 1))
        progress("回波模拟已启动")
        return results

    def close_module(self, progress: Callable[[str], None]) -> CommandResult:
        progress("正在关闭延时模块...")
        result = self._execute("delay_module", "close", {})
        self._ensure_success(result, "关闭延时模块失败")
        progress("延时模块已关闭")
        return result

    def temporary_test(self, progress: Callable[[str], None]) -> List[CommandResult]:
        results = []
        progress("测试步骤1/3: 正在打开延时模块...")
        results.append(self._execute("delay_module", "open", {}))
        self._ensure_success(results[-1], "打开延时模块指令失败 (测试)")
        progress("测试步骤2/3: 正在设置延时为 1us...")
        results.append(self._execute("delay_module", "set_delay_time", {"delay_time_us": 1}))
        self._ensure_success(results[-1], "set_delay_time (1 us) 指令失败 (测试)")
        total_adds = 200
        progress("测试步骤3/3: 将循环发送{}次 delay_time_add_4ns...".format(total_adds))
        for index in range(total_adds):
            results.append(self._execute("delay_module", "delay_time_add_4ns", {}))
            self._ensure_success(results[-1], "第 {} 次 delay_time_add_4ns 指令失败 (测试)".format(index + 1))
            if (index + 1) % 20 == 0 or index == total_adds - 1:
                progress("测试步骤3/3: 已发送 {}/{} 次 delay_time_add_4ns...".format(index + 1, total_adds))
            time.sleep(0.01)
        progress("临时测试序列执行完毕！")
        return results

    def _execute(self, device: str, command: str, params) -> CommandResult:
        result = self.command_service.execute(device, command, params)
        self.serial_logs.add(result)
        return result

    def _laser_1064_params(self) -> dict:
        if self.motion_positions_provider is None:
            return {}
        data = self.motion_positions_provider()
        cfg = data.get("laser_1064nm", {})
        fields = (
            "horizontal_home_distance",
            "vertical_home_distance",
            "horizontal_axis_pos",
            "vertical_axis_pos",
        )
        return {field: int(cfg[field]) for field in fields}

    @staticmethod
    def _ensure_success(result: CommandResult, prefix: str) -> None:
        if not result.success:
            raise RuntimeError("{}: {}".format(prefix, result.message))
