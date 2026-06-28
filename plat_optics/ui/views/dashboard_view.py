from PySide2.QtCore import Qt
from PySide2.QtGui import QPixmap
from PySide2.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from plat_optics.utils.paths import resolve_resource_path
from plat_optics.ui.widgets.common import Panel, StatusTag


class DashboardView(QWidget):
    def __init__(self, container, operator: str, parent=None) -> None:
        super().__init__(parent)
        self.container = container
        self.operator = operator
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(4)
        layout.addWidget(self._intro_panel())
        layout.addWidget(self._summary_panel())
        layout.addWidget(self._hardware_panel())
        layout.addStretch()

    def _intro_panel(self):
        panel = Panel("系统说明")
        row = QHBoxLayout()
        image = QLabel()
        image.setAlignment(Qt.AlignCenter)
        image.setMinimumSize(420, 230)
        image_path = resolve_resource_path("plat_optics/ui/resources/system_intro.png")
        pixmap = QPixmap(str(image_path))
        if not pixmap.isNull():
            image.setPixmap(pixmap.scaled(520, 300, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        else:
            image.setText("系统示意图未加载")
        text = QLabel(
            "使用流程：\n"
            "1. 在串口设置中确认 TCP 或 COM 参数并连接设备。\n"
            "2. 在导轨控制中完成导轨连续运行、微调、回零和急停控制。\n"
            "3. 在光轴一致性测试中按旧版流程完成粗调、基准光轴、测试光轴和结果保存。\n"
            "4. 在激光模拟测距、串口设置中发送对应设备指令。\n"
            "5. 在测试记录中查询、删除和导出通信日志与光轴测试报告。"
        )
        text.setWordWrap(True)
        text.setObjectName("secondary")
        row.addWidget(image, 1)
        row.addWidget(text, 1)
        panel.body_layout.addLayout(row)
        return panel

    def _summary_panel(self):
        panel = Panel("使用说明")
        grid = QGridLayout()
        grid.setHorizontalSpacing(24)
        grid.setVerticalSpacing(10)
        cfg = self.container.config_service
        endpoints = cfg.serial_endpoints()
        connected = sum(1 for c in self.container.serial_manager.clients().values() if c.is_connected())
        rows = [
            ("软件名称", cfg.app_config()["app_name"]),
            ("当前用户", self.operator),
            ("配置目录", str(cfg.config_dir)),
            ("数据库路径", str(cfg.database_path())),
            ("串口设备总数", str(len(endpoints))),
            ("已连接设备数", str(connected)),
            ("最近操作状态", "就绪"),
        ]
        for row, (key, value) in enumerate(rows):
            grid.addWidget(QLabel(key), row, 0)
            label = QLabel(value)
            label.setObjectName("secondary")
            grid.addWidget(label, row, 1)
        panel.body_layout.addLayout(grid)
        return panel

    def _hardware_panel(self):
        panel = Panel("硬件 SDK 可用性摘要")
        items = [
            ("虚拟图像模式", self.container.virtual_camera.is_available()),
            ("MVS 工业相机 SDK", self.container.mvs_camera.is_available()),
            ("SDI 采集 SDK", self.container.sdi_camera.is_available()),
        ]
        for label, ok in items:
            tag = StatusTag("{}：{}".format(label, "可用" if ok else "不可用"), "success" if ok else "info")
            panel.body_layout.addWidget(tag)
        return panel
