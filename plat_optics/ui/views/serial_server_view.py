import json

from PySide2.QtCore import QObject, Signal
from PySide2.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from plat_optics.ui.widgets.common import ButtonBusyIndicator, Panel, StatusTag, ThreadRunner


class VirtualSerialBridge(QObject):
    event = Signal(object)


class EndpointEditDialog(QDialog):
    def __init__(self, key: str, endpoint, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("编辑串口配置")
        self.key = key
        self.transport = endpoint.transport
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.display_name = QLineEdit(endpoint.display_name)
        self.connect_timeout = self._timeout_box(endpoint.connect_timeout_ms)
        self.response_timeout = self._timeout_box(endpoint.response_timeout_ms)
        self.idle_timeout = self._timeout_box(endpoint.idle_timeout_ms)
        form.addRow("设备名称", self.display_name)
        if endpoint.transport == "serial":
            self.port_name = QComboBox()
            for port_name in ("COM1", "COM2", "COM3", "COM4"):
                self.port_name.addItem(port_name, port_name)
            index = self.port_name.findData(endpoint.port_name.upper())
            self.port_name.setCurrentIndex(max(0, index))
            self.baudrate = QSpinBox()
            self.baudrate.setRange(1200, 1000000)
            self.baudrate.setValue(endpoint.baudrate)
            self.bytesize = QComboBox()
            for value in (5, 6, 7, 8):
                self.bytesize.addItem(str(value), value)
            self.bytesize.setCurrentIndex(max(0, self.bytesize.findData(endpoint.bytesize)))
            self.parity = QComboBox()
            for label, value in (("无校验", "N"), ("偶校验", "E"), ("奇校验", "O"), ("Mark", "M"), ("Space", "S")):
                self.parity.addItem(label, value)
            self.parity.setCurrentIndex(max(0, self.parity.findData(endpoint.parity)))
            self.stopbits = QComboBox()
            for label, value in (("1", 1), ("1.5", 1.5), ("2", 2)):
                self.stopbits.addItem(label, value)
            self.stopbits.setCurrentIndex(max(0, self.stopbits.findData(endpoint.stopbits)))
            self.slave_id = QSpinBox()
            self.slave_id.setRange(1, 127)
            self.slave_id.setValue(endpoint.slave_id)
            form.addRow("串口号", self.port_name)
            form.addRow("波特率", self.baudrate)
            form.addRow("数据位", self.bytesize)
            form.addRow("校验位", self.parity)
            form.addRow("停止位", self.stopbits)
            form.addRow("站号", self.slave_id)
        else:
            self.host = QLineEdit(endpoint.host)
            self.port = QSpinBox()
            self.port.setRange(1, 65535)
            self.port.setValue(endpoint.port)
            form.addRow("Host", self.host)
            form.addRow("Port", self.port)
        form.addRow("连接超时(ms)", self.connect_timeout)
        form.addRow("响应超时(ms)", self.response_timeout)
        form.addRow("空闲超时(ms)", self.idle_timeout)
        layout.addLayout(form)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _timeout_box(self, value: int) -> QSpinBox:
        box = QSpinBox()
        box.setRange(1, 60000)
        box.setSingleStep(100)
        box.setValue(int(value))
        return box

    def values(self):
        data = {
            "display_name": self.display_name.text().strip(),
            "transport": self.transport,
            "connect_timeout_ms": self.connect_timeout.value(),
            "response_timeout_ms": self.response_timeout.value(),
            "idle_timeout_ms": self.idle_timeout.value(),
        }
        if self.transport == "serial":
            data.update({
                "port_name": self.port_name.currentData(),
                "baudrate": self.baudrate.value(),
                "bytesize": self.bytesize.currentData(),
                "parity": self.parity.currentData(),
                "stopbits": self.stopbits.currentData(),
                "slave_id": self.slave_id.value(),
            })
        else:
            data.update({
                "host": self.host.text().strip(),
                "port": self.port.value(),
            })
        return data


class SerialServerView(QWidget):
    def __init__(self, container, log_callback, parent=None) -> None:
        super().__init__(parent)
        self.container = container
        self.log = log_callback
        self.runner = ThreadRunner()
        self.last_errors = {}
        self.tags = {}
        self.device_frames = {}
        self.param_inputs = {}
        self.preview_payload = b""
        self.preview_dirty = False
        self.command_log_lines = []
        self.virtual_log_lines = []
        self.busy_indicator = None
        self.virtual_bridge = VirtualSerialBridge()
        self.virtual_bridge.event.connect(self._virtual_event_received)
        self.container.virtual_serial_server.event_callback = self.virtual_bridge.event.emit
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(4)
        layout.addWidget(self._control_panel())
        debug_row = QHBoxLayout()
        debug_row.setSpacing(4)
        debug_row.addWidget(self._send_panel(), 1)
        debug_row.addWidget(self._virtual_server_panel(), 1)
        layout.addLayout(debug_row)
        layout.addWidget(self._device_list_panel(), 1)
        self.refresh()
        self._load_send_devices()
        self._load_virtual_devices()
        self._refresh_virtual_rules()
        self._refresh_virtual_server_state()

    def _control_panel(self):
        panel = Panel("串口连接控制")
        header = QHBoxLayout()
        connect_all = QPushButton("连接所有")
        connect_all.setObjectName("primary")
        disconnect_all = QPushButton("断开所有")
        save_all = QPushButton("保存配置")
        save_all.setObjectName("warning")
        connect_all.clicked.connect(self.connect_all)
        disconnect_all.clicked.connect(self.disconnect_all)
        save_all.clicked.connect(lambda: self.log("devices.json 已保存，当前串口配置已加载"))
        header.addStretch()
        header.addWidget(connect_all)
        header.addWidget(disconnect_all)
        header.addWidget(save_all)
        panel.body_layout.addLayout(header)

        tags = QHBoxLayout()
        tags.addWidget(QLabel("串口连接概览："))
        for key, endpoint in self.container.config_service.serial_endpoints().items():
            tag = StatusTag(endpoint.display_name, "info")
            self.tags[key] = tag
            tags.addWidget(tag)
        tags.addStretch()
        panel.body_layout.addLayout(tags)
        return panel

    def _device_list_panel(self):
        panel = Panel("")
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        self.device_host = QWidget()
        self.device_layout = QVBoxLayout(self.device_host)
        self.device_layout.setContentsMargins(0, 0, 0, 0)
        self.device_layout.setSpacing(4)
        scroll.setWidget(self.device_host)
        panel.body_layout.addWidget(scroll, 1)
        return panel

    def _send_panel(self):
        panel = Panel("串口指令发送")
        command_row = QHBoxLayout()
        command_row.addWidget(QLabel("设备"))
        self.send_device_combo = QComboBox()
        self.send_device_combo.currentIndexChanged.connect(self._load_send_commands)
        command_row.addWidget(self.send_device_combo)
        command_row.addWidget(QLabel("指令"))
        self.send_command_combo = QComboBox()
        self.send_command_combo.currentIndexChanged.connect(self._build_send_params)
        command_row.addWidget(self.send_command_combo)
        self.wait_response_box = QCheckBox("接收返回值")
        command_row.addWidget(self.wait_response_box)
        self.send_button = QPushButton("发送指令")
        self.send_button.setObjectName("primary")
        self.send_button.clicked.connect(self.send_selected_command)
        command_row.addWidget(self.send_button)
        command_row.addStretch()
        panel.body_layout.addLayout(command_row)

        self.form_widget = QWidget()
        self.form = QFormLayout(self.form_widget)
        panel.body_layout.addWidget(self.form_widget)

        raw_row = QHBoxLayout()
        self.mode_group = QButtonGroup(self)
        self.mode_group.setExclusive(True)
        self.hex_mode_button = QPushButton("HEX")
        self.hex_mode_button.setObjectName("segmentButton")
        self.hex_mode_button.setCheckable(True)
        self.hex_mode_button.setChecked(True)
        self.str_mode_button = QPushButton("STR")
        self.str_mode_button.setObjectName("segmentButton")
        self.str_mode_button.setCheckable(True)
        self.mode_group.addButton(self.hex_mode_button)
        self.mode_group.addButton(self.str_mode_button)
        self.hex_mode_button.clicked.connect(lambda _checked=False: self._refresh_preview_display())
        self.str_mode_button.clicked.connect(lambda _checked=False: self._refresh_preview_display())
        self.raw_input = QLineEdit()
        self.raw_input.setPlaceholderText("选择指令后自动生成；也可直接编辑后发送")
        self.raw_input.textEdited.connect(self._mark_preview_dirty)
        raw_row.addWidget(QLabel("内容"))
        raw_row.addWidget(self.hex_mode_button)
        raw_row.addWidget(self.str_mode_button)
        raw_row.addWidget(self.raw_input, 1)
        panel.body_layout.addLayout(raw_row)

        self.command_result_text = QTextEdit()
        self.command_result_text.setReadOnly(True)
        self.command_result_text.setMaximumHeight(86)
        self.command_result_text.setPlaceholderText("发送后显示简洁收发记录")
        clear_command_log = QPushButton("清空发送记录")
        clear_command_log.clicked.connect(self.clear_command_log)
        command_log_row = QHBoxLayout()
        command_log_row.addWidget(self.command_result_text, 1)
        command_log_row.addWidget(clear_command_log)
        panel.body_layout.addLayout(command_log_row)
        return panel

    def _virtual_server_panel(self):
        panel = Panel("虚拟串口服务器")
        control = QHBoxLayout()
        control.addWidget(QLabel("监听"))
        self.virtual_host = QLineEdit("127.0.0.1")
        self.virtual_host.setFixedWidth(120)
        control.addWidget(self.virtual_host)
        control.addWidget(QLabel("未知指令"))
        self.virtual_mode = QComboBox()
        self.virtual_mode.setFixedWidth(92)
        self.virtual_mode.addItem("回显", "echo")
        self.virtual_mode.addItem("固定回复", "fixed")
        self.virtual_mode.addItem("不回复", "none")
        control.addWidget(self.virtual_mode)
        control.addWidget(QLabel("固定HEX"))
        self.virtual_fixed_response = QLineEdit("aa bb cc dd ff")
        self.virtual_fixed_response.setFixedWidth(150)
        control.addWidget(self.virtual_fixed_response)
        control.addWidget(QLabel("延迟(ms)"))
        self.virtual_delay = QSpinBox()
        self.virtual_delay.setRange(0, 60000)
        self.virtual_delay.setSingleStep(50)
        self.virtual_delay.setFixedWidth(92)
        control.addWidget(self.virtual_delay)
        self.virtual_start_button = QPushButton("启动")
        self.virtual_start_button.setObjectName("success")
        self.virtual_start_button.clicked.connect(self.start_virtual_server)
        self.virtual_stop_button = QPushButton("停止")
        self.virtual_stop_button.setObjectName("danger")
        self.virtual_stop_button.clicked.connect(self.stop_virtual_server)
        control.addWidget(self.virtual_start_button)
        control.addWidget(self.virtual_stop_button)
        control.addStretch()
        panel.body_layout.addLayout(control)

        status_row = QHBoxLayout()
        status_row.addWidget(QLabel("状态"))
        self.virtual_status = QLabel("未启动")
        self.virtual_status.setObjectName("secondary")
        status_row.addWidget(self.virtual_status, 1)
        panel.body_layout.addLayout(status_row)

        rule = QHBoxLayout()
        rule.addWidget(QLabel("指定回复"))
        self.virtual_rule_device = QComboBox()
        rule.addWidget(self.virtual_rule_device)
        self.virtual_request_hex = QLineEdit()
        self.virtual_request_hex.setPlaceholderText("请求HEX")
        self.virtual_request_hex.setMinimumWidth(170)
        rule.addWidget(self.virtual_request_hex)
        self.virtual_response_hex = QLineEdit()
        self.virtual_response_hex.setPlaceholderText("响应HEX；留空=不回复")
        self.virtual_response_hex.setMinimumWidth(180)
        rule.addWidget(self.virtual_response_hex)
        add_rule = QPushButton("添加/更新")
        add_rule.clicked.connect(self.add_virtual_rule)
        delete_rule = QPushButton("删除")
        delete_rule.clicked.connect(self.delete_virtual_rule)
        self.virtual_rule_combo = QComboBox()
        self.virtual_rule_combo.setMinimumWidth(240)
        rule.addWidget(add_rule)
        rule.addWidget(self.virtual_rule_combo)
        rule.addWidget(delete_rule)
        rule.addStretch()
        panel.body_layout.addLayout(rule)

        self.virtual_log_text = QTextEdit()
        self.virtual_log_text.setReadOnly(True)
        self.virtual_log_text.setMaximumHeight(86)
        self.virtual_log_text.setPlaceholderText("启动后显示虚拟串口收到的请求和回复")
        clear_log = QPushButton("清空接收记录")
        clear_log.clicked.connect(self.clear_virtual_log)
        log_row = QHBoxLayout()
        log_row.addWidget(self.virtual_log_text, 1)
        log_row.addWidget(clear_log)
        panel.body_layout.addLayout(log_row)
        return panel

    def refresh(self) -> None:
        while self.device_layout.count():
            item = self.device_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        endpoints = self.container.config_service.serial_endpoints()
        for key, endpoint in endpoints.items():
            self.device_layout.addWidget(self._device_card(key, endpoint))
            connected = self.container.serial_manager.client(key).is_connected()
            if key in self.tags:
                self.tags[key].setText(endpoint.display_name)
                self.tags[key].set_state("success" if connected else "info")
        self.device_layout.addStretch()
        self._update_send_button_state()

    def reload_serial_config(self) -> None:
        if self.container.virtual_serial_server.is_running():
            self.container.virtual_serial_server.stop()
            self.log("串口配置已变更，虚拟串口服务器已停止，请重新启动")
        self._load_send_devices()
        self._load_virtual_devices()
        self._refresh_virtual_server_state()
        self.refresh()

    def _load_virtual_devices(self) -> None:
        if not hasattr(self, "virtual_rule_device"):
            return
        current = self.virtual_rule_device.currentData()
        self.virtual_rule_device.blockSignals(True)
        self.virtual_rule_device.clear()
        self.virtual_rule_device.addItem("全部设备", "*")
        for key, endpoint in self.container.config_service.serial_endpoints().items():
            if endpoint.transport != "tcp":
                continue
            self.virtual_rule_device.addItem("{} ({})".format(endpoint.display_name, key), key)
        index = self.virtual_rule_device.findData(current)
        self.virtual_rule_device.setCurrentIndex(max(0, index))
        self.virtual_rule_device.blockSignals(False)

    def start_virtual_server(self) -> None:
        try:
            fixed_response = bytes.fromhex(self.virtual_fixed_response.text().strip())
            self.container.virtual_serial_server.start(
                self.container.config_service.serial_endpoints(),
                host=self.virtual_host.text().strip() or "127.0.0.1",
                unknown_mode=self.virtual_mode.currentData(),
                fixed_response=fixed_response,
                delay_ms=self.virtual_delay.value(),
                verbose=False,
            )
        except ValueError as exc:
            QMessageBox.warning(self, "提示", "固定回复HEX格式错误：{}".format(exc))
            return
        except Exception as exc:
            QMessageBox.warning(self, "提示", "虚拟串口服务器启动失败：{}".format(exc))
            return
        self._refresh_virtual_server_state()
        self.log("虚拟串口服务器已启动：{}".format("；".join(self.container.virtual_serial_server.listening_endpoints())))

    def stop_virtual_server(self) -> None:
        self.container.virtual_serial_server.stop()
        self._refresh_virtual_server_state()
        self.log("虚拟串口服务器已停止")

    def _refresh_virtual_server_state(self) -> None:
        if not hasattr(self, "virtual_start_button"):
            return
        running = self.container.virtual_serial_server.is_running()
        self.virtual_start_button.setEnabled(not running)
        self.virtual_stop_button.setEnabled(running)
        self.virtual_host.setEnabled(not running)
        self.virtual_mode.setEnabled(not running)
        self.virtual_fixed_response.setEnabled(not running)
        self.virtual_delay.setEnabled(not running)
        if running:
            self.virtual_status.setText("运行中：{} 个端口".format(len(self.container.virtual_serial_server.listening_endpoints())))
        else:
            self.virtual_status.setText("未启动")

    def add_virtual_rule(self) -> None:
        request_hex = self.virtual_request_hex.text().strip()
        response_hex = self.virtual_response_hex.text().strip()
        if not request_hex:
            QMessageBox.warning(self, "提示", "请输入请求HEX")
            return
        try:
            self.container.virtual_serial_server.set_rule(
                self.virtual_rule_device.currentData() or "*",
                request_hex,
                response_hex,
            )
        except ValueError as exc:
            QMessageBox.warning(self, "提示", "指定回复HEX格式错误：{}".format(exc))
            return
        self._refresh_virtual_rules()
        self.log("虚拟串口指定回复已更新")

    def delete_virtual_rule(self) -> None:
        rule = self.virtual_rule_combo.currentData()
        if not rule:
            QMessageBox.information(self, "提示", "暂无可删除的指定回复")
            return
        self.container.virtual_serial_server.remove_rule(rule["device_key"], rule["request_hex"])
        self._refresh_virtual_rules()
        self.log("虚拟串口指定回复已删除")

    def _refresh_virtual_rules(self) -> None:
        if not hasattr(self, "virtual_rule_combo"):
            return
        self.virtual_rule_combo.clear()
        rules = self.container.virtual_serial_server.rules()
        if not rules:
            self.virtual_rule_combo.addItem("无指定回复规则", None)
            return
        endpoints = self.container.config_service.serial_endpoints()
        for rule in rules:
            device_key = rule["device_key"]
            if device_key == "*":
                device_name = "全部设备"
            else:
                device_name = endpoints.get(device_key).display_name if device_key in endpoints else device_key
            response = rule["response_hex"] or "<不回复>"
            self.virtual_rule_combo.addItem(
                "{}: {} -> {}".format(device_name, rule["request_hex"], response),
                rule,
            )

    def clear_virtual_log(self) -> None:
        self.virtual_log_lines = []
        self.virtual_log_text.clear()

    def _virtual_event_received(self, event) -> None:
        request = event.get("request", b"")
        response = event.get("response")
        response_text = "<不回复>" if response is None else response.hex(" ")
        response_ascii = "" if response is None else self._bytes_to_text(response)
        line = "[{timestamp}] {display_name}({device_key}) {endpoint} <- {rx_hex} ({rx_text}) -> {tx_hex} ({tx_text}) [{source}]".format(
            timestamp=event.get("timestamp", ""),
            display_name=event.get("display_name", ""),
            device_key=event.get("device_key", ""),
            endpoint=event.get("endpoint", ""),
            rx_hex=request.hex(" "),
            rx_text=self._bytes_to_text(request),
            tx_hex=response_text,
            tx_text=response_ascii,
            source=event.get("source", ""),
        )
        self.virtual_log_lines.append(line)
        self.virtual_log_lines = self.virtual_log_lines[-500:]
        self.virtual_log_text.setPlainText("\n".join(self.virtual_log_lines))
        self.virtual_log_text.moveCursor(self.virtual_log_text.textCursor().End)

    def _device_card(self, key: str, endpoint):
        card = QFrame()
        card.setObjectName("deviceCard")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(12, 10, 12, 10)
        header = QHBoxLayout()
        title = QLabel(endpoint.display_name)
        title.setObjectName("deviceTitle")
        title.setMinimumWidth(120)
        endpoint_label = QLabel(endpoint.endpoint_label)
        endpoint_label.setObjectName("secondary")
        header.addWidget(title)
        header.addWidget(endpoint_label)
        header.addStretch()
        edit = QPushButton("编辑")
        edit.clicked.connect(lambda _=False, k=key: self.edit_device(k))
        connected = self.container.serial_manager.client(key).is_connected()
        toggle = QPushButton("断开" if connected else "连接")
        toggle.setObjectName("danger" if connected else "success")
        toggle.clicked.connect(lambda _=False, k=key: self.toggle(k))
        header.addWidget(edit)
        header.addWidget(toggle)
        layout.addLayout(header)

        meta = QHBoxLayout()
        if endpoint.transport == "serial":
            stopbits = int(endpoint.stopbits) if float(endpoint.stopbits).is_integer() else endpoint.stopbits
            items = [
                "类型: 本机串口",
                "串口: {}".format(endpoint.port_name),
                "波特率: {}".format(endpoint.baudrate),
                "格式: {}{}{}".format(endpoint.bytesize, endpoint.parity, stopbits),
                "站号: {}".format(endpoint.slave_id),
            ]
        else:
            items = [
                "类型: TCP",
                "Host: {}".format(endpoint.host),
                "Port: {}".format(endpoint.port),
            ]
        items.extend([
            "连接超时(ms): {}".format(endpoint.connect_timeout_ms),
            "响应超时(ms): {}".format(endpoint.response_timeout_ms),
            "空闲超时(ms): {}".format(endpoint.idle_timeout_ms),
            "最近错误: {}".format(self.last_errors.get(key, "")),
        ])
        for text in items:
            label = QLabel(text)
            label.setObjectName("secondary")
            meta.addWidget(label)
        meta.addStretch()
        layout.addLayout(meta)
        return card

    def _load_send_devices(self) -> None:
        if not hasattr(self, "send_device_combo"):
            return
        current = self.send_device_combo.currentData()
        self.send_device_combo.blockSignals(True)
        self.send_device_combo.clear()
        for key, endpoint in self.container.config_service.serial_endpoints().items():
            self.send_device_combo.addItem("{} ({})".format(endpoint.display_name, key), key)
        index = self.send_device_combo.findData(current)
        self.send_device_combo.setCurrentIndex(max(0, index))
        self.send_device_combo.blockSignals(False)
        self._load_send_commands()
        self._update_send_button_state()

    def _load_send_commands(self) -> None:
        if not hasattr(self, "send_command_combo"):
            return
        key = self.send_device_combo.currentData()
        current = self.send_command_combo.currentData()
        self.send_command_combo.blockSignals(True)
        self.send_command_combo.clear()
        for spec in self.container.command_service.list_commands(key):
            self.send_command_combo.addItem("{} ({})".format(spec.label, spec.key), spec.key)
        index = self.send_command_combo.findData(current)
        self.send_command_combo.setCurrentIndex(max(0, index))
        self.send_command_combo.blockSignals(False)
        self._build_send_params()
        self._update_send_button_state()

    def _build_send_params(self) -> None:
        while self.form.count():
            item = self.form.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self.param_inputs = {}
        device_key = self.send_device_combo.currentData()
        command_key = self.send_command_combo.currentData()
        if not device_key or not command_key:
            self.wait_response_box.setChecked(False)
            self.preview_payload = b""
            self._set_raw_input("")
            return
        spec = self.container.command_service.get_command(device_key, command_key)
        self.wait_response_box.setChecked(bool(spec.wait_response))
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
            edit.textChanged.connect(lambda _text: self._update_request_preview())
            self.form.addRow(param.label, edit)
        self._update_request_preview()

    def _send_params(self):
        return {name: edit.text().strip() for name, edit in self.param_inputs.items()}

    def send_selected_command(self) -> None:
        device_key = self.send_device_combo.currentData()
        command_key = self.send_command_combo.currentData()
        if not device_key:
            QMessageBox.warning(self, "提示", "请先选择设备")
            return
        if not self._selected_device_connected():
            QMessageBox.warning(self, "提示", "当前设备未连接")
            return
        payload = self._payload_from_input()
        if payload is None:
            return
        wait_response = self.wait_response_box.isChecked()
        if command_key and not self.preview_dirty:
            params = self._send_params()
            worker = lambda: self._execute_command(device_key, command_key, params, wait_response)
        else:
            worker = lambda: self._execute_raw(device_key, payload, wait_response)
        if device_key == "three_axis_motor" and wait_response:
            self._start_busy(self.send_button)
        self.runner.run(worker, self._command_ok, self._command_failed)

    def _update_request_preview(self) -> None:
        device_key = self.send_device_combo.currentData()
        command_key = self.send_command_combo.currentData()
        if not device_key or not command_key:
            self.preview_payload = b""
            self._set_raw_input("")
            return
        try:
            spec = self.container.command_service.get_command(device_key, command_key)
            self.preview_payload = self.container.command_service.build_request(spec, self._send_params())
            self.raw_input.setPlaceholderText("选择指令后自动生成；也可直接编辑后发送")
            self._refresh_preview_display()
            self.preview_dirty = False
        except Exception as exc:
            self.preview_payload = b""
            self._set_raw_input("")
            self.raw_input.setPlaceholderText("指令参数错误：{}".format(exc))

    def _refresh_preview_display(self) -> None:
        payload = self.preview_payload
        if not payload:
            self._set_raw_input("")
            return
        if self.hex_mode_button.isChecked():
            self._set_raw_input(payload.hex(" "))
        else:
            self._set_raw_input(self._bytes_to_text(payload))
        self.preview_dirty = False

    def _set_raw_input(self, text: str) -> None:
        self.raw_input.blockSignals(True)
        self.raw_input.setText(text)
        self.raw_input.blockSignals(False)

    def _mark_preview_dirty(self, _text: str) -> None:
        self.preview_dirty = True

    def _payload_from_input(self):
        text = self.raw_input.text().strip()
        if not text:
            QMessageBox.warning(self, "提示", "请输入指令内容")
            return None
        try:
            if self.hex_mode_button.isChecked():
                return bytes.fromhex(text)
            return self._text_to_bytes(text)
        except ValueError as exc:
            QMessageBox.warning(self, "提示", "HEX格式错误：{}".format(exc))
        except UnicodeEncodeError as exc:
            QMessageBox.warning(self, "提示", "字符串只能包含 ASCII 字符：{}".format(exc))
        return None

    def _selected_device_connected(self) -> bool:
        device_key = self.send_device_combo.currentData()
        if not device_key:
            return False
        return self.container.serial_manager.client(device_key).is_connected()

    def _update_send_button_state(self) -> None:
        if hasattr(self, "send_button"):
            if self.busy_indicator is not None:
                self.send_button.setEnabled(False)
                return
            self.send_button.setEnabled(self._selected_device_connected())

    def _execute_raw(self, device_key: str, payload: bytes, wait_response: bool):
        result = self.container.command_service.execute_raw(device_key, payload, wait_response)
        self.container.serial_logs.add(result)
        return result

    def _execute_command(self, key: str, command_key: str, params, wait_response=None):
        result = self.container.command_service.execute(key, command_key, params, wait_response=wait_response)
        self.container.serial_logs.add(result)
        return result

    def _command_ok(self, result) -> None:
        self._stop_busy()
        self._append_command_log(result)
        self.log("{} / {}：{}".format(result.device_name, result.command_label, result.message))
        if not result.success and ("超时" in result.message or "30秒" in result.message):
            QMessageBox.warning(self, "三轴电机超时", result.message)
        self.refresh()

    def _command_failed(self, message: str) -> None:
        self._stop_busy()
        self._append_command_error(message)
        self.log("设备指令执行失败：{}".format(message))
        if "超时" in message or "30秒" in message:
            QMessageBox.warning(self, "三轴电机超时", message)
        self.refresh()

    def _start_busy(self, button) -> None:
        self._stop_busy()
        self.busy_indicator = ButtonBusyIndicator(button)

    def _stop_busy(self) -> None:
        if self.busy_indicator is not None:
            self.busy_indicator.stop()
            self.busy_indicator = None

    def _append_command_log(self, result) -> None:
        line = "{}({}) / {}({}) <- {} ({}) -> {} ({}) [{}]".format(
            self._safe_text(result.device_name),
            self._safe_text(result.device_key),
            self._safe_text(result.command_label),
            self._safe_text(result.command_key),
            result.request_hex or "<空>",
            self._bytes_to_text(result.request_bytes),
            result.response_hex or "<无返回>",
            self._bytes_to_text(result.response_bytes),
            self._safe_text(result.message),
        )
        self.command_log_lines.append(line)
        self.command_log_lines = self.command_log_lines[-200:]
        self.command_result_text.setPlainText("\n".join(self.command_log_lines))
        self.command_result_text.moveCursor(self.command_result_text.textCursor().End)

    def _append_command_error(self, message: str) -> None:
        self.command_log_lines.append("执行失败 [{}]".format(self._safe_text(message)))
        self.command_log_lines = self.command_log_lines[-200:]
        self.command_result_text.setPlainText("\n".join(self.command_log_lines))
        self.command_result_text.moveCursor(self.command_result_text.textCursor().End)

    def clear_command_log(self) -> None:
        self.command_log_lines = []
        self.command_result_text.clear()

    def _format_command_result(self, result) -> str:
        parsed = self._safe_text(json.dumps(result.parsed, ensure_ascii=False)) if result.parsed else ""
        params = self._safe_text(json.dumps(result.params, ensure_ascii=False)) if result.params else ""
        return "\n".join([
            "设备: {} ({})".format(self._safe_text(result.device_name), self._safe_text(result.device_key)),
            "指令: {} ({})".format(self._safe_text(result.command_label), self._safe_text(result.command_key)),
            "成功: {}".format("是" if result.success else "否"),
            "消息: {}".format(self._safe_text(result.message)),
            "参数: {}".format(params),
            "发送HEX: {}".format(result.request_hex),
            "发送字符串: {}".format(self._bytes_to_text(result.request_bytes)),
            "返回HEX: {}".format(result.response_hex),
            "返回字符串: {}".format(self._bytes_to_text(result.response_bytes)),
            "解析结果: {}".format(parsed),
        ])

    @staticmethod
    def _bytes_to_text(data: bytes) -> str:
        if not data:
            return ""
        parts = []
        for byte in data:
            if byte == 0x0D:
                parts.append("\\r")
            elif byte == 0x0A:
                parts.append("\\n")
            elif byte == 0x09:
                parts.append("\\t")
            elif 0x20 <= byte <= 0x7E:
                parts.append(chr(byte))
            else:
                parts.append("\\x{:02x}".format(byte))
        return "".join(parts)

    @staticmethod
    def _text_to_bytes(text: str) -> bytes:
        output = bytearray()
        index = 0
        while index < len(text):
            char = text[index]
            if char != "\\":
                output.extend(char.encode("ascii"))
                index += 1
                continue
            if index + 1 >= len(text):
                output.append(ord("\\"))
                index += 1
                continue
            marker = text[index + 1]
            if marker == "r":
                output.append(0x0D)
                index += 2
            elif marker == "n":
                output.append(0x0A)
                index += 2
            elif marker == "t":
                output.append(0x09)
                index += 2
            elif marker == "\\":
                output.append(ord("\\"))
                index += 2
            elif marker == "x" and index + 3 < len(text):
                output.append(int(text[index + 2:index + 4], 16))
                index += 4
            else:
                output.extend(marker.encode("ascii"))
                index += 2
        return bytes(output)

    @staticmethod
    def _safe_text(value) -> str:
        return str(value).replace("\x00", "\\x00").replace("\r", "\\r").replace("\n", "\\n")

    def edit_device(self, key: str) -> None:
        endpoints = self.container.config_service.serial_endpoints()
        dialog = EndpointEditDialog(key, endpoints[key], self)
        if dialog.exec_() != QDialog.Accepted:
            return
        data = self.container.config_service.devices_config()
        data["serial_devices"][key] = dialog.values()
        self.container.config_service.save_devices_text(json.dumps(data, ensure_ascii=False, indent=2))
        self._rebuild_serial_runtime()
        self.log("{} 串口配置已保存".format(key))

    def _rebuild_serial_runtime(self) -> None:
        self.container.reload_serial_runtime()
        self.reload_serial_config()

    def toggle(self, key: str) -> None:
        client = self.container.serial_manager.client(key)
        fn = client.disconnect if client.is_connected() else client.connect
        self.runner.run(lambda: (fn(), key)[1], self._ok, self._failed)

    def connect_all(self) -> None:
        self.runner.run(lambda: (self.container.serial_manager.connect_all(), "全部设备")[1], self._ok, self._failed)

    def disconnect_all(self) -> None:
        self.runner.run(lambda: (self.container.serial_manager.disconnect_all(), "全部设备")[1], self._ok, self._failed)

    def _ok(self, key) -> None:
        self.log("{} 操作完成".format(key))
        self.refresh()

    def _failed(self, message: str) -> None:
        self.log("串口操作失败：{}".format(message))
        self.refresh()
