from PySide2.QtWidgets import QLabel, QVBoxLayout, QWidget

from plat_optics.ui.widgets.common import Panel


class LaserEnergyView(QWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        panel = Panel("激光能量测试")
        label = QLabel("使用单独的激光能量计测量激光能量与重频。")
        label.setWordWrap(True)
        panel.body_layout.addWidget(label)
        layout.addWidget(panel)
        layout.addStretch()
