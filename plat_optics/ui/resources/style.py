APP_QSS = """
QMainWindow, QWidget#root {
    background: #f3f6fb;
    color: #23344d;
    font-family: "Microsoft YaHei", "Microsoft YaHei UI", "Segoe UI", Arial;
    font-size: 12px;
}
QWidget {
    color: #23344d;
}
QFrame#topbar, QFrame#menubar {
    background: #f3f6fb;
    border-bottom: 1px solid #d7dfeb;
}
QLabel#title {
    font-size: 13px;
    font-weight: 700;
    color: #23395d;
}
QLabel#secondary {
    color: #607086;
    background: transparent;
}
QPushButton {
    background: #2e6ff2;
    color: white;
    border: none;
    border-radius: 4px;
    padding: 1px 6px;
    font-weight: 600;
    min-height: 18px;
    max-height: 18px;
    font-size: 11px;
}
QPushButton:hover {
    background: #255fd0;
}
QPushButton:disabled {
    background: #d6dde8;
    color: #8a96a8;
}
QPushButton:checked, QPushButton#primary {
    background: #2e6ff2;
    color: white;
}
QPushButton#primary:disabled,
QPushButton#success:disabled,
QPushButton#danger:disabled,
QPushButton#warning:disabled,
QPushButton#segmentButton:disabled {
    background: #d6dde8;
    color: #8a96a8;
    border: 1px solid #c5cfdd;
}
QPushButton#success {
    background: #ffffff;
    color: #24563a;
    border: 1px solid #8ec09a;
}
QPushButton#success:hover {
    background: #edf8ef;
}
QPushButton#danger {
    background: #ffffff;
    color: #9c2b2b;
    border: 1px solid #d38a8a;
}
QPushButton#danger:hover {
    background: #fff3f2;
}
QPushButton#warning {
    background: #ffffff;
    color: #7a5a12;
    border: 1px solid #d8b96a;
}
QPushButton#warning:hover {
    background: #fff9e8;
}
QPushButton#menuButton {
    background: transparent;
    color: #45566f;
    border: none;
    border-bottom: 2px solid transparent;
    border-radius: 0;
    padding: 0 8px;
    min-height: 24px;
    max-height: 24px;
    height: 24px;
    font-weight: 600;
}
QPushButton#menuButton:hover {
    background: #f6f9fd;
    color: #24364f;
}
QPushButton#menuButton:checked {
    background: #ffffff;
    color: #23395d;
    border-bottom: 2px solid #2e6ff2;
}
QPushButton[large="true"] {
    min-height: 24px;
    max-height: 24px;
    padding: 2px 10px;
    font-size: 12px;
}
QPushButton#segmentButton {
    background: #eef3fb;
    color: #40536d;
    border: 1px solid #cfd9e8;
    border-radius: 4px;
    min-width: 34px;
    min-height: 20px;
    max-height: 20px;
    padding: 0 6px;
}
QPushButton#segmentButton:checked {
    background: #2e6ff2;
    color: #ffffff;
    border: 1px solid #2e6ff2;
}
QPushButton#segmentButton[large="true"] {
    min-height: 24px;
    max-height: 24px;
    padding: 2px 10px;
    font-size: 12px;
}
QSpinBox[large="true"], QDoubleSpinBox[large="true"] {
    min-height: 24px;
    max-height: 24px;
    padding: 2px 8px;
    font-size: 12px;
}
QFrame#panel {
    background: #fbfcfe;
    border: 1px solid #d7dfeb;
    border-radius: 6px;
}
QFrame#panelHeader {
    background: #fbfcfe;
    border: none;
    border-bottom: 1px solid #e5ebf4;
}
QFrame#panelHeaderAccent {
    background: #2b6ea5;
    border: none;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
}
QLabel#panelTitle {
    font-size: 12px;
    font-weight: 700;
    color: #314864;
    background: transparent;
}
QLabel#panelTitleAccent {
    font-size: 12px;
    font-weight: 700;
    color: #ffffff;
    background: transparent;
}
QTableWidget, QTextEdit, QPlainTextEdit, QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {
    background: #ffffff;
    border: 1px solid #d7dfeb;
    border-radius: 4px;
    padding: 1px 5px;
}
QSpinBox, QDoubleSpinBox, QComboBox {
    min-height: 20px;
    max-height: 20px;
}
QLineEdit {
    min-height: 20px;
    max-height: 20px;
}
QTextEdit, QPlainTextEdit {
    background: #fcfdff;
}
QHeaderView::section {
    background: #f4f7fd;
    color: #48607f;
    border: none;
    border-right: 1px solid #dce4f1;
    border-bottom: 1px solid #dce4f1;
    padding: 3px 4px;
    font-weight: 600;
}
QTableWidget {
    gridline-color: #e4ebf5;
    selection-background-color: #dce9ff;
    alternate-background-color: #f9fbff;
}
QTableWidget::item {
    padding: 2px 4px;
}
QTabWidget::pane {
    border: 1px solid #d7dfeb;
    border-radius: 6px;
    background: #fbfcfe;
    top: -1px;
}
QTabBar::tab {
    background: #f6f8fc;
    color: #54657d;
    border: 1px solid #d7dfeb;
    border-bottom: none;
    padding: 3px 10px;
    min-height: 28px;
    max-height: 28px;
    margin-right: 2px;
    border-top-left-radius: 5px;
    border-top-right-radius: 5px;
}
QTabBar::tab:selected {
    background: #ffffff;
    color: #23395d;
    font-weight: 600;
}
QTabBar::tab:hover:!selected {
    background: #fafcff;
    color: #314864;
}
QScrollArea {
    background: transparent;
    border: none;
}
QSplitter::handle {
    background: #d7dfeb;
}
QSplitter::handle:horizontal {
    width: 6px;
}
QSplitter::handle:hover {
    background: #90add0;
}
QScrollBar:vertical, QScrollBar:horizontal {
    background: #edf2f8;
    border: none;
}
QLabel#tagSuccess {
    background: #edf8ef;
    border: 1px solid #8ec09a;
    border-radius: 5px;
    color: #24563a;
    padding: 1px 7px;
}
QLabel#tagInfo {
    background: #f6f8fc;
    border: 1px solid #d7dfeb;
    border-radius: 5px;
    color: #607086;
    padding: 1px 7px;
}
QLabel#tagDanger {
    background: #fff3f2;
    border: 1px solid #d38a8a;
    border-radius: 5px;
    color: #9c2b2b;
    padding: 1px 7px;
}
QLabel#imageViewport, QFrame#cameraCanvas {
    background: #000000;
    color: #999999;
    border: 1px solid #d7dfeb;
    border-radius: 5px;
}
QFrame#topbarCard {
    background: #fbfcfe;
    border: 1px solid #d7dfeb;
    border-radius: 6px;
}
QLabel#stepLabel {
    background: #f6f8fc;
    border: 1px solid #d7dfeb;
    border-radius: 5px;
    color: #54657d;
    padding: 4px 8px;
}
QLabel#stepActive {
    background: #dce9ff;
    border: 1px solid #90add0;
    border-radius: 5px;
    color: #23395d;
    padding: 4px 8px;
    font-weight: 700;
}
QLabel#stepDone {
    background: #edf8ef;
    border: 1px solid #8ec09a;
    border-radius: 5px;
    color: #24563a;
    padding: 4px 8px;
}
QLabel#warningText {
    color: #7a5a12;
    font-weight: 600;
}
QLabel#railFieldLabel, QLabel#railStripTitle {
    color: #314864;
    font-size: 12px;
    font-weight: 700;
    background: transparent;
}
QLabel#railNotice {
    background: #fff9e8;
    border: 1px solid #d8b96a;
    border-radius: 5px;
    color: #7a5a12;
    padding: 5px 8px;
    font-weight: 600;
}
QFrame#railDivider {
    background: #d7dfeb;
    max-width: 1px;
    min-width: 1px;
}
QTextEdit#railResultText {
    background: #ffffff;
    border: 1px solid #d7dfeb;
    border-radius: 5px;
    padding: 6px;
    color: #20324b;
    font-family: "Consolas", "Microsoft YaHei UI", "Segoe UI", Arial;
}
QLabel#metricTitle {
    color: #48607f;
    font-size: 13px;
    font-weight: 600;
    background: transparent;
}
QLabel#resultValue {
    font-weight: 600;
    color: #20324b;
    font-size: 14px;
    background: transparent;
}
QLabel#deviceTitle {
    font-size: 13px;
    font-weight: 700;
    color: #20324b;
    background: transparent;
}
QFrame#stageItem, QFrame#deviceCard {
    background: #fbfcfe;
    border: 1px solid #d5ddeb;
    border-radius: 6px;
}
QFrame#stageItemActive {
    background: #f7fbff;
    border: 1px solid #90add0;
    border-radius: 6px;
}
QStatusBar {
    background: #ffffff;
    color: #51627d;
    border-top: 1px solid #d7dfeb;
}
"""
