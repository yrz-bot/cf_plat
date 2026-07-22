from datetime import datetime

from PySide2.QtCore import Qt, Signal
from PySide2.QtWidgets import (
    QDoubleSpinBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from plat_optics.ui.widgets.common import Panel, ThreadRunner


class ProgressBridge(QWidget):
    message = Signal(str)


class LaserDistanceView(QWidget):
    def __init__(self, container, log_callback, parent=None) -> None:
        super().__init__(parent)
        self.container = container
        self.log = log_callback
        self.runner = ThreadRunner()
        self.plan = None
        self.is_simulating = False
        self.bridge = ProgressBridge()
        self.bridge.message.connect(self.add_log)
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)

        input_panel = Panel("距离输入 (300m - 30km)")
        input_row = QHBoxLayout()
        input_row.setSpacing(12)
        input_row.addWidget(QLabel("模拟距离 (米):"))
        self.distance = QDoubleSpinBox()
        self.distance.setRange(0, 30000)
        self.distance.setDecimals(3)
        self.distance.setSingleStep(100)
        self.distance.setValue(300)
        self.distance.setSuffix(" m")
        self.distance.setProperty("large", True)
        self.distance.setMinimumWidth(240)
        input_row.addWidget(self.distance)
        calc = QPushButton("计算延时指令")
        calc.setObjectName("primary")
        calc.setProperty("large", True)
        calc.setMinimumSize(110, 24)
        calc.clicked.connect(self.calculate_delay)
        input_row.addWidget(calc)
        input_row.addStretch()
        input_panel.body_layout.addLayout(input_row)
        layout.addWidget(input_panel)

        self.result_panel = Panel("延时计算与指令分解")
        self.result_grid = QGridLayout()
        self.result_grid.setHorizontalSpacing(20)
        self.result_grid.setVerticalSpacing(12)
        self.result_labels = {}
        labels = [
            ("speed", "光速 (c):"),
            ("equivalent", "等效往返时间 (理论):"),
            ("rounded", "指令总延时 (已补偿44ns):"),
            ("base", "指令: set_delay_time:"),
            ("add4ns", "指令: delay_time_add_4ns:"),
            ("applied", "预计应用的总延时:"),
        ]
        for index, (key, title) in enumerate(labels):
            row = index // 2
            column = (index % 2) * 2
            title_label = QLabel(title)
            title_label.setObjectName("metricTitle")
            title_label.setMinimumHeight(34)
            self.result_grid.addWidget(title_label, row, column, Qt.AlignRight | Qt.AlignVCenter)
            value = QLabel("-")
            value.setObjectName("resultValue")
            value.setMinimumHeight(42)
            value.setWordWrap(True)
            self.result_labels[key] = value
            self.result_grid.addWidget(value, row, column + 1)
            self.result_grid.setRowMinimumHeight(row, 58)
        self.result_grid.setColumnStretch(1, 1)
        self.result_grid.setColumnStretch(3, 1)
        self.result_panel.body_layout.addLayout(self.result_grid)
        button_row = QHBoxLayout()
        button_row.setSpacing(16)
        self.toggle_button = QPushButton("开始模拟")
        self.toggle_button.setObjectName("success")
        self.toggle_button.setProperty("large", True)
        self.toggle_button.setMinimumSize(120, 24)
        self.toggle_button.clicked.connect(self.handle_simulation_toggle)
        self.temp_button = QPushButton("临时测试")
        self.temp_button.setProperty("large", True)
        self.temp_button.setMinimumSize(95, 24)
        self.temp_button.clicked.connect(self.execute_temp_test)
        button_row.addStretch()
        button_row.addWidget(self.toggle_button)
        button_row.addWidget(self.temp_button)
        button_row.addStretch()
        self.result_panel.body_layout.addLayout(button_row)
        layout.addWidget(self.result_panel, 2)

        log_panel = Panel("操作日志")
        self.log_text = QTextEdit()
        self.log_text.setReadOnly(True)
        self.log_text.setMinimumHeight(260)
        self.log_text.setPlaceholderText("暂无日志")
        log_panel.body_layout.addWidget(self.log_text)
        layout.addWidget(log_panel, 2)
        self.calculate_delay()

    def calculate_delay(self) -> None:
        try:
            self.plan = self.container.laser_distance_service.calculate(self.distance.value())
        except Exception as exc:
            self.plan = None
            self.add_log(str(exc), error=True)
            return
        self.result_labels["speed"].setText("299,792,458 m/s")
        self.result_labels["equivalent"].setText("{:.3f} us".format(self.plan.equivalent_time_us))
        self.result_labels["rounded"].setText("{:.3f} us".format(self.plan.rounded_total_us))
        self.result_labels["base"].setText(
            "发送参数: {} us".format(self.plan.base_delay_us)
            if self.plan.base_delay_us > 0
            else "不发送 (总延时过短或由4ns指令处理)"
        )
        self.result_labels["add4ns"].setText("发送次数: {} 次 (补偿 {} ns)".format(self.plan.count_4ns_adds, self.plan.count_4ns_adds * 4))
        self.result_labels["applied"].setText("{:.3f} us".format(self.plan.applied_total_us))
        self.add_log("计算完成: 距离={}m, 延时={:.3f}us".format(self.plan.distance_m, self.plan.rounded_total_us))

    def handle_simulation_toggle(self) -> None:
        if self.is_simulating:
            self._run_busy(lambda: self.container.laser_distance_service.close_module(self.bridge.message.emit), self._stopped)
        else:
            self.calculate_delay()
            if self.plan is None:
                return
            plan = self.plan
            self._run_busy(lambda: self.container.laser_distance_service.start_simulation(plan, self.bridge.message.emit), self._started)

    def execute_temp_test(self) -> None:
        self._run_busy(lambda: self.container.laser_distance_service.temporary_test(self.bridge.message.emit), lambda _result: self.add_log("临时测试序列执行完毕！", success=True))

    def _run_busy(self, fn, success_callback) -> None:
        self.toggle_button.setEnabled(False)
        self.temp_button.setEnabled(False)
        self.runner.run(fn, lambda result: self._done(result, success_callback), self._failed)

    def _done(self, result, callback) -> None:
        self.toggle_button.setEnabled(True)
        self.temp_button.setEnabled(True)
        callback(result)

    def _started(self, _result) -> None:
        self._set_simulation_state(True)
        self.add_log("回波模拟已启动", success=True)

    def _stopped(self, _result) -> None:
        self._set_simulation_state(False)
        self.add_log("延时模块已关闭", success=True)

    def _failed(self, message: str) -> None:
        self.toggle_button.setEnabled(True)
        self.temp_button.setEnabled(True)
        module_may_be_open = bool(getattr(self.container.laser_distance_service, "module_may_be_open", False))
        self._set_simulation_state(module_may_be_open, unknown=module_may_be_open)
        self.add_log(message, error=True)
        if module_may_be_open:
            self.add_log("延时模块状态未知，请点击停止模拟重试关闭。", error=True)
        self.log("激光模拟测距失败：{}".format(message))

    def _set_simulation_state(self, is_simulating: bool, unknown: bool = False) -> None:
        self.is_simulating = bool(is_simulating)
        if self.is_simulating:
            self.toggle_button.setText("停止模拟 (状态未知)" if unknown else "停止模拟 (关闭模块)")
            self.toggle_button.setObjectName("danger")
        else:
            self.toggle_button.setText("开始模拟")
            self.toggle_button.setObjectName("success")
        self.toggle_button.style().unpolish(self.toggle_button)
        self.toggle_button.style().polish(self.toggle_button)

    def add_log(self, message: str, success: bool = False, error: bool = False) -> None:
        color = "#f5222d" if error else "#52c41a" if success else "#1f1f1f"
        line = '<span style="color:#999">[{}]</span> <span style="color:{}">{}</span>'.format(
            datetime.now().strftime("%H:%M:%S"),
            color,
            message,
        )
        self.log_text.insertHtml(line + "<br>")
        self.log_text.moveCursor(self.log_text.textCursor().End)
