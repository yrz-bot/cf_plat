from pathlib import Path
from datetime import datetime

from PySide2.QtCore import QDateTime, Qt
from PySide2.QtGui import QPixmap
from PySide2.QtWidgets import (
    QAbstractScrollArea,
    QCheckBox,
    QComboBox,
    QDateTimeEdit,
    QDialog,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QHeaderView,
    QSizePolicy,
    QSpinBox,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from plat_optics.domain.optical_results import optical_difference_from_row
from plat_optics.ui.widgets.common import Panel


class OpticalDetailDialog(QDialog):
    def __init__(self, row, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("光轴测试详情")
        self.resize(760, 560)
        layout = QVBoxLayout(self)
        grid = QGridLayout()
        layout.addLayout(grid)
        self._section(grid, 0, "基准光轴", row, "base")
        self._section(grid, 1, "测试光轴", row, "test")
        if row.get("remark"):
            remark = QLabel("备注：{}".format(row.get("remark")))
            remark.setWordWrap(True)
            layout.addWidget(remark)
        close = QPushButton("关闭")
        close.clicked.connect(self.accept)
        layout.addWidget(close, alignment=Qt.AlignRight)

    def _section(self, grid, col, title, row, prefix):
        box = Panel(title)
        centroid_x = row.get("{}_centroid_x".format(prefix))
        centroid_y = row.get("{}_centroid_y".format(prefix))
        centroid_valid = centroid_x is not None and centroid_y is not None
        fields = [
            ("相机", row.get("{}_camera_name".format(prefix)) or row.get("camera_name") or "-"),
            ("图像尺寸", "{} x {}".format(row.get("{}_width".format(prefix)) or "-", row.get("{}_height".format(prefix)) or "-")),
            ("质心坐标", "({}, {})".format(self._fmt(centroid_x, 2), self._fmt(centroid_y, 2))),
        ]
        fields.append(("焦距", "{} mm".format(self._fmt(row.get("{}_focal_length".format(prefix)), 2))))
        fields.append(("像元大小", "{} um".format(self._fmt(row.get("{}_pixel_size".format(prefix)), 2))))
        fields.append((
            "偏移",
            "X: {}°, Y: {}°".format(
                self._fmt(row.get("{}_offset_x".format(prefix)), 4),
                self._fmt(row.get("{}_offset_y".format(prefix)), 4),
            ) if centroid_valid else "无效（质心缺失）",
        ))
        for key, value in fields:
            line = QHBoxLayout()
            label = QLabel("{}:".format(key))
            label.setObjectName("secondary")
            line.addWidget(label)
            line.addWidget(QLabel(str(value)), 1)
            box.body_layout.addLayout(line)
        image_path = row.get("{}_image_path".format(prefix))
        image = QLabel()
        image.setAlignment(Qt.AlignCenter)
        image.setMinimumHeight(180)
        if image_path and Path(image_path).exists():
            pixmap = QPixmap(image_path)
            image.setPixmap(pixmap.scaled(320, 220, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        else:
            image.setText("无图像")
        box.body_layout.addWidget(image)
        grid.addWidget(box, 0, col)

    @staticmethod
    def _fmt(value, decimals):
        if value is None:
            return "-"
        return "{:.{}f}".format(float(value), decimals)


class RecordsView(QWidget):
    SERIAL_SEND_COLUMN = 6
    SERIAL_SEND_MAX_WIDTH = 280
    SERIAL_COLUMN_WIDTHS = [54, 150, 120, 135, 145, 180, SERIAL_SEND_MAX_WIDTH, 260, 70, 70]
    OPTICAL_COLUMN_WIDTHS = [54, 175, 90, 155, 130, 130, 170, 170, 200, 118, 78]

    def __init__(self, container, log_callback, parent=None) -> None:
        super().__init__(parent)
        self.container = container
        self.log = log_callback
        self.serial_rows = []
        self.optical_rows = []
        self.serial_page = 1
        self.optical_page = 1
        self.serial_page_size = 100
        self.optical_page_size = 100
        self.serial_total = 0
        self.optical_total = 0
        self._clamping_serial_send_width = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        self.tabs = QTabWidget()
        self.tabs.addTab(self._serial_tab(), "串口操作日志")
        self.tabs.addTab(self._optical_tab(), "光轴测试记录")
        self.tabs.currentChanged.connect(lambda _index: self.refresh())
        layout.addWidget(self.tabs)
        self.refresh()

    def _time_filter_widgets(self, prefix: str):
        enabled = QCheckBox("时间")
        start = QDateTimeEdit()
        end = QDateTimeEdit()
        start.setCalendarPopup(True)
        end.setCalendarPopup(True)
        start.setDisplayFormat("yyyy-MM-dd HH:mm:ss")
        end.setDisplayFormat("yyyy-MM-dd HH:mm:ss")
        now = QDateTime.currentDateTime()
        start.setDateTime(now.addDays(-7))
        end.setDateTime(now)
        setattr(self, "{}_time_enabled".format(prefix), enabled)
        setattr(self, "{}_start_time".format(prefix), start)
        setattr(self, "{}_end_time".format(prefix), end)
        reset = getattr(self, "_reset_{}_page".format(prefix))
        enabled.stateChanged.connect(lambda _state: reset())
        start.dateTimeChanged.connect(lambda _value: reset())
        end.dateTimeChanged.connect(lambda _value: reset())
        return enabled, start, end

    def _serial_tab(self):
        panel = Panel("串口操作日志 (最多保留1000条)")
        toolbar = QHBoxLayout()
        toolbar.addWidget(QLabel("设备:"))
        self.serial_device_filter = QComboBox()
        self.serial_device_filter.addItem("全部", "")
        for key, endpoint in self.container.config_service.serial_endpoints().items():
            self.serial_device_filter.addItem(endpoint.display_name, key)
        toolbar.addWidget(self.serial_device_filter)
        toolbar.addWidget(QLabel("端点:"))
        self.serial_endpoint_filter = QComboBox()
        self.serial_endpoint_filter.addItem("全部", "")
        toolbar.addWidget(self.serial_endpoint_filter)
        serial_time_enabled, serial_start, serial_end = self._time_filter_widgets("serial")
        toolbar.addWidget(serial_time_enabled)
        toolbar.addWidget(serial_start)
        toolbar.addWidget(QLabel("至"))
        toolbar.addWidget(serial_end)
        refresh = QPushButton("刷新")
        refresh.setObjectName("primary")
        refresh.clicked.connect(self.refresh_serial)
        self.serial_show_hex = QCheckBox("HEX")
        self.serial_show_hex.setChecked(True)
        self.serial_show_hex.stateChanged.connect(self.refresh_serial_table)
        export = QPushButton("导出Excel")
        export.setObjectName("success")
        export.clicked.connect(self.export_serial_excel)
        clear = QPushButton("清空日志")
        clear.setObjectName("danger")
        clear.clicked.connect(self.clear_serial_logs)
        toolbar.addWidget(refresh)
        toolbar.addStretch()
        toolbar.addWidget(QLabel("数据格式:"))
        toolbar.addWidget(self.serial_show_hex)
        toolbar.addWidget(export)
        toolbar.addWidget(clear)
        panel.body_layout.addLayout(toolbar)

        self.serial_table = QTableWidget(0, 10)
        self.serial_table.setHorizontalHeaderLabels(["ID", "时间", "设备", "端点", "指令", "参数", "发送", "返回", "状态", "操作"])
        self._configure_table(self.serial_table)
        self.serial_table.horizontalHeader().sectionResized.connect(self._serial_section_resized)
        panel.body_layout.addWidget(self.serial_table)
        pager = QHBoxLayout()
        self.serial_prev_button = QPushButton("上一页")
        self.serial_next_button = QPushButton("下一页")
        self.serial_page_label = QLabel()
        self.serial_page_size_box = QSpinBox()
        self.serial_page_size_box.setRange(20, 1000)
        self.serial_page_size_box.setValue(self.serial_page_size)
        self.serial_prev_button.clicked.connect(lambda: self._change_serial_page(-1))
        self.serial_next_button.clicked.connect(lambda: self._change_serial_page(1))
        self.serial_page_size_box.valueChanged.connect(self._serial_page_size_changed)
        pager.addStretch()
        pager.addWidget(QLabel("每页"))
        pager.addWidget(self.serial_page_size_box)
        pager.addWidget(self.serial_prev_button)
        pager.addWidget(self.serial_page_label)
        pager.addWidget(self.serial_next_button)
        panel.body_layout.addLayout(pager)
        self.serial_device_filter.currentIndexChanged.connect(lambda _index: self._reset_serial_page(refresh_endpoints=True))
        self.serial_endpoint_filter.currentIndexChanged.connect(lambda _index: self._reset_serial_page())
        return panel

    def _optical_tab(self):
        panel = Panel("光轴一致性测试记录")
        toolbar = QHBoxLayout()
        refresh = QPushButton("刷新")
        refresh.setObjectName("primary")
        refresh.clicked.connect(self.refresh_optical)
        optical_time_enabled, optical_start, optical_end = self._time_filter_widgets("optical")
        export = QPushButton("导出Excel")
        export.setObjectName("success")
        export.clicked.connect(self.export_optical_excel)
        toolbar.addWidget(optical_time_enabled)
        toolbar.addWidget(optical_start)
        toolbar.addWidget(QLabel("至"))
        toolbar.addWidget(optical_end)
        toolbar.addWidget(refresh)
        toolbar.addStretch()
        toolbar.addWidget(export)
        panel.body_layout.addLayout(toolbar)

        self.optical_table = QTableWidget(0, 11)
        self.optical_table.setHorizontalHeaderLabels(["ID", "光轴偏移角度", "测试员", "测试时间", "基准相机", "测试相机", "基准偏移", "测试偏移", "备注", "详情/PDF", "删除"])
        self._configure_table(self.optical_table)
        panel.body_layout.addWidget(self.optical_table)
        pager = QHBoxLayout()
        self.optical_prev_button = QPushButton("上一页")
        self.optical_next_button = QPushButton("下一页")
        self.optical_page_label = QLabel()
        self.optical_page_size_box = QSpinBox()
        self.optical_page_size_box.setRange(20, 1000)
        self.optical_page_size_box.setValue(self.optical_page_size)
        self.optical_prev_button.clicked.connect(lambda: self._change_optical_page(-1))
        self.optical_next_button.clicked.connect(lambda: self._change_optical_page(1))
        self.optical_page_size_box.valueChanged.connect(self._optical_page_size_changed)
        pager.addStretch()
        pager.addWidget(QLabel("每页"))
        pager.addWidget(self.optical_page_size_box)
        pager.addWidget(self.optical_prev_button)
        pager.addWidget(self.optical_page_label)
        pager.addWidget(self.optical_next_button)
        panel.body_layout.addLayout(pager)
        return panel

    def refresh(self) -> None:
        self.refresh_serial()
        self.refresh_optical()

    def reload_serial_config(self) -> None:
        current = self.serial_device_filter.currentData()
        self.serial_device_filter.blockSignals(True)
        self.serial_device_filter.clear()
        self.serial_device_filter.addItem("全部", "")
        for key, endpoint in self.container.config_service.serial_endpoints().items():
            self.serial_device_filter.addItem(endpoint.display_name, key)
        index = self.serial_device_filter.findData(current)
        self.serial_device_filter.setCurrentIndex(max(0, index))
        self.serial_device_filter.blockSignals(False)
        self._reset_serial_page(refresh_endpoints=True)

    def refresh_serial(self) -> None:
        device = self.serial_device_filter.currentData()
        endpoints = self.container.serial_logs.endpoint_labels(device)
        current = self.serial_endpoint_filter.currentData() if hasattr(self, "serial_endpoint_filter") else ""
        self.serial_endpoint_filter.blockSignals(True)
        self.serial_endpoint_filter.clear()
        self.serial_endpoint_filter.addItem("全部", "")
        for endpoint in endpoints:
            self.serial_endpoint_filter.addItem(endpoint, endpoint)
        index = self.serial_endpoint_filter.findData(current)
        self.serial_endpoint_filter.setCurrentIndex(max(0, index))
        self.serial_endpoint_filter.blockSignals(False)
        self.refresh_serial_table()

    def refresh_serial_table(self) -> None:
        device = self.serial_device_filter.currentData()
        endpoint = self.serial_endpoint_filter.currentData()
        start_time, end_time = self._time_bounds("serial")
        self.serial_total = self.container.serial_logs.count(device, endpoint, start_time, end_time)
        self.serial_page = self._bounded_page(self.serial_page, self.serial_page_size, self.serial_total)
        rows = self.container.serial_logs.list(
            device_key=device,
            endpoint=endpoint,
            start_time=start_time,
            end_time=end_time,
            limit=self.serial_page_size,
            offset=(self.serial_page - 1) * self.serial_page_size,
        )
        self.serial_rows = rows
        self.serial_table.setRowCount(len(rows))
        show_hex = self.serial_show_hex.isChecked()
        for r, row in enumerate(rows):
            request = row.get("request_hex") if show_hex else self._hex_to_string(row.get("request_hex"))
            response = row.get("response_hex") if show_hex else self._hex_to_string(row.get("response_hex"))
            values = [
                row.get("id"),
                row.get("timestamp"),
                row.get("device_name"),
                row.get("endpoint"),
                row.get("command_label"),
                row.get("params_json"),
                request,
                response,
                "成功" if row.get("success") else "失败",
            ]
            for c, value in enumerate(values):
                self.serial_table.setItem(r, c, self._table_item(value))
            delete = QPushButton("删除")
            delete.setObjectName("danger")
            delete.clicked.connect(lambda _=False, row_id=row.get("id"): self.delete_serial_log(row_id))
            self.serial_table.setCellWidget(r, 9, delete)
        self._apply_serial_column_widths()
        self._update_serial_pager()

    def refresh_optical(self) -> None:
        self.refresh_optical_table()

    def refresh_optical_table(self) -> None:
        start_time, end_time = self._time_bounds("optical")
        self.optical_total = self.container.optical_records.count(start_time, end_time)
        self.optical_page = self._bounded_page(self.optical_page, self.optical_page_size, self.optical_total)
        rows = self.container.optical_records.list(
            start_time=start_time,
            end_time=end_time,
            limit=self.optical_page_size,
            offset=(self.optical_page - 1) * self.optical_page_size,
        )
        self.optical_rows = rows
        self.optical_table.setRowCount(len(rows))
        for r, row in enumerate(rows):
            test_offset = self._stage_optical_offset(row, "test") if row.get("test_image_path") else "未完成"
            values = [
                row.get("id"),
                self._final_optical_offset(row),
                row.get("operator") or "-",
                row.get("timestamp"),
                self._base_camera_name(row),
                self._test_camera_name(row),
                self._stage_optical_offset(row, "base"),
                test_offset,
                row.get("remark"),
            ]
            for c, value in enumerate(values):
                self.optical_table.setItem(r, c, self._table_item(value))
            actions = QWidget()
            action_layout = QHBoxLayout(actions)
            action_layout.setContentsMargins(0, 0, 0, 0)
            detail = QPushButton("详情")
            pdf = QPushButton("PDF")
            detail.clicked.connect(lambda _=False, item=row: self.view_optical_detail(item))
            pdf.clicked.connect(lambda _=False, item=row: self.export_single_optical_pdf(item))
            action_layout.addWidget(detail)
            action_layout.addWidget(pdf)
            self.optical_table.setCellWidget(r, 9, actions)
            delete = QPushButton("删除")
            delete.setObjectName("danger")
            delete.clicked.connect(lambda _=False, row_id=row.get("id"): self.delete_optical(row_id))
            self.optical_table.setCellWidget(r, 10, delete)
        self._apply_optical_column_widths()
        self._update_optical_pager()

    def _configure_table(self, table: QTableWidget) -> None:
        table.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        table.setSizeAdjustPolicy(QAbstractScrollArea.AdjustIgnored)
        table.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        table.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        table.setWordWrap(False)
        table.setTextElideMode(Qt.ElideRight)
        header = table.horizontalHeader()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(QHeaderView.Interactive)

    def _apply_serial_column_widths(self) -> None:
        for index, width in enumerate(self.SERIAL_COLUMN_WIDTHS):
            self.serial_table.setColumnWidth(index, width)
        self.serial_table.setColumnWidth(self.SERIAL_SEND_COLUMN, self.SERIAL_SEND_MAX_WIDTH)
        self.serial_table.horizontalHeader().setSectionResizeMode(7, QHeaderView.Stretch)

    def _apply_optical_column_widths(self) -> None:
        for index, width in enumerate(self.OPTICAL_COLUMN_WIDTHS):
            self.optical_table.setColumnWidth(index, width)
        self.optical_table.horizontalHeader().setSectionResizeMode(8, QHeaderView.Stretch)

    @staticmethod
    def _final_optical_offset(row) -> str:
        difference = optical_difference_from_row(row)
        if difference.status == "incomplete":
            return "未完成"
        if not difference.valid:
            return "无效"
        return "X: {:.4f}°, Y: {:.4f}°".format(difference.angle_x_deg, difference.angle_y_deg)

    @staticmethod
    def _stage_optical_offset(row, prefix: str) -> str:
        values = (
            row.get("{}_centroid_x".format(prefix)),
            row.get("{}_centroid_y".format(prefix)),
            row.get("{}_offset_x".format(prefix)),
            row.get("{}_offset_y".format(prefix)),
        )
        if any(value is None for value in values):
            return "无效"
        return "X: {:.4f}°, Y: {:.4f}°".format(float(values[2]), float(values[3]))

    @staticmethod
    def _base_camera_name(row) -> str:
        return row.get("base_camera_name") or row.get("camera_name") or "-"

    @staticmethod
    def _test_camera_name(row) -> str:
        if row.get("test_camera_name"):
            return row.get("test_camera_name")
        if row.get("test_image_path"):
            return row.get("camera_name") or "-"
        return "未完成"

    def _serial_section_resized(self, logical_index: int, _old_size: int, new_size: int) -> None:
        if logical_index != self.SERIAL_SEND_COLUMN or self._clamping_serial_send_width:
            return
        if new_size <= self.SERIAL_SEND_MAX_WIDTH:
            return
        self._clamping_serial_send_width = True
        self.serial_table.setColumnWidth(self.SERIAL_SEND_COLUMN, self.SERIAL_SEND_MAX_WIDTH)
        self._clamping_serial_send_width = False

    @staticmethod
    def _table_item(value) -> QTableWidgetItem:
        text = str(value or "")
        item = QTableWidgetItem(text)
        if len(text) > 40:
            item.setToolTip(text)
        return item

    def _row_in_time_range(self, row, prefix: str) -> bool:
        enabled = getattr(self, "{}_time_enabled".format(prefix), None)
        if enabled is None or not enabled.isChecked():
            return True
        value = row.get("timestamp")
        if not value:
            return False
        try:
            timestamp = datetime.fromisoformat(str(value))
        except ValueError:
            return True
        start = self._qt_datetime_to_python(getattr(self, "{}_start_time".format(prefix)).dateTime())
        end = self._qt_datetime_to_python(getattr(self, "{}_end_time".format(prefix)).dateTime())
        return start <= timestamp <= end

    @staticmethod
    def _qt_datetime_to_python(value) -> datetime:
        return datetime.strptime(value.toString("yyyy-MM-dd HH:mm:ss"), "%Y-%m-%d %H:%M:%S")

    def _time_bounds(self, prefix: str):
        enabled = getattr(self, "{}_time_enabled".format(prefix), None)
        if enabled is None or not enabled.isChecked():
            return None, None
        start = self._qt_datetime_to_python(getattr(self, "{}_start_time".format(prefix)).dateTime())
        end = self._qt_datetime_to_python(getattr(self, "{}_end_time".format(prefix)).dateTime())
        return start.isoformat(sep=" ", timespec="seconds"), end.isoformat(sep=" ", timespec="seconds")

    def _serial_filtered_rows(self):
        device = self.serial_device_filter.currentData()
        endpoint = self.serial_endpoint_filter.currentData()
        start_time, end_time = self._time_bounds("serial")
        return self.container.serial_logs.list(device, endpoint, start_time, end_time, limit=None)

    def _optical_filtered_rows(self):
        start_time, end_time = self._time_bounds("optical")
        return self.container.optical_records.list(start_time, end_time, limit=None)

    def _serial_page_rows(self, rows):
        return self._page_rows(rows, "serial")

    def _optical_page_rows(self, rows):
        return self._page_rows(rows, "optical")

    def _page_rows(self, rows, prefix: str):
        page = getattr(self, "{}_page".format(prefix))
        size = getattr(self, "{}_page_size".format(prefix))
        max_page = max(1, (len(rows) + size - 1) // size)
        page = min(page, max_page)
        setattr(self, "{}_page".format(prefix), page)
        start = (page - 1) * size
        return rows[start:start + size]

    def _change_serial_page(self, delta: int) -> None:
        self.serial_page = max(1, self.serial_page + delta)
        self.refresh_serial_table()

    def _change_optical_page(self, delta: int) -> None:
        self.optical_page = max(1, self.optical_page + delta)
        self.refresh_optical_table()

    def _serial_page_size_changed(self, value: int) -> None:
        self.serial_page_size = int(value)
        self.serial_page = 1
        self.refresh_serial_table()

    def _optical_page_size_changed(self, value: int) -> None:
        self.optical_page_size = int(value)
        self.optical_page = 1
        self.refresh_optical_table()

    def _update_serial_pager(self) -> None:
        self._update_pager("serial", self.serial_total)

    def _update_optical_pager(self) -> None:
        self._update_pager("optical", self.optical_total)

    def _update_pager(self, prefix: str, total: int) -> None:
        size = getattr(self, "{}_page_size".format(prefix))
        page = getattr(self, "{}_page".format(prefix))
        max_page = max(1, (int(total) + size - 1) // size)
        page = min(page, max_page)
        setattr(self, "{}_page".format(prefix), page)
        getattr(self, "{}_prev_button".format(prefix)).setEnabled(page > 1)
        getattr(self, "{}_next_button".format(prefix)).setEnabled(page < max_page)
        getattr(self, "{}_page_label".format(prefix)).setText("{}/{} 共{}条".format(page, max_page, int(total)))

    @staticmethod
    def _bounded_page(page: int, size: int, total: int) -> int:
        max_page = max(1, (int(total) + size - 1) // size)
        return min(max(1, int(page)), max_page)

    def _reset_serial_page(self, refresh_endpoints: bool = False) -> None:
        self.serial_page = 1
        if refresh_endpoints:
            self.refresh_serial()
        else:
            self.refresh_serial_table()

    def _reset_optical_page(self) -> None:
        self.optical_page = 1
        self.refresh_optical_table()

    def delete_serial_log(self, log_id) -> None:
        if QMessageBox.question(self, "提示", "确定删除此条日志?") != QMessageBox.Yes:
            return
        self.container.serial_logs.delete(int(log_id))
        self.refresh_serial()
        self.log("串口日志已删除")

    def clear_serial_logs(self) -> None:
        if QMessageBox.question(self, "警告", "确定清空所有串口日志? 此操作不可恢复!") != QMessageBox.Yes:
            return
        count = self.container.serial_logs.clear()
        self.refresh_serial()
        self.log("已清空 {} 条记录".format(count))

    def delete_optical(self, record_id) -> None:
        if QMessageBox.question(self, "警告", "确定删除此条测试记录? 关联的图片也将被删除!") != QMessageBox.Yes:
            return
        self.container.optical_records.delete(int(record_id))
        self.refresh_optical()
        self.log("光轴测试记录已删除")

    def view_optical_detail(self, row) -> None:
        OpticalDetailDialog(row, self).exec_()

    def export_single_optical_pdf(self, row) -> None:
        path = self._save_path(".pdf")
        if path:
            self.container.optical_records.export_pdf(path, [row])
            self.log("光轴记录PDF已导出：{}".format(path))

    def _save_path(self, suffix: str):
        path, _ = QFileDialog.getSaveFileName(self, "导出", "", "*{}".format(suffix))
        if not path:
            return None
        if not path.lower().endswith(suffix):
            path += suffix
        return Path(path)

    def export_serial_excel(self):
        path = self._save_path(".xlsx")
        if path:
            self.container.serial_logs.export_excel(path, self._serial_filtered_rows())
            self.log("串口日志已导出Excel：{}".format(path))

    def export_optical_excel(self):
        path = self._save_path(".xlsx")
        if path:
            self.container.optical_records.export_excel(path, self._optical_filtered_rows())
            self.log("光轴记录已导出Excel：{}".format(path))

    @staticmethod
    def _hex_to_string(hex_str):
        if not hex_str:
            return ""
        try:
            data = bytes.fromhex(hex_str)
        except ValueError:
            return hex_str
        chars = []
        for byte in data:
            chars.append(chr(byte) if 32 <= byte <= 126 or byte >= 128 else ".")
        return "".join(chars)
