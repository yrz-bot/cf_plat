import sys
import traceback

from PySide2.QtCore import Qt
from PySide2.QtGui import QFont
from PySide2.QtWidgets import QApplication, QMessageBox

from plat_optics.app.container import build_container
from plat_optics.ui.dialogs.login_dialog import LoginDialog
from plat_optics.ui.main_window import MainWindow


class DesktopApplication:
    def __init__(self) -> None:
        QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
        QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)
        self.qt_app = QApplication(sys.argv)
        self.qt_app.setApplicationName("PLAT Optics")
        self.qt_app.setStyle("Fusion")
        font = QFont("Microsoft YaHei UI")
        font.setPixelSize(12)
        self.qt_app.setFont(font)
        self.container = build_container()

    def run(self) -> int:
        operator = self._login()
        if not operator:
            return 0
        window = MainWindow(self.container, operator)
        window.show()
        return self.qt_app.exec_()

    def _login(self) -> str:
        dialog = LoginDialog()
        if dialog.exec_() != dialog.Accepted:
            return ""
        return dialog.operator_name()


def install_exception_hook() -> None:
    def handle_exception(exc_type, exc_value, exc_traceback):
        message = "".join(traceback.format_exception(exc_type, exc_value, exc_traceback))
        QMessageBox.critical(None, "未处理异常", message[-3000:])

    sys.excepthook = handle_exception

