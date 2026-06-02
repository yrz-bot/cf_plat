from PySide2.QtCore import Qt
from PySide2.QtWidgets import QDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout


class LoginDialog(QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("光电测试系统软件平台")
        self.setMinimumWidth(520)
        layout = QVBoxLayout(self)
        title = QLabel("光电测试系统软件平台")
        title.setAlignment(Qt.AlignCenter)
        title.setStyleSheet("font-size:24px;font-weight:600;margin:20px;")
        layout.addWidget(title)
        version = QLabel("v1.4 (2026-01)")
        version.setAlignment(Qt.AlignCenter)
        version.setStyleSheet("color:#6b7280;margin-bottom:12px;")
        layout.addWidget(version)
        form = QFormLayout()
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("请输入用户名")
        form.addRow("用户名", self.name_edit)
        layout.addLayout(form)
        buttons = QHBoxLayout()
        buttons.addStretch()
        login = QPushButton("登录")
        login.setObjectName("primary")
        login.clicked.connect(self._accept_if_valid)
        buttons.addWidget(login)
        layout.addLayout(buttons)
        self.name_edit.returnPressed.connect(self._accept_if_valid)

    def operator_name(self) -> str:
        return self.name_edit.text().strip()

    def _accept_if_valid(self) -> None:
        if self.operator_name():
            self.accept()
