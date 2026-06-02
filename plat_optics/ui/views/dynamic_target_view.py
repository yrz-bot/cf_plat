from PySide2.QtWidgets import QLabel, QVBoxLayout, QWidget

from plat_optics.ui.widgets.common import Panel


class DynamicTargetView(QWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        panel = Panel("动态目标模拟")
        label = QLabel("旧 dynamicTarget.html 为空页面，当前保留入口等待后续硬件流程定义。")
        label.setWordWrap(True)
        panel.body_layout.addWidget(label)
        layout.addWidget(panel)
        layout.addStretch()
