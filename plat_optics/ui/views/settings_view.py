from PySide2.QtWidgets import QComboBox, QHBoxLayout, QLabel, QPushButton, QPlainTextEdit, QVBoxLayout, QWidget

from plat_optics.ui.widgets.common import Panel


class SettingsView(QWidget):
    def __init__(self, container, log_callback, config_saved_callback=None, parent=None) -> None:
        super().__init__(parent)
        self.container = container
        self.log = log_callback
        self.config_saved_callback = config_saved_callback
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        panel = Panel("JSON 配置")
        toolbar = QHBoxLayout()
        self.kind = QComboBox()
        self.kind.addItem("devices.json", "devices")
        self.kind.addItem("app.json", "app")
        self.kind.addItem("camera.json", "camera")
        self.kind.addItem("motion_positions.json", "motion_positions")
        self.kind.addItem("rail_motor.json", "rail_motor")
        self.kind.currentTextChanged.connect(self.load_text)
        load = QPushButton("重新加载")
        save = QPushButton("保存")
        validate = QPushButton("校验")
        save.setObjectName("primary")
        load.clicked.connect(self.load_text)
        save.clicked.connect(self.save_text)
        validate.clicked.connect(self.validate_text)
        toolbar.addWidget(QLabel("配置文件"))
        toolbar.addWidget(self.kind)
        toolbar.addStretch()
        toolbar.addWidget(validate)
        toolbar.addWidget(load)
        toolbar.addWidget(save)
        panel.body_layout.addLayout(toolbar)
        self.editor = QPlainTextEdit()
        panel.body_layout.addWidget(self.editor, 1)
        layout.addWidget(panel)
        self.load_text()

    def load_text(self):
        name = self.kind.currentData()
        self.editor.setPlainText(self.container.config_service.read_config_text(name))
        self.log("已加载 {}".format(self.kind.currentText()))

    def validate_text(self):
        self.container.config_service.validate_text(self.kind.currentData(), self.editor.toPlainText())
        self.log("{} 校验通过".format(self.kind.currentText()))

    def save_text(self):
        name = self.kind.currentData()
        if name == "devices":
            self.container.config_service.save_devices_text(self.editor.toPlainText())
        elif name == "app":
            self.container.config_service.save_app_text(self.editor.toPlainText())
        elif name == "camera":
            self.container.config_service.save_camera_text(self.editor.toPlainText())
        elif name == "motion_positions":
            self.container.config_service.save_motion_positions_text(self.editor.toPlainText())
        else:
            self.container.config_service.save_rail_motor_text(self.editor.toPlainText())
        self.container.config_service.reload()
        if self.config_saved_callback is not None:
            self.config_saved_callback(name)
        self.log("{} 已保存并重新加载".format(self.kind.currentText()))
