from PySide2.QtWidgets import (
    QAction,
    QApplication,
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from plat_optics.ui.resources.style import APP_QSS
from plat_optics.ui.views.dashboard_view import DashboardView
from plat_optics.ui.views.laser_distance_view import LaserDistanceView
from plat_optics.ui.views.optical_axis_view import OpticalAxisView
from plat_optics.ui.views.rail_motor_view import RailMotorView
from plat_optics.ui.views.records_view import RecordsView
from plat_optics.ui.views.serial_server_view import SerialServerView
from plat_optics.ui.views.settings_view import SettingsView


MENU_LABELS = [
    "首页",
    "串口设置",
    "导轨控制",
    "光轴一致性测试",
    "激光模拟测距",
    "测试记录",
    "系统设置",
]


class MainWindow(QMainWindow):
    def __init__(self, container, operator: str) -> None:
        super().__init__()
        self.container = container
        self.operator = operator
        self.setWindowTitle("光电测试系统软件平台")
        self.setMinimumSize(1280, 760)
        self.setStyleSheet(APP_QSS)
        self._build_ui()
        self._apply_default_window_size()
        self.statusBar().showMessage("就绪")

    def append_log(self, text: str) -> None:
        self.log_text.append(text)
        self.statusBar().showMessage(text)

    def _build_ui(self) -> None:
        root = QWidget()
        root.setObjectName("root")
        layout = QVBoxLayout(root)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(4)
        layout.addWidget(self._topbar())
        self.stack = QStackedWidget()
        layout.addWidget(self._menubar())
        layout.addWidget(self.stack, 1)
        self.log_text = QTextEdit()
        self.log_text.setMaximumHeight(96)
        self.log_text.setReadOnly(True)
        self.log_text.setPlaceholderText("运行日志")
        layout.addWidget(self.log_text)
        self.setCentralWidget(root)

        self.view_map = {
            "首页": DashboardView(self.container, self.operator),
            "串口设置": SerialServerView(self.container, self.append_log),
            "导轨控制": RailMotorView(self.container, self.append_log),
            "光轴一致性测试": OpticalAxisView(self.container, self.operator, self.append_log),
            "激光模拟测距": LaserDistanceView(self.container, self.append_log),
            "测试记录": RecordsView(self.container, self.append_log),
            "系统设置": SettingsView(self.container, self.append_log, self._config_saved),
        }
        self.views = [(label, self.view_map[label]) for label in MENU_LABELS]
        for _label, view in self.views:
            self.stack.addWidget(view)

    def _config_saved(self, name: str) -> None:
        if name == "devices":
            self.container.reload_serial_runtime()
            self.view_map["串口设置"].reload_serial_config()
            self.view_map["导轨控制"].reload_serial_config()
            self.view_map["测试记录"].reload_serial_config()
        elif name == "app":
            self.container.reload_app_runtime()
            self.view_map["测试记录"].refresh()
        elif name == "camera":
            optical_view = self.view_map["光轴一致性测试"]
            if getattr(optical_view, "camera_connected", False):
                optical_view.disconnect_camera()
            self.container.reload_camera_runtime()
            optical_view.reload_camera_config()
        elif name == "motion_positions":
            for view in self.view_map.values():
                reload_positions = getattr(view, "reload_motion_positions_config", None)
                if reload_positions is not None:
                    reload_positions()
        elif name == "rail_motor":
            self.container.config_service.reload()
            self.view_map["导轨控制"].reload_rail_motor_config()

    def _apply_default_window_size(self) -> None:
        screen = QApplication.primaryScreen() if QApplication.instance() else None
        if screen is None:
            self.resize(1600, 940)
            return
        available = screen.availableGeometry()
        width = min(available.width(), max(1600, int(available.width() * 0.90)))
        height = min(available.height(), max(940, int(available.height() * 0.90)))
        self.resize(width, height)

    def _topbar(self) -> QWidget:
        frame = QFrame()
        frame.setObjectName("topbar")
        frame.setFixedHeight(40)
        layout = QHBoxLayout(frame)
        layout.setContentsMargins(8, 0, 8, 0)
        layout.setSpacing(4)
        title = QLabel("光电测试系统软件平台")
        title.setObjectName("title")
        layout.addWidget(title)
        layout.addStretch()
        user = QLabel("用户：{}".format(self.operator))
        user.setObjectName("secondary")
        layout.addWidget(user)
        switch = QAction("切换用户", self)
        switch.triggered.connect(lambda: QMessageBox.information(self, "提示", "请重启程序后切换用户"))
        return frame

    def _menubar(self) -> QWidget:
        frame = QFrame()
        frame.setObjectName("menubar")
        frame.setFixedHeight(24)
        layout = QHBoxLayout(frame)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.menu_group = QButtonGroup(self)
        self.menu_group.setExclusive(True)
        for index, label in enumerate(MENU_LABELS):
            button = QPushButton(label)
            button.setObjectName("menuButton")
            button.setCheckable(True)
            button.setFixedHeight(24)
            self.menu_group.addButton(button, index)
            layout.addWidget(button)
        layout.addStretch()
        self.menu_group.buttonClicked[int].connect(self.stack.setCurrentIndex)
        self.menu_group.button(0).setChecked(True)
        return frame

    def closeEvent(self, event) -> None:
        try:
            self.container.virtual_serial_server.stop()
        except Exception:
            pass
        super().closeEvent(event)
