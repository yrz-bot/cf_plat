import json

from PySide2.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from plat_optics.ui.widgets.common import ButtonBusyIndicator, Panel, ThreadRunner


class DeviceControlView(QWidget):
    def __init__(self, container, log_callback, parent=None) -> None:
        super().__init__(parent)
        self.container = container
        self.log = log_callback
        self.runner = ThreadRunner()
        self.param_inputs = {}
        self.busy_indicator = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(4)
        layout.addWidget(self._command_panel())
        layout.addWidget(self._raw_panel())
        layout.addWidget(self._result_panel(), 1)
        self._load_devices()

    def _command_panel(self):
        panel = Panel("设备指令控制")
        top = QHBoxLayout()
        self.device_combo = QComboBox()
        self.command_combo = QComboBox()
        self.device_combo.currentTextChanged.connect(self._load_commands)
        self.command_combo.currentTextChanged.connect(self._build_params)
        self.send_button = QPushButton("发送")
        self.send_button.setObjectName("primary")
        self.send_button.clicked.connect(self.send_command)
        top.addWidget(QLabel("设备"))
        top.addWidget(self.device_combo)
        top.addWidget(QLabel("指令"))
        top.addWidget(self.command_combo)
        top.addWidget(self.send_button)
        top.addStretch()
        panel.body_layout.addLayout(top)
        self.form_widget = QWidget()
        self.form = QFormLayout(self.form_widget)
        panel.body_layout.addWidget(self.form_widget)
        return panel

    def _raw_panel(self):
        panel = Panel("调试指令")
        row = QHBoxLayout()
        self.raw_hex = QCheckBox("HEX")
        self.raw_wait = QCheckBox("等待返回")
        self.raw_wait.setChecked(True)
        self.raw_input = QLineEdit()
        self.raw_input.setPlaceholderText("ASCII文本或HEX字节，例如 5a ad 01 00 ae")
        self.raw_send_button = QPushButton("发送原始指令")
        self.raw_send_button.clicked.connect(self.send_raw)
        row.addWidget(self.raw_hex)
        row.addWidget(self.raw_wait)
        row.addWidget(self.raw_input, 1)
        row.addWidget(self.raw_send_button)
        panel.body_layout.addLayout(row)
        return panel

    def _result_panel(self):
        panel = Panel("执行结果")
        self.result_text = QTextEdit()
        self.result_text.setReadOnly(True)
        panel.body_layout.addWidget(self.result_text)
        return panel

    def _load_devices(self) -> None:
        self.device_combo.clear()
        for key, endpoint in self.container.config_service.serial_endpoints().items():
            self.device_combo.addItem("{} ({})".format(endpoint.display_name, key), key)
        self._load_commands()

    def _load_commands(self) -> None:
        key = self.device_combo.currentData()
        self.command_combo.clear()
        for spec in self.container.command_service.list_commands(key):
            self.command_combo.addItem("{} ({})".format(spec.label, spec.key), spec.key)
        self._build_params()

    def _build_params(self) -> None:
        while self.form.count():
            item = self.form.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self.param_inputs = {}
        device_key = self.device_combo.currentData()
        command_key = self.command_combo.currentData()
        if not device_key or not command_key:
            return
        spec = self.container.command_service.get_command(device_key, command_key)
        for param in spec.parameters:
            edit = QLineEdit()
            if param.default is not None:
                edit.setText(str(param.default))
            edit.setPlaceholderText("{}{}{}".format(
                "" if param.minimum is None else "min={}; ".format(param.minimum),
                "" if param.maximum is None else "max={}; ".format(param.maximum),
                param.value_type,
            ))
            self.param_inputs[param.name] = edit
            self.form.addRow(param.label, edit)

    def _params(self):
        data = {}
        for name, edit in self.param_inputs.items():
            text = edit.text().strip()
            data[name] = text
        return data

    def send_command(self) -> None:
        device_key = self.device_combo.currentData()
        command_key = self.command_combo.currentData()
        params = self._params()
        if device_key == "three_axis_motor":
            self._start_busy(self.send_button)
        self.runner.run(
            lambda: self.container.command_service.execute(device_key, command_key, params),
            self._command_done,
            self._command_failed,
        )

    def send_raw(self) -> None:
        device_key = self.device_combo.currentData()
        text = self.raw_input.text().strip()
        if self.raw_hex.isChecked():
            payload = bytes.fromhex(text)
        else:
            payload = text.encode("ascii")
        if device_key == "three_axis_motor" and self.raw_wait.isChecked():
            self._start_busy(self.raw_send_button)
        self.runner.run(
            lambda: self.container.command_service.execute_raw(device_key, payload, self.raw_wait.isChecked()),
            self._command_done,
            self._command_failed,
        )

    def _command_done(self, result) -> None:
        self._stop_busy()
        self.container.serial_logs.add(result)
        self.result_text.setPlainText(
            "success: {}\nmessage: {}\nrequest_hex: {}\nresponse_hex: {}\nparsed: {}".format(
                result.success,
                result.message,
                result.request_hex,
                result.response_hex,
                json.dumps(result.parsed, ensure_ascii=False) if result.parsed else "",
            )
        )
        self.log("{} / {}：{}".format(result.device_name, result.command_label, result.message))
        if not result.success and ("超时" in result.message or "30秒" in result.message):
            QMessageBox.warning(self, "三轴电机超时", result.message)

    def _command_failed(self, message: str) -> None:
        self._stop_busy()
        self.result_text.setPlainText("执行失败: {}".format(message))
        self.log("设备指令执行失败：{}".format(message))
        if "超时" in message or "30秒" in message:
            QMessageBox.warning(self, "三轴电机超时", message)

    def _start_busy(self, button) -> None:
        self._stop_busy()
        self.busy_indicator = ButtonBusyIndicator(button)

    def _stop_busy(self) -> None:
        if self.busy_indicator is not None:
            self.busy_indicator.stop()
            self.busy_indicator = None
