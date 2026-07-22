from PySide2.QtWidgets import (
    QButtonGroup,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from plat_optics.services.rail_motor_service import RAIL_DEVICE_KEY
from plat_optics.ui.widgets.common import ButtonBusyIndicator, Panel, ThreadRunner


CUSTOM_STEP_ID = 0


class RailMotorView(QWidget):
    def __init__(self, container, log_callback, parent=None) -> None:
        super().__init__(parent)
        self.container = container
        self.log = log_callback
        self.runner = ThreadRunner()
        self.busy_indicators = {}
        self.normal_operation_active = False
        self.interrupt_operations = 0
        self.step_buttons = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)
        hint = QLabel("提示：在导轨电机停止后再点击按钮")
        hint.setObjectName("railNotice")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(self._continuous_panel(), 1)
        row.addWidget(self._jog_panel(), 1)
        layout.addLayout(row)
        layout.addWidget(self._safety_panel())
        layout.addWidget(self._result_panel(), 1)
        self.reload_rail_motor_config()

    def _continuous_panel(self):
        panel = Panel("连续运动", title_style="accent")
        grid = QGridLayout()
        grid.setContentsMargins(12, 10, 12, 10)
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(8)
        label = QLabel("速度")
        label.setObjectName("railFieldLabel")
        unit = QLabel("rpm")
        unit.setObjectName("secondary")
        self.speed_box = QSpinBox()
        self.speed_box.setRange(1, 10000)
        self.speed_box.setSingleStep(10)
        self._style_spinbox(self.speed_box)
        self.left_run_button = self._command_button("左移")
        self.stop_button = self._command_button("停止", "warning")
        self.right_run_button = self._command_button("右移")
        self.left_run_button.clicked.connect(lambda _=False: self.run_continuous("left", self.left_run_button))
        self.stop_button.clicked.connect(lambda _=False: self.stop(self.stop_button))
        self.right_run_button.clicked.connect(lambda _=False: self.run_continuous("right", self.right_run_button))
        grid.addWidget(label, 0, 0)
        grid.addWidget(self.speed_box, 0, 1)
        grid.addWidget(unit, 0, 2)
        grid.addWidget(self.left_run_button, 0, 3)
        grid.addWidget(self.stop_button, 0, 4)
        grid.addWidget(self.right_run_button, 0, 5)
        grid.setColumnStretch(6, 1)
        panel.body_layout.addLayout(grid)
        return panel

    def _jog_panel(self):
        panel = Panel("微调", title_style="accent")
        row = QHBoxLayout()
        row.setContentsMargins(12, 10, 12, 10)
        row.setSpacing(8)
        self.step_row = row
        label = QLabel("步距")
        label.setObjectName("railFieldLabel")
        row.addWidget(label)
        self.step_group = QButtonGroup(self)
        self.step_group.setExclusive(True)
        self.custom_step_button = self._segment_button("自定义", min_width=68)
        self.custom_step_button.setCheckable(True)
        self.step_group.addButton(self.custom_step_button, CUSTOM_STEP_ID)
        self.custom_step = QSpinBox()
        self.custom_step.setRange(1, 100000000)
        self.custom_step.setSingleStep(100)
        self._style_spinbox(self.custom_step, width=120)
        self.custom_step.valueChanged.connect(lambda _value: self.custom_step_button.setChecked(True))
        self.step_group.buttonClicked[int].connect(self._step_mode_changed)
        self.left_step_button = self._command_button("左移一步", min_width=76)
        self.right_step_button = self._command_button("右移一步", min_width=76)
        self.left_step_button.clicked.connect(lambda _=False: self.move_step("left", self.left_step_button))
        self.right_step_button.clicked.connect(lambda _=False: self.move_step("right", self.right_step_button))
        row.addWidget(self.custom_step_button)
        row.addWidget(self.custom_step)
        row.addWidget(self.left_step_button)
        row.addWidget(self.right_step_button)
        row.addStretch()
        panel.body_layout.addLayout(row)
        return panel

    def _safety_panel(self):
        panel = Panel("")
        row = QHBoxLayout()
        row.setContentsMargins(12, 8, 12, 8)
        row.setSpacing(8)
        label = QLabel("回零与安全")
        label.setObjectName("railStripTitle")
        self.home_button = self._command_button("回零")
        self.emergency_button = self._command_button("急停", "danger")
        self.clear_alarm_button = self._command_button("清报警")
        self.home_button.clicked.connect(lambda _=False: self.home(self.home_button))
        self.emergency_button.clicked.connect(lambda _=False: self.emergency_stop(self.emergency_button))
        self.clear_alarm_button.clicked.connect(lambda _=False: self.clear_alarm(self.clear_alarm_button))
        row.addWidget(label)
        row.addWidget(self._divider())
        row.addWidget(self.home_button)
        row.addWidget(self.emergency_button)
        row.addWidget(self.clear_alarm_button)
        row.addStretch()
        panel.body_layout.addLayout(row)
        return panel

    def _result_panel(self):
        panel = Panel("执行结果", title_style="accent")
        self.result_text = QTextEdit()
        self.result_text.setObjectName("railResultText")
        self.result_text.setReadOnly(True)
        self.result_text.setMinimumHeight(260)
        panel.body_layout.addWidget(self.result_text)
        return panel

    def reload_serial_config(self) -> None:
        pass

    def reload_rail_motor_config(self) -> None:
        cfg = self.container.config_service.rail_motor_config()
        self.speed_box.setValue(int(cfg["continuous"]["default_speed_rpm"]))
        self.custom_step.setValue(int(cfg["jog"]["default_step_pulses"]))
        self._rebuild_step_buttons(cfg["jog"]["preset_steps_pulses"], cfg["jog"]["default_step_pulses"])

    def _rebuild_step_buttons(self, presets, default_step) -> None:
        for button in self.step_buttons:
            self.step_group.removeButton(button)
            self.step_row.removeWidget(button)
            button.setParent(None)
            button.deleteLater()
        self.step_buttons = []
        parent_layout = self.step_row
        insert_index = parent_layout.indexOf(self.custom_step_button)
        for value in reversed(list(presets)):
            button = QPushButton("{} pulse".format(value))
            button.setCheckable(True)
            button.setObjectName("segmentButton")
            button.setMinimumWidth(86)
            button.setProperty("large", True)
            self.step_group.addButton(button, int(value))
            parent_layout.insertWidget(insert_index, button)
            self.step_buttons.insert(0, button)
            if int(value) == int(default_step):
                button.setChecked(True)
        if not any(int(value) == int(default_step) for value in presets):
            self.custom_step_button.setChecked(True)
        self._step_mode_changed(self.step_group.checkedId())

    def _step_mode_changed(self, _button_id: int) -> None:
        self._update_normal_controls()

    def run_continuous(self, direction: str, button) -> None:
        if not self._ensure_connected():
            return
        speed = self.speed_box.value()
        self._run_normal_command(
            button,
            lambda token: self.container.rail_motor_service.run_continuous(direction, speed, token),
        )

    def stop(self, button) -> None:
        if not self._ensure_connected():
            return
        stop_request = self.container.rail_motor_service.request_stop()
        self._run_interrupt_command(button, lambda: self.container.rail_motor_service.stop(stop_request))

    def move_step(self, direction: str, button) -> None:
        if not self._ensure_connected():
            return
        step = self._selected_step()
        self._run_normal_command(
            button,
            lambda token: self.container.rail_motor_service.move_relative(direction, step, token),
        )

    def home(self, button) -> None:
        if not self._ensure_connected():
            return
        self._run_normal_command(button, lambda token: self.container.rail_motor_service.home(token))

    def emergency_stop(self, button) -> None:
        if not self._ensure_connected():
            return
        stop_request = self.container.rail_motor_service.request_stop()
        self._run_interrupt_command(button, lambda: self.container.rail_motor_service.emergency_stop(stop_request))

    def clear_alarm(self, button) -> None:
        if not self._ensure_connected():
            return
        self._run_normal_command(button, lambda token: self.container.rail_motor_service.clear_alarm(token))

    def _run_normal_command(self, button, fn) -> None:
        if self.normal_operation_active:
            return
        operation_token = self.container.rail_motor_service.reserve_operation()
        self.normal_operation_active = True
        self._update_normal_controls()
        self._start_busy(button)
        self.runner.run(
            lambda: fn(operation_token),
            lambda result: self._command_done(button, "normal", result),
            lambda message: self._command_failed(button, "normal", message),
        )

    def _run_interrupt_command(self, button, fn) -> None:
        self.interrupt_operations += 1
        self._update_normal_controls()
        self._start_busy(button)
        self.runner.run(
            fn,
            lambda result: self._command_done(button, "interrupt", result),
            lambda message: self._command_failed(button, "interrupt", message),
        )

    def _command_done(self, button, operation_type: str, result) -> None:
        self._finish_operation(button, operation_type)
        self.container.serial_logs.add(result)
        self._append_result(result)
        self.log("{} / {}：{}".format(result.device_name, result.command_label, result.message))
        if not result.success:
            QMessageBox.warning(self, "导轨电机", result.message)

    def _command_failed(self, button, operation_type: str, message: str) -> None:
        self._finish_operation(button, operation_type)
        self.result_text.append("执行失败: {}".format(message))
        self.log("导轨电机操作失败：{}".format(message))
        QMessageBox.warning(self, "导轨电机", message)

    def _append_result(self, result) -> None:
        text = "\n".join([
            "{} / {}".format(result.device_name, result.command_label),
            "成功: {}".format("是" if result.success else "否"),
            "消息: {}".format(result.message),
            "发送HEX:\n{}".format(self._result_frames(result, "requests", result.request_bytes)),
            "返回HEX:\n{}".format(self._result_frames(result, "responses", result.response_bytes) or "<无返回>"),
            "",
        ])
        self.result_text.append(text)

    def _selected_step(self) -> int:
        checked = self.step_group.checkedId()
        if checked > 0:
            return checked
        return self.custom_step.value()

    def _ensure_connected(self) -> bool:
        if self._client_connected():
            return True
        QMessageBox.warning(self, "提示", "请先在串口设置中连接导轨电机")
        return False

    def _client_connected(self) -> bool:
        try:
            return self.container.serial_manager.client(RAIL_DEVICE_KEY).is_connected()
        except Exception:
            return False

    def _start_busy(self, button) -> None:
        key = id(button)
        if key not in self.busy_indicators:
            self.busy_indicators[key] = ButtonBusyIndicator(button)

    def _stop_busy(self, button) -> None:
        indicator = self.busy_indicators.pop(id(button), None)
        if indicator is not None:
            indicator.stop()

    def _finish_operation(self, button, operation_type: str) -> None:
        self._stop_busy(button)
        if operation_type == "normal":
            self.normal_operation_active = False
        else:
            self.interrupt_operations = max(0, self.interrupt_operations - 1)
        self._update_normal_controls()

    def _update_normal_controls(self) -> None:
        enabled = not self.normal_operation_active and self.interrupt_operations == 0
        controls = [
            self.speed_box,
            self.left_run_button,
            self.right_run_button,
            self.custom_step_button,
            self.custom_step,
            self.left_step_button,
            self.right_step_button,
            self.home_button,
            self.clear_alarm_button,
        ] + list(self.step_buttons)
        for control in controls:
            control.setEnabled(enabled)

    @staticmethod
    def _result_frames(result, key: str, data: bytes) -> str:
        parsed = result.parsed or {}
        frames = parsed.get(key)
        if frames:
            return "\n".join(frames)
        return data.hex(" ")

    @staticmethod
    def _style_spinbox(box: QSpinBox, width: int = 92) -> None:
        box.setProperty("large", True)
        box.setMinimumWidth(width)
        box.setMaximumWidth(width)

    @staticmethod
    def _command_button(text: str, object_name: str = None, min_width: int = 64) -> QPushButton:
        button = QPushButton(text)
        if object_name:
            button.setObjectName(object_name)
        button.setProperty("large", True)
        button.setMinimumWidth(min_width)
        return button

    @staticmethod
    def _segment_button(text: str, min_width: int = 70) -> QPushButton:
        button = QPushButton(text)
        button.setObjectName("segmentButton")
        button.setProperty("large", True)
        button.setMinimumWidth(min_width)
        return button

    @staticmethod
    def _divider() -> QFrame:
        frame = QFrame()
        frame.setFrameShape(QFrame.VLine)
        frame.setObjectName("railDivider")
        return frame
