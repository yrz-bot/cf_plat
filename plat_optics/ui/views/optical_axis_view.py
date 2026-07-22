import json
import math
import time
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np

from PySide2.QtCore import QSize, QThread, QRectF, Qt, QTimer, Signal
from PySide2.QtGui import QBrush, QColor, QImage, QPainter, QPen, QPixmap
from PySide2.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QSplitter,
    QStyle,
    QDoubleSpinBox,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from plat_optics.domain.models import OpticalAxisResult
from plat_optics.domain.optical_results import calculate_optical_difference
from plat_optics.hardware.camera_mvs import MvsNoDataError
from plat_optics.ui.widgets.common import ButtonBusyIndicator, Panel, ThreadRunner, pixmap_from_cv


CAMERA_LOST_GRACE_SECONDS = 2.0
CAMERA_LOST_MIN_FAILURES = 3
FINE_TUNE_LIMIT = 100000


class CameraCanvas(QFrame):
    """Single camera canvas matching the legacy opticalAxis.html workflow."""

    zoomChanged = Signal(bool)
    roiChanged = Signal(object)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("cameraCanvas")
        self.setMinimumSize(320, 180)
        policy = QSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)
        self.setMouseTracking(True)
        self._pixmap = QPixmap()
        self._placeholder = "相机已关闭"
        self._enabled = False
        self._zoom_mode = False
        self._roi_mode = False
        self._view_rect = None
        self._roi_rect = None
        self._selecting = False
        self._selection_start = None
        self._selection_end = None
        self.draw_cross = True
        self.draw_centroid = False
        self.centroid = None
        self.optical_center = None

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        viewport_w = max(1, int(width) - 4)
        return max(180, int(round(viewport_w / self._source_ratio())) + 4)

    def sizeHint(self) -> QSize:
        width = 960
        return QSize(width, self.heightForWidth(width))

    def set_camera_enabled(self, enabled: bool) -> None:
        self._enabled = enabled
        self._placeholder = "无信号" if enabled else "相机已关闭"
        self.update()

    def set_zoom_mode(self, enabled: bool) -> None:
        self._zoom_mode = enabled
        if enabled:
            self._roi_mode = False
        self._refresh_cursor()
        if not enabled:
            self._selecting = False
        self.update()

    def set_roi_mode(self, enabled: bool) -> None:
        self._roi_mode = enabled
        if enabled:
            self._zoom_mode = False
        self._refresh_cursor()
        if not enabled:
            self._selecting = False
        self.update()

    def clear_roi(self) -> None:
        self._roi_rect = None
        self.set_roi_mode(False)
        self.roiChanged.emit(None)
        self.update()

    def set_roi(self, roi) -> None:
        self._roi_rect = roi
        self.update()

    def reset_zoom(self) -> None:
        self._view_rect = None
        self.set_zoom_mode(False)
        self.zoomChanged.emit(False)
        self.update()

    def has_zoom(self) -> bool:
        return self._view_rect is not None

    def has_roi(self) -> bool:
        return self._roi_rect is not None

    def set_frame(self, pixmap: QPixmap, centroid=None, optical_center=None) -> None:
        self._pixmap = pixmap
        self.centroid = centroid
        self.optical_center = optical_center
        if not pixmap.isNull() and self._view_rect is None:
            self._view_rect = None
        self.updateGeometry()
        self.update()

    def current_pixmap(self) -> QPixmap:
        return self._pixmap

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        viewport = self._viewport_rect()
        painter.fillRect(viewport, QColor("#000000"))
        if self._pixmap.isNull() or not self._enabled:
            painter.setPen(QColor("#999999"))
            painter.drawText(viewport, Qt.AlignCenter, self._placeholder)
            return

        source = QRectF(0, 0, self._pixmap.width(), self._pixmap.height())
        if self._view_rect is not None:
            source = QRectF(*self._view_rect)
        target = self._target_rect(source.width(), source.height())
        painter.setClipRect(viewport)
        painter.drawPixmap(target, self._pixmap, source)

        if self.draw_cross:
            cx, cy = self._mapped_point(self.optical_center, source, target)
            painter.setPen(QPen(QColor("#00ff00"), 1))
            painter.drawLine(target.left(), cy, target.right(), cy)
            painter.drawLine(cx, target.top(), cx, target.bottom())

        if self.draw_centroid and self.centroid and self.centroid[0] > 0 and self.centroid[1] > 0:
            point = self._mapped_point(self.centroid, source, target, allow_outside=False)
            if point is not None:
                x, y = point
                painter.setBrush(QBrush(QColor("#f5222d")))
                painter.setPen(Qt.NoPen)
                painter.drawEllipse(QRectF(x - 5, y - 5, 10, 10))

        roi = self._mapped_image_rect(self._roi_rect, source, target)
        if roi is not None:
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor("#67c23a"), 2))
            painter.drawRect(roi)

        if self._selecting and self._selection_start and self._selection_end:
            color = QColor("#67c23a") if self._roi_mode else QColor("#e6a23c")
            painter.setPen(QPen(color, 2, Qt.DashLine))
            selection = self._selection_rect().intersected(viewport)
            if selection.width() > 0 and selection.height() > 0:
                painter.drawRect(selection)

    def mousePressEvent(self, event) -> None:
        if not (self._zoom_mode or self._roi_mode) or not self._enabled or self._pixmap.isNull():
            return
        self._selecting = True
        self._selection_start = event.pos()
        self._selection_end = event.pos()
        self.update()

    def mouseMoveEvent(self, event) -> None:
        if not self._selecting:
            return
        self._selection_end = event.pos()
        self.update()

    def mouseReleaseEvent(self, event) -> None:
        if not self._selecting:
            return
        self._selection_end = event.pos()
        self._selecting = False
        selection = self._selection_rect()
        min_size = 3 if self._roi_mode else 10
        if selection.width() < min_size or selection.height() < min_size:
            self.update()
            return
        mapped = self._map_widget_rect_to_image(selection, keep_view_aspect=self._zoom_mode)
        if mapped is not None and self._zoom_mode:
            self._view_rect = mapped
            self.set_zoom_mode(False)
            self.zoomChanged.emit(True)
        elif mapped is not None and self._roi_mode:
            self._roi_rect = tuple(int(round(value)) for value in mapped)
            self.set_roi_mode(False)
            self.roiChanged.emit(self._roi_rect)
        self.update()

    def _refresh_cursor(self) -> None:
        self.setCursor(Qt.CrossCursor if self._zoom_mode or self._roi_mode else Qt.ArrowCursor)

    def _selection_rect(self):
        x1, y1 = self._selection_start.x(), self._selection_start.y()
        x2, y2 = self._selection_end.x(), self._selection_end.y()
        return QRectF(min(x1, x2), min(y1, y2), abs(x2 - x1), abs(y2 - y1))

    def _viewport_rect(self) -> QRectF:
        # Keep image drawing inside the styled frame border on every DPI scale.
        margin = max(2.0, float(self.frameWidth()) + 1.0)
        return QRectF(self.contentsRect()).adjusted(margin, margin, -margin, -margin)

    def _target_rect(self, source_w: float, source_h: float) -> QRectF:
        viewport = self._viewport_rect()
        if source_w <= 0 or source_h <= 0:
            return viewport
        scale = min(viewport.width() / source_w, viewport.height() / source_h)
        w = min(viewport.width(), source_w * scale)
        h = min(viewport.height(), source_h * scale)
        return QRectF(
            viewport.x() + (viewport.width() - w) / 2.0,
            viewport.y() + (viewport.height() - h) / 2.0,
            w,
            h,
        )

    def _source_ratio(self) -> float:
        source_w = 16.0
        source_h = 9.0
        if not self._pixmap.isNull():
            source_w = float(self._pixmap.width())
            source_h = float(self._pixmap.height())
        if self._view_rect is not None:
            source_w = float(self._view_rect[2])
            source_h = float(self._view_rect[3])
        return max(0.01, source_w / max(1.0, source_h))

    def _display_source_and_target(self):
        if self._pixmap.isNull():
            return None, None
        source = QRectF(0, 0, self._pixmap.width(), self._pixmap.height())
        if self._view_rect is not None:
            source = QRectF(*self._view_rect)
        return source, self._target_rect(source.width(), source.height())

    def _map_widget_rect_to_image(self, widget_rect, keep_view_aspect: bool = False):
        source, target = self._display_source_and_target()
        if source is None:
            return None
        clipped = widget_rect.intersected(target)
        if clipped.width() <= 0 or clipped.height() <= 0:
            return None
        sx = source.width() / target.width()
        sy = source.height() / target.height()
        x = source.x() + (clipped.x() - target.x()) * sx
        y = source.y() + (clipped.y() - target.y()) * sy
        w = clipped.width() * sx
        h = clipped.height() * sy
        if keep_view_aspect:
            canvas_ratio = target.width() / max(1.0, target.height())
            select_ratio = w / max(1.0, h)
            if select_ratio > canvas_ratio:
                target_h = w / canvas_ratio
                y -= (target_h - h) / 2
                h = target_h
            else:
                target_w = h * canvas_ratio
                x -= (target_w - w) / 2
                w = target_w
        x = max(0.0, min(x, self._pixmap.width() - 1.0))
        y = max(0.0, min(y, self._pixmap.height() - 1.0))
        w = max(1.0, min(w, self._pixmap.width() - x))
        h = max(1.0, min(h, self._pixmap.height() - y))
        return (x, y, w, h)

    def _mapped_image_rect(self, image_rect, source, target):
        if image_rect is None:
            return None
        image = QRectF(*image_rect)
        clipped = image.intersected(source)
        if clipped.width() <= 0 or clipped.height() <= 0:
            return None
        x = target.x() + (clipped.x() - source.x()) * target.width() / source.width()
        y = target.y() + (clipped.y() - source.y()) * target.height() / source.height()
        w = clipped.width() * target.width() / source.width()
        h = clipped.height() * target.height() / source.height()
        return QRectF(x, y, w, h)

    def _mapped_point(self, point, source, target, allow_outside=True):
        if point is None:
            point = (source.x() + source.width() / 2, source.y() + source.height() / 2)
        px, py = point
        x = target.x() + (px - source.x()) * target.width() / source.width()
        y = target.y() + (py - source.y()) * target.height() / source.height()
        if not allow_outside and (x < target.left() or x > target.right() or y < target.top() or y > target.bottom()):
            return None
        return x, y


class LiveCaptureThread(QThread):
    frameReady = Signal(object)
    captureFailed = Signal(object)

    def __init__(self, capture_func, fps: int = 30, parent=None) -> None:
        super().__init__(parent)
        self.capture_func = capture_func
        self.frame_interval = 1.0 / float(fps)
        self._running = True

    def stop(self) -> None:
        self._running = False

    def run(self) -> None:
        while self._running:
            started = time.time()
            try:
                frame = self.capture_func()
                if frame is not None and self._running:
                    self.frameReady.emit(frame)
            except Exception as exc:
                if self._running:
                    self.captureFailed.emit(exc)
            elapsed = time.time() - started
            delay = max(0.001, self.frame_interval - elapsed)
            time.sleep(delay)


class AxisParamDialog(QDialog):
    def __init__(self, title: str, centroid, defaults, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.pixel = QDoubleSpinBox()
        self.pixel.setRange(0.1, 1000.0)
        self.pixel.setDecimals(3)
        self.pixel.setSingleStep(0.1)
        self.pixel.setValue(float(defaults.get("pixel_size", 3.45)))
        self.focal = QDoubleSpinBox()
        self.focal.setRange(1.0, 100000.0)
        self.focal.setDecimals(3)
        self.focal.setSingleStep(1.0)
        self.focal.setValue(float(defaults.get("focal_length", 50.0)))
        cx, cy = centroid if centroid else (None, None)
        form.addRow("像元大小 (μm)", self.pixel)
        form.addRow("焦距 (mm)", self.focal)
        form.addRow("当前质心", QLabel("X: {}, Y: {}".format(self._fmt(cx), self._fmt(cy))))
        layout.addLayout(form)
        note = QLabel("点击确定后，将使用当前相机画面的质心坐标作为\n{}光轴 的偏移计算依据。".format("基准" if "基准" in title else "测试"))
        note.setObjectName("secondary")
        layout.addWidget(note)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def values(self):
        return self.pixel.value(), self.focal.value()

    @staticmethod
    def _fmt(value):
        return "未检测" if value is None else "{:.2f}".format(value)


class CameraSettingsDialog(QDialog):
    def __init__(self, configs, current_id: int, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("相机设置")
        self.resize(760, 560)
        self.configs = [dict(item) for item in configs]
        layout = QVBoxLayout(self)
        self.tabs = QComboBox()
        for cfg in self.configs:
            self.tabs.addItem(cfg.get("name") or "相机 {}".format(cfg.get("id")), cfg.get("id"))
        index = max(0, self.tabs.findData(current_id))
        self.tabs.setCurrentIndex(index)
        self.form_host = QWidget()
        self.form = QFormLayout(self.form_host)
        layout.addWidget(self.tabs)
        layout.addWidget(self.form_host, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.widgets = {}
        self.tabs.currentIndexChanged.connect(self._load_current)
        self._load_current()

    def _load_current(self) -> None:
        while self.form.rowCount():
            self.form.removeRow(0)
        self.widgets = {}
        cfg = self._current_config()
        fields = [
            ("name", "相机名称", "text"),
            ("serial_number", "序列号", "text"),
            ("mac_address", "MAC地址", "text"),
            ("exposureTime", "曝光", "int"),
            ("adaptiveFrameRate", "自适应帧率", "bool"),
            ("frameRate", "帧率", "double"),
            ("gain", "增益", "double"),
            ("threshold", "阈值", "int"),
            ("medianKernelSize", "中值滤波", "int"),
            ("sdiChannel", "通道", "int"),
            ("brightness", "亮度", "int"),
            ("contrast", "对比度", "int"),
            ("saturation", "饱和度", "int"),
            ("hue", "色调", "int"),
            ("width", "图像宽度", "int"),
            ("height", "图像高度", "int"),
            ("offsetX", "水平偏移", "int"),
            ("offsetY", "垂直偏移", "int"),
            ("opticalAxisCenterX", "光轴中心X", "double"),
            ("opticalAxisCenterY", "光轴中心Y", "double"),
        ]
        for key, label, kind in fields:
            if key in ("serial_number", "mac_address") and cfg.get("type") != "mvcamera":
                continue
            if key == "sdiChannel" and cfg.get("type") != "sdi":
                continue
            if key in ("brightness", "contrast", "saturation", "hue") and cfg.get("type") != "sdi":
                continue
            if key in (
                "exposureTime",
                "adaptiveFrameRate",
                "frameRate",
                "gain",
                "width",
                "height",
                "offsetX",
                "offsetY",
            ) and cfg.get("type") != "mvcamera":
                continue
            widget = self._make_widget(kind, cfg.get(key))
            self._apply_widget_range(key, widget)
            self.widgets[key] = widget
            self.form.addRow(label, widget)
        clear_btn = QPushButton("清除(使用默认)")
        clear_btn.clicked.connect(self._clear_optical_center)
        self.form.addRow("光轴中心", clear_btn)

    def _make_widget(self, kind: str, value):
        if kind == "text":
            return QLineEdit(str(value or ""))
        if kind == "double":
            box = QDoubleSpinBox()
            box.setRange(-1.0, 1000000.0)
            box.setDecimals(3)
            box.setValue(float(value if value is not None else -1))
            return box
        if kind == "bool":
            box = QCheckBox()
            box.setChecked(bool(value))
            return box
        box = QSpinBox()
        box.setRange(-128, 1000000)
        box.setValue(int(value if value is not None else 0))
        return box

    def _apply_widget_range(self, key: str, widget) -> None:
        if not isinstance(widget, (QSpinBox, QDoubleSpinBox)):
            return
        ranges = {
            "threshold": (0, 255),
            "medianKernelSize": (0, 31),
            "sdiChannel": (0, 63),
            "brightness": (0, 255),
            "contrast": (0, 255),
            "saturation": (0, 255),
            "hue": (-128, 127),
        }
        if key in ranges:
            widget.setRange(*ranges[key])

    def _clear_optical_center(self) -> None:
        for key in ("opticalAxisCenterX", "opticalAxisCenterY"):
            widget = self.widgets.get(key)
            if widget:
                widget.setValue(-1)

    def _current_config(self):
        current_id = self.tabs.currentData()
        for cfg in self.configs:
            if cfg.get("id") == current_id:
                return cfg
        return self.configs[0]

    def accept(self) -> None:
        cfg = self._current_config()
        for key, widget in self.widgets.items():
            if isinstance(widget, QLineEdit):
                cfg[key] = widget.text().strip()
            elif isinstance(widget, QCheckBox):
                cfg[key] = widget.isChecked()
            else:
                cfg[key] = widget.value()
        super().accept()


class StepBar(QFrame):
    def __init__(self, steps, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("topbarCard")
        self.steps = steps
        self.labels = []
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 4, 10, 4)
        layout.setSpacing(6)
        for idx, item in enumerate(steps):
            label = QLabel(item["title"])
            label.setAlignment(Qt.AlignCenter)
            label.setObjectName("stepLabel")
            self.labels.append(label)
            layout.addWidget(label, 1)
            if idx != len(steps) - 1:
                arrow = QLabel(">")
                arrow.setObjectName("secondary")
                layout.addWidget(arrow)
        self.set_step(0)

    def set_step(self, current: int) -> None:
        for idx, label in enumerate(self.labels):
            state = "stepActive" if idx == current else "stepDone" if idx < current else "stepLabel"
            label.setObjectName(state)
            label.style().unpolish(label)
            label.style().polish(label)


class OpticalAxisView(QWidget):
    def __init__(self, container, operator: str, log_callback, parent=None) -> None:
        super().__init__(parent)
        self.container = container
        self.operator = operator
        self.log = log_callback
        self.runner = ThreadRunner()
        self.steps = [
            {"key": "prepare", "title": "测试说明"},
            {"key": "coarse", "title": "粗调对准"},
            {"key": "fine", "title": "基准光轴"},
            {"key": "verify", "title": "测试光轴"},
            {"key": "result", "title": "测试结果"},
        ]
        self.current_step = 0
        self.camera_configs = self._load_camera_configs()
        self.current_image = None
        self.current_display_image = None
        self.current_image_path = ""
        self.current_centroid = None
        self.current_binary = None
        self.current_roi = None
        self.current_roi_image_size = None
        self.current_record_id = None
        self.base_data = None
        self.test_data = None
        self.test_remark = ""
        self.last_saved_result = None
        self.camera_connected = False
        self.capture_busy = False
        self.capture_thread = None
        self.capture_failure_count = 0
        self.last_capture_error_time = 0.0
        self.last_live_frame_time = 0.0
        self._centroid_warning_message = ""
        self._slider_callback_timers = []
        self.target_buttons_layout = None
        self.camera_timer = QTimer(self)
        self.camera_timer.setInterval(33)
        self.camera_timer.timeout.connect(self._poll_camera_frame)
        self._build_ui()
        self._refresh_all()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(4, 4, 4, 4)
        root.setSpacing(4)

        top = QFrame()
        top.setObjectName("topbarCard")
        top_layout = QHBoxLayout(top)
        top_layout.setContentsMargins(10, 4, 10, 4)
        self.step_bar = StepBar(self.steps)
        self.step_info = QLabel()
        self.step_info.setObjectName("secondary")
        self.prev_button = QPushButton("上一步")
        self.prev_button.clicked.connect(self.prev_step)
        self.next_button = QPushButton("下一步")
        self.next_button.setObjectName("primary")
        self.next_button.clicked.connect(self.next_step)
        top_layout.addWidget(self.step_bar, 1)
        top_layout.addWidget(self.step_info)
        top_layout.addWidget(self.prev_button)
        top_layout.addWidget(self.next_button)
        root.addWidget(top)

        self.content_splitter = QSplitter(Qt.Horizontal)
        self.content_splitter.setChildrenCollapsible(False)
        root.addWidget(self.content_splitter, 1)

        left_column = QWidget()
        left_column.setMinimumWidth(760)
        left_layout = QVBoxLayout(left_column)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(4)
        self.camera_panel = self._build_camera_panel()
        self.side_panel = self._build_side_panel()
        self.info_panel = self._build_info_panel()
        self.side_panel.setMinimumWidth(520)
        left_layout.addWidget(self.camera_panel, 1)
        left_layout.addWidget(self.info_panel)
        self.content_splitter.addWidget(left_column)
        self.content_splitter.addWidget(self.side_panel)
        self.content_splitter.setStretchFactor(0, 6)
        self.content_splitter.setStretchFactor(1, 5)
        self.content_splitter.setSizes([960, 800])

    def _build_camera_panel(self) -> Panel:
        panel = Panel("相机显示区")
        header = QHBoxLayout()
        header.setSpacing(6)
        header2 = QHBoxLayout()
        header2.setSpacing(6)
        self.zoom_button = QPushButton("框选放大")
        self.zoom_button.clicked.connect(self.toggle_zoom_mode)
        self.reset_zoom_button = QPushButton("复位全图")
        self.reset_zoom_button.clicked.connect(self.reset_zoom)
        self.zoom_status = QLabel("局部放大中")
        self.zoom_status.setObjectName("warningText")
        self.roi_button = QPushButton("选择ROI")
        self.roi_button.clicked.connect(self.toggle_roi_mode)
        self.clear_roi_button = QPushButton("清除ROI")
        self.clear_roi_button.clicked.connect(self.clear_roi)
        self.roi_status = QLabel("ROI生效")
        self.roi_status.setObjectName("warningText")
        self.camera_combo = QComboBox()
        for cfg in self.camera_configs:
            self.camera_combo.addItem(cfg.get("name") or "相机 {}".format(cfg.get("id")), cfg.get("id"))
        self.camera_combo.currentIndexChanged.connect(self._camera_changed)
        self.upload_button = QPushButton("上传图片")
        self.upload_button.setObjectName("primary")
        self.upload_button.clicked.connect(self.upload_image)
        self.draw_centroid_box = QCheckBox("绘制质心")
        self.draw_centroid_box.stateChanged.connect(self._display_flags_changed)
        self.draw_cross_box = QCheckBox("绘制十字")
        self.draw_cross_box.setChecked(True)
        self.draw_cross_box.stateChanged.connect(self._display_flags_changed)
        self.show_original_box = QCheckBox("显示原图")
        self.show_original_box.setChecked(True)
        self.show_original_box.stateChanged.connect(self._display_mode_changed)
        self.settings_button = QPushButton("相机设置")
        self.settings_button.clicked.connect(self.open_camera_settings)
        self.refresh_params_button = QPushButton("读取硬件参数")
        self.refresh_params_button.clicked.connect(self.refresh_hardware_params)
        self.save_feature_button = QPushButton("保存相机参数")
        self.save_feature_button.clicked.connect(self.save_mvs_feature_file)
        self.load_feature_button = QPushButton("加载相机参数")
        self.load_feature_button.clicked.connect(self.load_mvs_feature_file)
        self.camera_switch = QPushButton("开")
        self.camera_switch.setCheckable(True)
        self.camera_switch.clicked.connect(self.toggle_camera)
        self.camera_focus_horizontal_btn = QPushButton("相机水平到位")
        self.camera_focus_horizontal_btn.setObjectName("primary")
        self.camera_focus_horizontal_btn.clicked.connect(self.set_camera_horizontal)
        self.camera_focus_vertical_btn = QPushButton("相机竖直到位")
        self.camera_focus_vertical_btn.setObjectName("primary")
        self.camera_focus_vertical_btn.clicked.connect(self.set_camera_vertical)
        self.centroid_warning_label = QLabel("")
        self.centroid_warning_label.setObjectName("warningText")
        self.centroid_warning_label.setVisible(False)
        self.camera_combo.setMinimumWidth(130)
        for widget in [
            self.camera_combo,
            self.upload_button,
            self.settings_button,
            self.refresh_params_button,
            self.camera_switch,
            self.camera_focus_horizontal_btn,
            self.camera_focus_vertical_btn,
        ]:
            header.addWidget(widget)
        header.addWidget(self.centroid_warning_label, 1)
        header.addStretch()
        for widget in [
            self.zoom_button,
            self.reset_zoom_button,
            self.zoom_status,
            self.roi_button,
            self.clear_roi_button,
            self.roi_status,
            self.save_feature_button,
            self.load_feature_button,
            self.draw_centroid_box,
            self.draw_cross_box,
            self.show_original_box,
        ]:
            header2.addWidget(widget)
        header2.addStretch()
        panel.body_layout.addLayout(header)
        panel.body_layout.addLayout(header2)

        self.canvas = CameraCanvas()
        self.canvas.zoomChanged.connect(lambda _has_zoom: self._refresh_zoom_status())
        self.canvas.roiChanged.connect(self._roi_changed)
        panel.body_layout.addWidget(self.canvas, 1)

        self.threshold_slider, self.threshold_spin = self._slider_pair(0, 255, 128, self.update_camera_param)
        self.median_slider, self.median_spin = self._slider_pair(0, 31, 0, self.update_camera_param)
        panel.body_layout.addLayout(self._slider_row("二值化阈值:", self.threshold_slider, self.threshold_spin))
        panel.body_layout.addLayout(self._slider_row("中值滤波:", self.median_slider, self.median_spin))
        self.live_params_label = QLabel("当前硬件参数：未读取")
        self.live_params_label.setObjectName("secondary")
        self.live_params_label.setWordWrap(True)
        panel.body_layout.addWidget(self.live_params_label)
        return panel

    def _build_side_panel(self) -> Panel:
        panel = Panel("人机交互区")
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        content = QWidget()
        self.side_layout = QVBoxLayout(content)
        self.side_layout.setContentsMargins(0, 0, 0, 0)
        self.side_layout.setSpacing(8)
        self.stage_frames = []
        self._add_stage_coarse()
        self._add_stage_axis()
        self._add_stage_result()
        self.side_layout.addStretch()
        scroll.setWidget(content)
        panel.body_layout.addWidget(scroll, 1)
        return panel

    def _add_stage_coarse(self) -> None:
        frame, body = self._stage_frame("粗调对准", "对应步骤：粗调对准")

        laser_position_row = QHBoxLayout()
        laser_position_row.setSpacing(8)
        laser_position_row.addStretch()
        btn_h = QPushButton("指示激光水平到位")
        btn_h.setObjectName("primary")
        btn_h.clicked.connect(self.set_laser_horizontal)
        btn_r = QPushButton("指示激光旋转到位")
        btn_r.setObjectName("primary")
        btn_r.clicked.connect(self.set_laser_rotation)
        laser_position_row.addWidget(btn_h)
        laser_position_row.addWidget(btn_r)
        laser_position_row.addStretch()
        body.addLayout(laser_position_row)

        row = QHBoxLayout()
        row.addWidget(QLabel("指示激光器控制："))
        self.laser_button = QPushButton("已关闭")
        self.laser_button.clicked.connect(self.toggle_laser)
        row.addWidget(self.laser_button)
        self.laser_slider, self.laser_spin = self._slider_pair(0, 100, 15, self.update_laser_power, defer_callback=True)
        row.addWidget(self.laser_slider, 1)
        row.addWidget(self.laser_spin)
        body.addLayout(row)
        high_power_row = QHBoxLayout()
        high_power_row.addStretch()
        high_power_h = QPushButton("大功率激光水平到位")
        high_power_h.setObjectName("primary")
        high_power_h.clicked.connect(self.set_high_power_laser_horizontal)
        high_power_v = QPushButton("大功率激光垂直到位")
        high_power_v.setObjectName("primary")
        high_power_v.clicked.connect(self.set_high_power_laser_vertical)
        high_power_row.addWidget(high_power_h)
        high_power_row.addWidget(high_power_v)
        high_power_row.addStretch()
        body.addLayout(high_power_row)
        self.side_layout.addWidget(frame)

    def _add_stage_axis(self) -> None:
        target_h = QPushButton("靶标水平到位")
        target_h.setObjectName("primary")
        target_h.clicked.connect(self.set_target_horizontal)
        frame, body = self._stage_frame("基准/测试光轴", "对应步骤：基准光轴、测试光轴", desc_actions=[target_h])
        row1 = QHBoxLayout()
        row1.addWidget(QLabel("可见光源控制："))
        self.visible_button = QPushButton("已关闭")
        self.visible_button.clicked.connect(self.toggle_visible_light)
        row1.addWidget(self.visible_button)
        self.visible_slider, self.visible_spin = self._slider_pair(0, 100, 15, self.update_visible_light_power, defer_callback=True)
        row1.addWidget(self.visible_slider, 1)
        row1.addWidget(self.visible_spin)
        body.addLayout(row1)

        row2 = QHBoxLayout()
        row2.addWidget(QLabel("红外黑体控制："))
        self.blackbody_button = QPushButton("已关闭")
        self.blackbody_button.clicked.connect(self.toggle_blackbody)
        row2.addWidget(self.blackbody_button)
        self.blackbody_slider, self.blackbody_spin = self._slider_pair(0, 100, 15, self.update_blackbody_temperature, defer_callback=True)
        row2.addWidget(self.blackbody_slider, 1)
        row2.addWidget(self.blackbody_spin)
        body.addLayout(row2)

        self.target_buttons_layout = QHBoxLayout()
        body.addLayout(self.target_buttons_layout)
        self._reload_target_buttons()

        body.addWidget(QLabel("靶标位置微调："))
        fine_grid = QGridLayout()
        fine_grid.setHorizontalSpacing(12)
        fine_grid.setVerticalSpacing(6)

        def fine_control(label: str, slot):
            host = QWidget()
            row = QHBoxLayout(host)
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(6)
            row.addWidget(QLabel(label))
            spin = QSpinBox()
            spin.setRange(-FINE_TUNE_LIMIT, FINE_TUNE_LIMIT)
            spin.setSingleStep(100)
            row.addWidget(spin, 1)
            button = QPushButton("微调")
            button.clicked.connect(slot)
            row.addWidget(button)
            return host, spin

        horizontal_control, self.fine_move = fine_control("水平移动：", self.nudge_horizontal)
        vertical_control, self.fine_vertical = fine_control("竖直移动：", self.nudge_vertical)
        rotate_control, self.fine_rotate = fine_control("靶轮旋转：", self.nudge_rotation)
        for col, control in enumerate((horizontal_control, vertical_control, rotate_control)):
            fine_grid.addWidget(control, 0, col)
            fine_grid.setColumnStretch(col, 1)

        horizontal_zero_btn = QPushButton("水平归零")
        horizontal_zero_btn.setObjectName("primary")
        horizontal_zero_btn.clicked.connect(self.set_target_horizontal_zero)
        fine_grid.addWidget(horizontal_zero_btn, 1, 0)
        vertical_zero_btn = QPushButton("竖直归零")
        vertical_zero_btn.setObjectName("primary")
        vertical_zero_btn.clicked.connect(self.set_camera_vertical_zero)
        fine_grid.addWidget(vertical_zero_btn, 1, 1)
        rotation_zero_btn = QPushButton("旋转归零")
        rotation_zero_btn.setObjectName("primary")
        rotation_zero_btn.clicked.connect(self.set_target_rotation_zero)
        fine_grid.addWidget(rotation_zero_btn, 1, 2)
        body.addLayout(fine_grid)

        position_row = QHBoxLayout()
        position_row.setSpacing(8)
        position_row.addWidget(QLabel("三轴电机绝对位置："))
        self.motor_horizontal_position_label = QLabel("水平绝对位置：--")
        self.motor_vertical_position_label = QLabel("竖直绝对位置：--")
        self.motor_rotation_position_label = QLabel("旋转绝对位置：--")
        for label in (
            self.motor_horizontal_position_label,
            self.motor_vertical_position_label,
            self.motor_rotation_position_label,
        ):
            label.setObjectName("tagInfo")
            position_row.addWidget(label)
        position_row.addStretch()
        self.motor_position_refresh_button = QPushButton()
        self.motor_position_refresh_button.setIcon(self.style().standardIcon(QStyle.SP_BrowserReload))
        self.motor_position_refresh_button.setToolTip("刷新三轴电机绝对位置")
        self.motor_position_refresh_button.setObjectName("primary")
        self.motor_position_refresh_button.setFixedWidth(30)
        self.motor_position_refresh_button.clicked.connect(self.refresh_motor_absolute_positions)
        position_row.addWidget(self.motor_position_refresh_button)
        body.addLayout(position_row)
        self.side_layout.addWidget(frame)

    def _add_stage_result(self) -> None:
        frame, body = self._stage_frame("测试结果", "对应步骤：测试结果", result=True)
        self.base_param_label = QLabel()
        self.base_offset_label = QLabel()
        self.test_param_label = QLabel()
        self.test_offset_label = QLabel()
        self.total_offset_label = QLabel()
        self.remark = QTextEdit()
        self.remark.setMaximumHeight(56)
        self.remark.setPlaceholderText("请输入测试备注信息（可选）")
        save_remark = QPushButton("保存备注")
        save_remark.setObjectName("primary")
        save_remark.clicked.connect(self.save_remark)
        for label in (self.base_param_label, self.base_offset_label, self.test_param_label, self.test_offset_label, self.total_offset_label):
            body.addWidget(label)
        remark_row = QHBoxLayout()
        remark_row.addWidget(QLabel("测试备注："))
        remark_row.addWidget(self.remark, 1)
        remark_row.addWidget(save_remark)
        body.addLayout(remark_row)
        self.side_layout.addWidget(frame)

    def _build_info_panel(self) -> Panel:
        panel = Panel("图像信息显示区")
        row = QHBoxLayout()
        self.width_label = QLabel("宽度(px)：-")
        self.height_label = QLabel("高度(px)：-")
        self.cx_label = QLabel("质心 X(px)：-")
        self.cy_label = QLabel("质心 Y(px)：-")
        for label in (self.width_label, self.height_label, self.cx_label, self.cy_label):
            row.addWidget(label, 1)
        panel.body_layout.addLayout(row)
        coord_note = QLabel("质心坐标采用 0 基像素中心坐标；例如 2x2 全白图质心为 (0.5, 0.5)。")
        coord_note.setObjectName("secondary")
        coord_note.setWordWrap(True)
        panel.body_layout.addWidget(coord_note)
        return panel

    def _stage_frame(self, title: str, desc: str, result: bool = False, desc_actions=None):
        frame = QFrame()
        frame.setObjectName("stageItem")
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)
        title_label = QLabel("<b>{}</b>".format(title))
        desc_label = QLabel(desc)
        desc_label.setObjectName("secondary")
        layout.addWidget(title_label)
        if desc_actions:
            desc_row = QHBoxLayout()
            desc_row.setContentsMargins(0, 0, 0, 0)
            desc_row.setSpacing(8)
            desc_row.addWidget(desc_label)
            desc_row.addStretch()
            for action in desc_actions:
                desc_row.addWidget(action)
            desc_row.addStretch()
            layout.addLayout(desc_row)
        else:
            layout.addWidget(desc_label)
        self.stage_frames.append(frame)
        return frame, layout

    def _slider_pair(self, minimum, maximum, value, callback, *, defer_callback: bool = False, callback_delay_ms: int = 250):
        slider = QSlider(Qt.Horizontal)
        slider.setRange(minimum, maximum)
        slider.setValue(value)
        spin = QSpinBox()
        spin.setRange(minimum, maximum)
        spin.setValue(value)
        slider.valueChanged.connect(spin.setValue)
        spin.valueChanged.connect(slider.setValue)
        if defer_callback:
            timer = QTimer(self)
            timer.setSingleShot(True)
            self._slider_callback_timers.append(timer)
            dragging = {"active": False}
            last_callback_value = {"value": value}

            def invoke_if_changed():
                timer.stop()
                current = slider.value()
                if current == last_callback_value["value"]:
                    return
                last_callback_value["value"] = current
                callback()

            def schedule_callback(_value=None):
                if dragging["active"]:
                    return
                timer.start(callback_delay_ms)

            def begin_drag():
                dragging["active"] = True
                timer.stop()

            def finish_drag():
                dragging["active"] = False
                invoke_if_changed()

            slider.valueChanged.connect(schedule_callback)
            slider.sliderPressed.connect(begin_drag)
            slider.sliderReleased.connect(finish_drag)
            timer.timeout.connect(invoke_if_changed)
        else:
            slider.valueChanged.connect(callback)
        return slider, spin

    def _slider_row(self, title, slider, spin):
        row = QHBoxLayout()
        label = QLabel(title)
        label.setMinimumWidth(80)
        row.addWidget(label)
        row.addWidget(slider, 1)
        row.addWidget(spin)
        return row

    def reload_motion_positions_config(self) -> None:
        if self.target_buttons_layout is not None:
            self._reload_target_buttons()

    def _reload_target_buttons(self) -> None:
        layout = self.target_buttons_layout
        if layout is None:
            return
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        layout.addWidget(QLabel("靶标选择："))
        for index, item in enumerate(self._target_positions()):
            label = str(item.get("label") or "靶标 {}".format(index + 1))
            btn = QPushButton(label)
            btn.setObjectName("primary")
            btn.clicked.connect(lambda _checked=False, i=index: self.set_target_index(i))
            layout.addWidget(btn)
        layout.addStretch()

    def _motion_positions(self):
        return self.container.config_service.motion_positions_config()

    def _target_positions(self):
        return list(self._motion_positions().get("target", {}).get("targets", []))

    def _configured_position(self, section: str, field: str) -> int:
        try:
            return int(self._motion_positions()[section][field])
        except Exception as exc:
            raise ValueError("运动位置配置缺少或无效: {}.{}".format(section, field)) from exc

    def _send_configured_position(self, section: str, field: str, command: str, success_message: str) -> None:
        try:
            position = self._configured_position(section, field)
        except ValueError as exc:
            QMessageBox.warning(self, "提示", str(exc))
            return
        self._send_cmd("three_axis_motor", command, {"pos": position}, success_message)

    def _load_camera_configs(self):
        cfg = self.container.config_service.camera_config()
        cameras = cfg.get("cameras")
        if isinstance(cameras, list) and cameras:
            return self._normalize_camera_configs(cameras)
        return [
            {"id": 1, "name": "靶面相机", "type": "mvcamera", "mvsRole": "target_surface", "serial_number": "", "mac_address": "", "exposureTime": 5000, "adaptiveFrameRate": True, "frameRate": 30, "gain": 0, "width": 1920, "height": 1200, "offsetX": 0, "offsetY": 0, "threshold": 128, "medianKernelSize": 0, "opticalAxisCenterX": -1, "opticalAxisCenterY": -1},
            {"id": 2, "name": "焦面相机", "type": "mvcamera", "mvsRole": "focal_plane", "serial_number": "", "mac_address": "", "exposureTime": 5000, "adaptiveFrameRate": True, "frameRate": 30, "gain": 0, "width": 1920, "height": 1200, "offsetX": 0, "offsetY": 0, "threshold": 128, "medianKernelSize": 0, "opticalAxisCenterX": -1, "opticalAxisCenterY": -1},
            {"id": 3, "name": "SDI采集", "type": "sdi", "sdiChannel": 0, "threshold": 128, "medianKernelSize": 0, "brightness": 136, "contrast": 146, "saturation": 136, "hue": 0, "opticalAxisCenterX": -1, "opticalAxisCenterY": -1},
            {"id": 4, "name": "虚拟相机", "type": "virtual", "threshold": 128, "medianKernelSize": 0, "opticalAxisCenterX": -1, "opticalAxisCenterY": -1},
        ]

    def _normalize_camera_configs(self, cameras):
        normalized = []
        for item in cameras:
            cfg = dict(item)
            if cfg.get("type") == "mvcamera":
                cfg.setdefault("adaptiveFrameRate", True)
                if int(cfg.get("id", 0)) == 1:
                    cfg["name"] = "靶面相机"
                    cfg["mvsRole"] = "target_surface"
                elif int(cfg.get("id", 0)) == 2:
                    cfg["name"] = "焦面相机"
                    cfg["mvsRole"] = "focal_plane"
                for key in (
                    "ip",
                    "device_index",
                    "user_defined_name",
                    "gamma",
                    "blackLevel",
                    "reverseX",
                    "reverseY",
                    "triggerMode",
                    "triggerSource",
                    "exposureAuto",
                    "gainAuto",
                ):
                    cfg.pop(key, None)
            normalized.append(cfg)
        return normalized

    def reload_camera_config(self) -> None:
        current = self.camera_combo.currentData()
        self.camera_configs = self._load_camera_configs()
        self.camera_combo.blockSignals(True)
        self.camera_combo.clear()
        for cfg in self.camera_configs:
            self.camera_combo.addItem(cfg.get("name") or "相机 {}".format(cfg.get("id")), cfg.get("id"))
        index = self.camera_combo.findData(current)
        self.camera_combo.setCurrentIndex(max(0, index))
        self.camera_combo.blockSignals(False)
        self._sync_slider_settings()
        self._refresh_camera_toolbar()

    def _camera_config(self, camera_id=None):
        camera_id = camera_id or self.camera_combo.currentData()
        for cfg in self.camera_configs:
            if int(cfg.get("id", 0)) == int(camera_id):
                return cfg
        return self.camera_configs[0]

    def _camera_type(self):
        return self._camera_config().get("type", "mvcamera")

    def _is_focal_plane_camera(self) -> bool:
        cfg = self._camera_config()
        name = str(cfg.get("name") or self.camera_combo.currentText() or "")
        return cfg.get("mvsRole") == "focal_plane" or "焦面" in name

    def _camera_changed(self) -> None:
        if self.camera_connected:
            self.disconnect_camera()
            QTimer.singleShot(250, self.connect_camera)
        self.current_roi = None
        self.current_roi_image_size = None
        self.canvas.set_roi(None)
        self._sync_slider_settings()
        self._refresh_camera_toolbar()
        self._refresh_roi_status()

    def toggle_camera(self) -> None:
        if self.camera_switch.isChecked():
            self.connect_camera()
        else:
            self.disconnect_camera()

    def connect_camera(self) -> None:
        cam_type = self._camera_type()
        if cam_type == "virtual":
            self.camera_connected = True
            self.camera_switch.setChecked(True)
            self.camera_switch.setText("关")
            self.canvas.set_camera_enabled(True)
            self.log("虚拟相机已就绪，请上传图像文件")
            self._refresh_camera_toolbar()
            return
        self.camera_switch.setEnabled(False)
        cfg = dict(self._camera_config())
        self.runner.run(lambda: self._connect_camera_worker(cam_type, cfg), self._camera_connected, self._camera_failed)

    def _resolve_mvs_device_index(self, cfg) -> int:
        selector_values = (
            cfg.get("serial_number", ""),
            cfg.get("mac_address", ""),
        )
        if any(str(value or "").strip() for value in selector_values):
            return 0
        camera_name = cfg.get("name") or "当前 MVS 相机"
        raise RuntimeError("{} 未配置序列号或 MAC 地址，请在相机设置中填写后再连接".format(camera_name))

    def _connect_camera_worker(self, cam_type: str, cfg):
        if cam_type == "sdi":
            sdi_cfg = self.container.config_service.camera_config().get("sdi_camera", {})
            camera = self.container.sdi_camera
            camera.initialize()
            camera.open_channel(
                channel=int(cfg.get("sdiChannel", sdi_cfg.get("channel", 0))),
                video_index=int(sdi_cfg.get("video_index", 0)),
                resolution_index=int(sdi_cfg.get("resolution_index", 0)),
            )
            self._apply_sdi_config(cfg)
            camera.start_preview(channel=int(cfg.get("sdiChannel", sdi_cfg.get("channel", 0))), window_handle=None)
            return "SDI采集已连接"
        index = self._resolve_mvs_device_index(cfg)
        self.container.mvs_camera.open(
            index=index,
            serial_number=cfg.get("serial_number", ""),
            mac_address=cfg.get("mac_address", ""),
        )
        warnings = self._apply_mvs_config(cfg, strict=False)
        if warnings:
            return "相机已连接，部分参数未应用：{}".format("；".join(warnings[:3]))
        return "相机已连接，已应用默认配置"

    def _camera_connected(self, message: str) -> None:
        self.camera_connected = True
        self._reset_capture_health()
        self.camera_switch.setEnabled(True)
        self.camera_switch.setChecked(True)
        self.camera_switch.setText("关")
        self.canvas.set_camera_enabled(True)
        self._start_capture_thread()
        self.log(message)
        QTimer.singleShot(0, lambda: self.refresh_hardware_params(silent=True))
        self._refresh_camera_toolbar()

    def _camera_failed(self, message: str) -> None:
        self.camera_connected = False
        self._reset_capture_health()
        self.camera_switch.setEnabled(True)
        self.camera_switch.setChecked(False)
        self.camera_switch.setText("开")
        self.canvas.set_camera_enabled(False)
        self.log("相机连接失败：{}".format(message))
        self._refresh_camera_toolbar()

    def disconnect_camera(self) -> None:
        self.camera_timer.stop()
        self._stop_capture_thread()
        cam_type = self._camera_type()
        try:
            self._close_camera_adapter(cam_type)
        except Exception as exc:
            self.log("相机断开释放资源失败：{}".format(exc))
        self.camera_connected = False
        self.capture_busy = False
        self._reset_capture_health()
        self.camera_switch.setChecked(False)
        self.camera_switch.setText("开")
        self.canvas.set_camera_enabled(False)
        self.log("相机已断开")
        self._refresh_camera_toolbar()

    def _poll_camera_frame(self) -> None:
        if not self.camera_connected or self.capture_busy or self._camera_type() == "virtual":
            return
        self.capture_busy = True
        cam_type = self._camera_type()
        cfg = dict(self._camera_config())
        self.runner.run(lambda: self._capture_frame_worker(cam_type, cfg), self._live_frame_ready, self._live_frame_failed)

    def _start_capture_thread(self) -> None:
        if not self.camera_connected or self._camera_type() == "virtual":
            return
        self._stop_capture_thread()
        cam_type = self._camera_type()
        cfg = dict(self._camera_config())
        self.capture_thread = LiveCaptureThread(
            lambda: self._capture_frame_worker(cam_type, cfg),
            fps=self._capture_thread_fps(cam_type, cfg),
            parent=self,
        )
        self.capture_thread.frameReady.connect(self._live_frame_ready)
        self.capture_thread.captureFailed.connect(self._live_frame_failed)
        self.capture_thread.start()

    def _stop_capture_thread(self) -> None:
        thread = self.capture_thread
        self.capture_thread = None
        if thread is None:
            return
        thread.stop()
        thread.wait(1500)

    def _capture_frame_worker(self, cam_type, cfg):
        if cam_type == "sdi":
            channel = int(cfg.get("sdiChannel", 0))
            frame = None
            deadline = time.time() + 0.033
            while time.time() < deadline:
                item = self.container.sdi_camera.get_latest_frame(channel=channel)
                if item is not None:
                    frame = item.data
                    break
                time.sleep(0.001)
            if frame is None:
                raise RuntimeError("SDI 未收到视频帧")
            data = np.asarray(frame)
            if data.ndim == 3 and data.shape[2] == 3:
                data = cv2.cvtColor(data, cv2.COLOR_RGB2BGR)
            return data
        return self.container.mvs_camera.read_frame(timeout_ms=self._mvs_frame_timeout_ms(cfg))

    def _capture_thread_fps(self, cam_type: str, cfg) -> int:
        if cam_type != "mvcamera":
            return 30
        return max(1, min(30, int(round(self._mvs_expected_fps(cfg)))))

    def _mvs_frame_timeout_ms(self, cfg) -> int:
        frame_interval_ms = 1000.0 / self._mvs_expected_fps(cfg)
        exposure_ms = self._config_float(cfg, "exposureTime", 0.0) / 1000.0
        return int(min(1000, max(100, frame_interval_ms * 2.0, exposure_ms * 1.5)))

    def _mvs_expected_fps(self, cfg) -> float:
        fps = 0.0
        if self._config_bool(cfg, "adaptiveFrameRate", True):
            fps = self._config_float(cfg, "resultingFrameRate", 0.0)
        if fps <= 0.0:
            fps = self._config_float(cfg, "frameRate", 30.0)
        exposure_us = self._config_float(cfg, "exposureTime", 0.0)
        if exposure_us > 0:
            fps = min(fps, 1000000.0 / exposure_us)
        return max(1.0, fps)

    def _config_float(self, cfg, key: str, default: float) -> float:
        try:
            return float(cfg.get(key, default))
        except (TypeError, ValueError):
            return default

    def _config_bool(self, cfg, key: str, default: bool) -> bool:
        value = cfg.get(key, default)
        if isinstance(value, str):
            return value.strip().lower() in ("1", "true", "yes", "on", "是", "开")
        return bool(value)

    def _live_frame_ready(self, frame) -> None:
        self.capture_busy = False
        self.capture_failure_count = 0
        self.last_live_frame_time = time.time()
        self._set_current_image(np.asarray(frame), save_path=None)

    def _live_frame_failed(self, error) -> None:
        self.capture_busy = False
        if not self.camera_connected:
            return
        message = str(error)
        self.capture_failure_count += 1
        now = time.time()
        if self._is_transient_no_data(error, message):
            if self._camera_lost_after_failure(now):
                self._handle_camera_lost("相机连续未收到图像帧：{}".format(message))
            return
        if now - self.last_capture_error_time >= 1.0:
            self.last_capture_error_time = now
            self.log("相机取帧失败：{}".format(message))
        if self._camera_lost_after_failure(now):
            self._handle_camera_lost(message)

    def _is_transient_no_data(self, error, message: str) -> bool:
        return isinstance(error, MvsNoDataError) or "0x80000007" in message.lower()

    def _reset_capture_health(self) -> None:
        self.capture_failure_count = 0
        self.last_capture_error_time = 0.0
        self.last_live_frame_time = time.time()

    def _camera_lost_after_failure(self, now: float) -> bool:
        if self.capture_failure_count < CAMERA_LOST_MIN_FAILURES:
            return False
        if not self._camera_adapter_is_open():
            return True
        return now - self.last_live_frame_time >= CAMERA_LOST_GRACE_SECONDS

    def _camera_adapter_is_open(self) -> bool:
        cam_type = self._camera_type()
        if cam_type == "sdi":
            cfg = self._camera_config()
            channel = int(cfg.get("sdiChannel", 0))
            return self.container.sdi_camera.is_open(channel)
        if cam_type == "mvcamera":
            return self.container.mvs_camera.is_open()
        return self.camera_connected

    def _handle_camera_lost(self, message: str) -> None:
        if not self.camera_connected:
            return
        self.camera_timer.stop()
        self._stop_capture_thread()
        cam_type = self._camera_type()
        try:
            self._close_camera_adapter(cam_type)
        except Exception as exc:
            self.log("相机异常断开后释放资源失败：{}".format(exc))
        self.camera_connected = False
        self.capture_busy = False
        self._reset_capture_health()
        self.camera_switch.setEnabled(True)
        self.camera_switch.setChecked(False)
        self.camera_switch.setText("开")
        self.canvas.set_camera_enabled(False)
        self.log("相机连接已断开，前端状态已同步为关闭：{}".format(message))
        self._refresh_camera_toolbar()

    def _close_camera_adapter(self, cam_type: str) -> None:
        if cam_type == "sdi":
            self.container.sdi_camera.close()
        elif cam_type == "mvcamera":
            self.container.mvs_camera.close()

    def upload_image(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "上传图片", "", "Images (*.png *.jpg *.jpeg *.bmp)")
        if not path:
            return
        image = self.container.optical_axis_service.load_image(path)
        self.current_image_path = path
        self._set_current_image(image, save_path=path)
        self.camera_connected = True
        self.camera_switch.setChecked(True)
        self.camera_switch.setText("关")
        self.canvas.set_camera_enabled(True)
        self.log("图片上传成功，已计算质心")

    def _set_current_image(self, image, save_path=None) -> None:
        self.current_image = image
        if save_path:
            self.current_image_path = save_path
        image_size = (int(image.shape[1]), int(image.shape[0]))
        if self.current_roi is not None and self.current_roi_image_size not in (None, image_size):
            self.current_roi = None
            self.current_roi_image_size = None
            self.canvas.set_roi(None)
        elif self.current_roi is not None and self.current_roi_image_size is None:
            self.current_roi_image_size = image_size
        threshold = self.threshold_spin.value()
        median = self.median_spin.value()
        try:
            cx, cy, binary = self.container.optical_axis_service.analyze_centroid(image, threshold, median, self.current_roi)
            self.current_centroid = (cx, cy)
            self.current_binary = binary
            self._set_centroid_warning("")
        except Exception as exc:
            self.current_centroid = None
            self.current_binary = None
            self._set_centroid_warning("质心检测失败：{}".format(exc))
        self._update_canvas_image()
        self._refresh_image_info()
        self._refresh_roi_status()

    def _set_centroid_warning(self, message: str) -> None:
        if message == self._centroid_warning_message:
            return
        self._centroid_warning_message = message
        self.centroid_warning_label.setText(message)
        self.centroid_warning_label.setVisible(bool(message))

    def _update_canvas_image(self) -> None:
        if self.current_image is None:
            return
        image = self.current_image if self.show_original_box.isChecked() or self.current_binary is None else self.current_binary
        self.current_display_image = image
        self.canvas.draw_centroid = self.draw_centroid_box.isChecked()
        self.canvas.draw_cross = self.draw_cross_box.isChecked()
        self.canvas.set_roi(self.current_roi)
        self.canvas.set_frame(pixmap_from_cv(image), centroid=self.current_centroid, optical_center=self._optical_center())

    def _optical_center(self):
        if self.current_image is None:
            return None
        cfg = self._camera_config()
        h, w = self.current_image.shape[:2]
        ox = float(cfg.get("opticalAxisCenterX", -1))
        oy = float(cfg.get("opticalAxisCenterY", -1))
        return (ox if ox >= 0 else (w - 1) / 2.0, oy if oy >= 0 else (h - 1) / 2.0)

    def toggle_zoom_mode(self) -> None:
        self.canvas.set_zoom_mode(not self.canvas._zoom_mode)
        self._refresh_zoom_status()
        self._refresh_roi_status()

    def reset_zoom(self) -> None:
        self.canvas.reset_zoom()
        self._refresh_zoom_status()

    def toggle_roi_mode(self) -> None:
        if self.current_image is None:
            QMessageBox.warning(self, "提示", "请先打开相机或上传图片")
            return
        self.canvas.set_roi_mode(not self.canvas._roi_mode)
        self._refresh_roi_status()
        self._refresh_zoom_status()

    def clear_roi(self) -> None:
        self.canvas.clear_roi()

    def _roi_changed(self, roi) -> None:
        self.current_roi = roi
        self.current_roi_image_size = None
        if roi is not None and self.current_image is not None:
            h, w = self.current_image.shape[:2]
            self.current_roi_image_size = (int(w), int(h))
        if self.current_image is not None:
            self._set_current_image(self.current_image, save_path=self.current_image_path)
        else:
            self._refresh_roi_status()
        self.log("ROI已{}".format("清除" if roi is None else "设置"))

    def _display_flags_changed(self) -> None:
        self._update_canvas_image()

    def _display_mode_changed(self) -> None:
        if self.current_image is not None:
            self._update_canvas_image()

    def update_camera_param(self) -> None:
        cfg = self._camera_config()
        cfg["threshold"] = self.threshold_spin.value()
        cfg["medianKernelSize"] = self.median_spin.value()
        if self.current_image is not None:
            self._set_current_image(self.current_image, save_path=self.current_image_path)

    def open_camera_settings(self) -> None:
        dialog = CameraSettingsDialog(self.camera_configs, int(self.camera_combo.currentData()), self)
        if dialog.exec_() != QDialog.Accepted:
            return
        self.camera_configs = dialog.configs
        self._save_camera_configs()
        self._sync_slider_settings()
        self._apply_live_camera_settings()
        self._update_canvas_image()
        self.log("相机配置保存成功")

    def refresh_hardware_params(self, silent: bool = False) -> None:
        cam_type = self._camera_type()
        if cam_type == "virtual":
            cfg = self._camera_config()
            params = {
                "threshold": cfg.get("threshold", 128),
                "medianKernelSize": cfg.get("medianKernelSize", 0),
            }
            self._update_live_params_label(params)
            return
        if not self.camera_connected:
            if not silent:
                QMessageBox.warning(self, "提示", "请先连接相机")
            return
        self._stop_capture_thread()

        def worker():
            if cam_type == "sdi":
                params = self.container.sdi_camera.get_video_parameters()
            else:
                params = self.container.mvs_camera.get_all_params()
                if "frameRateEnabled" in params:
                    params["adaptiveFrameRate"] = not bool(params["frameRateEnabled"])
            params["threshold"] = self.threshold_spin.value()
            params["medianKernelSize"] = self.median_spin.value()
            return params

        def done(params):
            errors = dict(params.get("_errors") or {})
            visible_params = {key: value for key, value in params.items() if not key.startswith("_")}
            self._camera_config().update(visible_params)
            self._save_camera_configs()
            self._sync_slider_settings()
            self._update_live_params_label(visible_params)
            self._start_capture_thread()
            if errors:
                self.log("部分硬件参数不可读：{}".format("；".join("{}={}".format(key, value) for key, value in errors.items())))
            if not silent:
                self.log("已读取当前硬件参数")

        def failed(message):
            self._start_capture_thread()
            self.log("读取硬件参数失败：{}".format(message))

        self.runner.run(worker, done, failed)

    def _update_live_params_label(self, params) -> None:
        preferred = [
            "exposureTime",
            "adaptiveFrameRate",
            "frameRate",
            "resultingFrameRate",
            "gain",
            "width",
            "height",
            "offsetX",
            "offsetY",
            "brightness",
            "contrast",
            "saturation",
            "hue",
            "threshold",
            "medianKernelSize",
        ]
        items = []
        for key in preferred:
            if key in params:
                items.append("{}={}".format(key, params.get(key)))
        self.live_params_label.setText("当前硬件参数：" + ("，".join(items) if items else "无可读参数"))

    def _apply_live_camera_settings(self) -> None:
        cam_type = self._camera_type()
        if not self.camera_connected or cam_type == "virtual":
            return
        cfg = dict(self._camera_config())
        self._stop_capture_thread()

        def worker():
            if cam_type == "sdi":
                self._apply_sdi_config(cfg)
                return []
            else:
                return self._apply_mvs_config(cfg, strict=False)

        def done(warnings):
            self._start_capture_thread()
            if warnings:
                self.log("部分相机参数未应用：{}".format("；".join(warnings[:3])))
            else:
                self.log("相机硬件参数已应用")
            self.refresh_hardware_params(silent=True)

        def failed(message):
            self._start_capture_thread()
            self.log("相机参数应用失败：{}".format(message))

        self.runner.run(worker, done, failed)

    def _apply_mvs_config(self, cfg, strict: bool = True):
        camera = self.container.mvs_camera
        restart_required = any(key in cfg for key in ("width", "height", "offsetX", "offsetY", "frameRate", "adaptiveFrameRate"))
        was_running = camera.running
        warnings = []
        setters = [
            ("width", camera.set_width, int),
            ("height", camera.set_height, int),
            ("offsetX", camera.set_offset_x, int),
            ("offsetY", camera.set_offset_y, int),
            ("exposureTime", camera.set_exposure_time, float),
            ("gain", camera.set_gain, float),
        ]
        if restart_required:
            camera.stop_grabbing()
        try:
            for key, setter, caster in setters:
                if key in cfg and cfg.get(key) not in ("", None):
                    try:
                        setter(caster(cfg.get(key)))
                    except Exception as exc:
                        if strict:
                            raise
                        warnings.append("{}={}: {}".format(key, cfg.get(key), exc))
            try:
                if self._config_bool(cfg, "adaptiveFrameRate", True):
                    camera.set_frame_rate_enabled(False)
                elif cfg.get("frameRate") not in ("", None):
                    camera.set_frame_rate(float(cfg.get("frameRate")))
            except Exception as exc:
                if strict:
                    raise
                warnings.append("frameRate={}: {}".format(cfg.get("frameRate"), exc))
        finally:
            if restart_required and was_running:
                camera.start_grabbing()
        return warnings

    def _apply_sdi_config(self, cfg) -> None:
        camera = self.container.sdi_camera
        channel = int(cfg.get("sdiChannel", self.container.config_service.camera_config().get("sdi_camera", {}).get("channel", 0)))
        camera.set_video_parameters(
            brightness=int(cfg.get("brightness", 136)),
            contrast=int(cfg.get("contrast", 146)),
            saturation=int(cfg.get("saturation", 136)),
            hue=int(cfg.get("hue", 0)),
            channel=channel,
        )

    def software_trigger(self) -> None:
        if self._camera_type() != "mvcamera" or not self.camera_connected:
            QMessageBox.warning(self, "提示", "请先连接 MVS 相机")
            return
        self.runner.run(lambda: self.container.mvs_camera.software_trigger(), lambda _ok: self.log("MVS 软触发已发送"), lambda message: self.log("MVS 软触发失败：{}".format(message)))

    def save_mvs_feature_file(self) -> None:
        if self._camera_type() != "mvcamera" or not self.camera_connected:
            QMessageBox.warning(self, "提示", "请先连接 MVS 相机")
            return
        path, _ = QFileDialog.getSaveFileName(self, "保存相机参数", "", "MVS Feature (*.ini *.cfg);;All Files (*)")
        if not path:
            return
        self.runner.run(lambda: self.container.mvs_camera.save_feature_file(path), lambda _ok: self.log("MVS 相机参数已保存：{}".format(path)), lambda message: self.log("MVS 相机参数保存失败：{}".format(message)))

    def load_mvs_feature_file(self) -> None:
        if self._camera_type() != "mvcamera" or not self.camera_connected:
            QMessageBox.warning(self, "提示", "请先连接 MVS 相机")
            return
        path, _ = QFileDialog.getOpenFileName(self, "加载相机参数", "", "MVS Feature (*.ini *.cfg);;All Files (*)")
        if not path:
            return
        self.runner.run(lambda: self.container.mvs_camera.load_feature_file(path), lambda _ok: self.log("MVS 相机参数已加载：{}".format(path)), lambda message: self.log("MVS 相机参数加载失败：{}".format(message)))

    def _save_camera_configs(self) -> None:
        path = self.container.config_service.camera_config_path
        data = self.container.config_service.camera_config()
        data["cameras"] = self.camera_configs
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        self.container.config_service.reload()

    def next_step(self) -> None:
        if self.current_step == 2:
            self.open_param_dialog("base")
            return
        if self.current_step == 3:
            self.open_param_dialog("test")
            return
        if self.current_step == len(self.steps) - 1:
            self.reset_all_data()
            return
        self.current_step = min(self.current_step + 1, len(self.steps) - 1)
        self._refresh_all()

    def prev_step(self) -> None:
        if self.current_step > 0:
            self.current_step -= 1
            self._refresh_all()

    def open_param_dialog(self, stage: str) -> None:
        if self.current_image is None:
            QMessageBox.warning(self, "提示", "请先打开相机或上传图片")
            return
        defaults = {
            "pixel_size": self.base_data["pixel_size"] if self.base_data else 3.45,
            "focal_length": self.base_data["focal_length"] if self.base_data else 50.0,
        }
        title = "录入基准光轴参数" if stage == "base" else "录入测试光轴参数"
        dialog = AxisParamDialog(title, self.current_centroid, defaults, self)
        if dialog.exec_() != QDialog.Accepted:
            return
        pixel_size, focal_length = dialog.values()
        if self.current_centroid is None:
            confirm = QMessageBox.question(
                self,
                "提示",
                "当前未检测到有效的质心数据，将保留图像并把结果标记为无效，是否继续记录？",
            )
            if confirm != QMessageBox.Yes:
                return
            offset_x, offset_y = None, None
            cx, cy = None, None
        else:
            cx, cy = self.current_centroid
            ox, oy = self._optical_center()
            offset_x = cx - ox
            offset_y = cy - oy
        self._save_axis_stage(stage, cx, cy, offset_x, offset_y, pixel_size, focal_length)
        self.current_step += 1
        self._refresh_all()

    def _save_axis_stage(self, stage, cx, cy, offset_x, offset_y, pixel_size, focal_length) -> None:
        image_path = self._save_current_frame(stage)
        h, w = self.current_image.shape[:2]
        angle_x = self._calc_angle(pixel_size, focal_length, offset_x) if offset_x is not None else None
        angle_y = self._calc_angle(pixel_size, focal_length, offset_y) if offset_y is not None else None
        data = {
            "image_path": image_path,
            "width": w,
            "height": h,
            "centroid_x": cx,
            "centroid_y": cy,
            "pixel_size": pixel_size,
            "focal_length": focal_length,
            "offset_x": offset_x,
            "offset_y": offset_y,
            "angle_x_deg": angle_x,
            "angle_y_deg": angle_y,
            "camera_id": int(self.camera_combo.currentData()),
            "camera_name": self.camera_combo.currentText(),
            "roi": self.current_roi,
        }
        if stage == "base":
            self.base_data = data
            self._persist_base_record()
            self.log("基准光轴数据已记录")
        else:
            self.test_data = data
            self._persist_complete_record()
            self.log("测试光轴数据已记录")

    def _save_current_frame(self, prefix: str) -> str:
        image_dir = self.container.config_service.image_dir()
        image_dir.mkdir(parents=True, exist_ok=True)
        path = image_dir / "{}_{}.png".format(prefix, datetime.now().strftime("%Y%m%d_%H%M%S_%f"))
        source = self.current_display_image if self.current_display_image is not None else self.current_image
        ok, buffer = cv2.imencode(".png", source)
        if not ok:
            raise RuntimeError("当前图像保存失败")
        path.write_bytes(buffer.tobytes())
        return str(path)

    def _build_result(self) -> OpticalAxisResult:
        base = self.base_data or {}
        test = self.test_data or {}
        has_test = bool(test)
        test_pixel = float(test.get("pixel_size", 0.0))
        test_focal = float(test.get("focal_length", 0.0))
        difference = calculate_optical_difference(
            base.get("centroid_x"),
            base.get("centroid_y"),
            test.get("centroid_x") if has_test else None,
            test.get("centroid_y") if has_test else None,
            base.get("angle_x_deg"),
            base.get("angle_y_deg"),
            test.get("angle_x_deg") if has_test else None,
            test.get("angle_y_deg") if has_test else None,
        )
        return OpticalAxisResult(
            base_image_path=base.get("image_path", ""),
            test_image_path=test.get("image_path", ""),
            base_width=int(base.get("width", 0)),
            base_height=int(base.get("height", 0)),
            test_width=int(test.get("width", 0)),
            test_height=int(test.get("height", 0)),
            base_centroid_x=base.get("centroid_x"),
            base_centroid_y=base.get("centroid_y"),
            test_centroid_x=test.get("centroid_x") if has_test else None,
            test_centroid_y=test.get("centroid_y") if has_test else None,
            delta_x_pixels=difference.delta_x_pixels,
            delta_y_pixels=difference.delta_y_pixels,
            distance_pixels=difference.distance_pixels,
            focal_length_mm=float(test.get("focal_length", base.get("focal_length", 0.0))),
            pixel_size_um=float(test.get("pixel_size", base.get("pixel_size", 0.0))),
            angle_x_mrad=difference.angle_x_mrad,
            angle_y_mrad=difference.angle_y_mrad,
            threshold=self.threshold_spin.value(),
            median_kernel_size=self.median_spin.value(),
            base_roi_json=json.dumps(base.get("roi")),
            test_roi_json=json.dumps(test.get("roi")),
            operator=self.operator,
            camera_name=test.get("camera_name") or base.get("camera_name", ""),
            remark=self.remark.toPlainText().strip(),
            base_camera_id=int(base.get("camera_id", 0)),
            base_camera_name=base.get("camera_name", ""),
            test_camera_id=int(test.get("camera_id", 0)),
            test_camera_name=test.get("camera_name", ""),
            base_focal_length=float(base.get("focal_length", 0.0)),
            base_pixel_size=float(base.get("pixel_size", 0.0)),
            base_offset_x=base.get("angle_x_deg"),
            base_offset_y=base.get("angle_y_deg"),
            test_focal_length=test_focal,
            test_pixel_size=test_pixel,
            test_offset_x=test.get("angle_x_deg") if has_test else None,
            test_offset_y=test.get("angle_y_deg") if has_test else None,
        )

    def _persist_base_record(self) -> None:
        if not self.base_data:
            return
        result = self._build_result()
        self.current_record_id = self.container.optical_records.add(result)
        self.last_saved_result = result
        self.log("基准光轴记录已保存：#{}".format(self.current_record_id))

    def _persist_complete_record(self) -> None:
        if not self.base_data or not self.test_data:
            return
        result = self._build_result()
        if self.current_record_id:
            self.container.optical_records.update(self.current_record_id, result)
        else:
            self.current_record_id = self.container.optical_records.add(result)
        self.last_saved_result = result
        self.log("光轴测试记录已更新：#{}".format(self.current_record_id))

    def save_remark(self) -> None:
        self.test_remark = self.remark.toPlainText().strip()
        if not self.current_record_id or not self.last_saved_result:
            QMessageBox.warning(self, "提示", "请先完成基准光轴记录")
            return
        if self.container.optical_records.update_remark(self.current_record_id, self.test_remark):
            self.last_saved_result.remark = self.test_remark
            self.log("备注已保存")

    def reset_all_data(self) -> None:
        if QMessageBox.question(self, "重开测试", "确定要清空数据并重新开始测试吗？") != QMessageBox.Yes:
            return
        self.current_step = 0
        self.base_data = None
        self.test_data = None
        self.current_record_id = None
        self.last_saved_result = None
        self.fine_move.setValue(0)
        self.fine_vertical.setValue(0)
        self.fine_rotate.setValue(0)
        self.remark.clear()
        self._refresh_all()
        self.log("已重置，请开始新一轮测试")

    def closeEvent(self, event) -> None:
        self._stop_capture_thread()
        super().closeEvent(event)

    def set_laser_horizontal(self) -> None:
        self._send_configured_position("indicator_laser", "horizontal_axis_pos", "set_horizontal_axis_pos", "水平到位指令已发送")

    def set_laser_rotation(self) -> None:
        self._send_configured_position("indicator_laser", "rotation_axis_pos", "set_rotation_axis_pos", "指示激光旋转到位指令已发送")

    def set_target_horizontal_zero(self) -> None:
        self._send_cmd("three_axis_motor", "set_horizontal_axis_pos_zero", {}, "靶标水平轴正在归零...")

    def set_target_rotation_zero(self) -> None:
        self._send_cmd("three_axis_motor", "set_rotation_axis_pos_zero", {}, "靶标旋转轴正在归零...")

    def set_target_horizontal(self) -> None:
        self._send_configured_position("target", "horizontal_axis_pos", "set_horizontal_axis_pos", "靶标水平到位指令已发送")

    def set_camera_horizontal(self) -> None:
        self._send_configured_position("camera", "horizontal_axis_pos", "set_horizontal_axis_pos", "相机水平到位指令已发送")

    def set_camera_vertical(self) -> None:
        self._send_configured_position("camera", "vertical_axis_pos", "set_vertical_axis_pos", "相机竖直到位指令已发送")

    def set_high_power_laser_horizontal(self) -> None:
        self._send_configured_position("highPower_laser", "horizontal_axis_pos", "set_horizontal_axis_pos", "大功率激光水平到位指令已发送")

    def set_high_power_laser_vertical(self) -> None:
        self._send_configured_position("highPower_laser", "vertical_axis_pos", "set_vertical_axis_pos", "大功率激光垂直到位指令已发送")

    def set_camera_vertical_zero(self) -> None:
        self._send_cmd("three_axis_motor", "set_vertical_axis_pos_zero", {}, "相机竖直轴正在归零...")

    def set_target_index(self, target_index: int) -> None:
        targets = self._target_positions()
        if target_index < 0 or target_index >= len(targets):
            QMessageBox.warning(self, "提示", "靶标位置配置已变化，请重新保存或重新打开页面")
            return
        item = targets[target_index]
        try:
            target_angle = int(item["rotation_axis_pos"])
        except Exception:
            QMessageBox.warning(self, "提示", "运动位置配置缺少或无效: target.targets[{}].rotation_axis_pos".format(target_index))
            return
        self.set_target(target_angle, str(item.get("label") or "靶标 {}".format(target_index + 1)))

    def set_target(self, target_angle: int, target_label: str = "") -> None:
        label = " [{}]".format(target_label) if target_label else ""
        self._send_cmd(
            "three_axis_motor",
            "set_rotation_axis_pos",
            {"pos": target_angle},
            "正在切换至靶标{} (角度: {})".format(label, target_angle),
        )

    def toggle_laser(self) -> None:
        target_on = self.laser_button.text() == "已关闭"
        power = self.laser_spin.value() if target_on else 0
        self._send_cmd(
            "light_source",
            "set_indicator_laser_power",
            {"power": power},
            "指示激光已打开 (功率: {})".format(power) if target_on else "指示激光已关闭",
            on_success=lambda: self._set_toggle(self.laser_button, target_on),
        )

    def update_laser_power(self) -> None:
        if self.laser_button.text() == "已打开":
            val = self.laser_spin.value()
            self._send_cmd("light_source", "set_indicator_laser_power", {"power": val}, "激光功率已更新为 {}".format(val))

    def toggle_visible_light(self) -> None:
        target_on = self.visible_button.text() == "已关闭"
        light = self.visible_spin.value() if target_on else 0
        self._send_cmd(
            "light_source",
            "set_visible_light_power",
            {"light": light},
            "可见光已打开 (亮度: {})".format(light) if target_on else "可见光已关闭",
            on_success=lambda: self._set_toggle(self.visible_button, target_on),
        )

    def update_visible_light_power(self) -> None:
        if self.visible_button.text() == "已打开":
            val = self.visible_spin.value()
            self._send_cmd("light_source", "set_visible_light_power", {"light": val}, "可见光亮度已更新为 {}".format(val))

    def toggle_blackbody(self) -> None:
        target_on = self.blackbody_button.text() == "已关闭"
        temp = self.blackbody_spin.value() if target_on else 0
        self._send_cmd(
            "light_source",
            "set_blackbody_temperature",
            {"temperature": temp},
            "黑体已打开 (温度: {})".format(temp) if target_on else "黑体已关闭",
            on_success=lambda: self._set_toggle(self.blackbody_button, target_on),
        )

    def update_blackbody_temperature(self) -> None:
        if self.blackbody_button.text() == "已打开":
            val = self.blackbody_spin.value()
            self._send_cmd("light_source", "set_blackbody_temperature", {"temperature": val}, "黑体温度已更新为 {}".format(val))

    def nudge_horizontal(self) -> None:
        val = self.fine_move.value()
        if val == 0:
            QMessageBox.warning(self, "提示", "微调值为0或无效，不发送指令")
            return
        command = "set_horizontal_axis_forword_move" if val > 0 else "set_horizontal_axis_backword_move"
        self._send_cmd("three_axis_motor", command, {"distance": abs(val)}, "水平{}微调 {}".format("正向" if val > 0 else "反向", abs(val)))

    def nudge_vertical(self) -> None:
        val = self.fine_vertical.value()
        if val == 0:
            QMessageBox.warning(self, "提示", "微调值为0或无效，不发送指令")
            return
        command = "set_vertical_axis_forword_move" if val > 0 else "set_vertical_axis_backword_move"
        self._send_cmd("three_axis_motor", command, {"distance": abs(val)}, "竖直{}微调 {}".format("正向" if val > 0 else "反向", abs(val)))

    def nudge_rotation(self) -> None:
        val = self.fine_rotate.value()
        if val == 0:
            QMessageBox.warning(self, "提示", "微调值为0或无效，不发送指令")
            return
        command = "set_rotation_axis_forword_rotate" if val > 0 else "set_rotation_axis_backword_rotate"
        self._send_cmd("three_axis_motor", command, {"angle": abs(val)}, "旋转{}微调 {}".format("正向" if val > 0 else "反向", abs(val)))

    def refresh_motor_absolute_positions(self) -> None:
        sender = self.sender()
        busy = ButtonBusyIndicator(sender, "刷新") if isinstance(sender, QPushButton) else None

        def worker():
            result = self.container.command_service.execute("three_axis_motor", "read_absolute_positions", {})
            self.container.serial_logs.add(result)
            return result

        def done(result):
            if busy:
                busy.stop()
            if result.success:
                positions = (result.parsed or {}).get("positions", {})
                self._set_motor_absolute_positions(positions)
                self.log("已读取三轴电机绝对位置")
            else:
                self.log("读取三轴电机绝对位置失败：{}".format(result.message))
                QMessageBox.warning(self, "三轴电机", result.message)

        def failed(message):
            if busy:
                busy.stop()
            self.log("读取三轴电机绝对位置通信失败：{}".format(message))
            QMessageBox.warning(self, "三轴电机", message)

        self.runner.run(worker, done, failed)

    def _set_motor_absolute_positions(self, positions) -> None:
        horizontal = self._axis_position_text(positions, 1)
        vertical = self._axis_position_text(positions, 2)
        rotation = self._axis_position_text(positions, 3)
        self.motor_horizontal_position_label.setText("水平绝对位置：{}".format(horizontal))
        self.motor_vertical_position_label.setText("竖直绝对位置：{}".format(vertical))
        self.motor_rotation_position_label.setText("旋转绝对位置：{}".format(rotation))

    @staticmethod
    def _axis_position_text(positions, axis: int) -> str:
        value = positions.get(axis)
        if value is None:
            value = positions.get(str(axis))
        return "--" if value is None else str(value)

    def _send_cmd(self, device, command, params, success_message, on_success=None) -> None:
        sender = self.sender()
        busy = ButtonBusyIndicator(sender) if device == "three_axis_motor" and isinstance(sender, QPushButton) else None

        def worker():
            result = self.container.command_service.execute(device, command, params)
            self.container.serial_logs.add(result)
            return result

        def done(result):
            if busy:
                busy.stop()
            if result.success:
                self.log(success_message)
                if on_success:
                    on_success()
            else:
                self.log("指令发送失败：{}".format(result.message))
                if "超时" in result.message or "30秒" in result.message:
                    QMessageBox.warning(self, "三轴电机超时", result.message)

        def failed(message):
            if busy:
                busy.stop()
            self.log("通信失败：{}".format(message))
            if "超时" in message or "30秒" in message:
                QMessageBox.warning(self, "三轴电机超时", message)

        self.runner.run(worker, done, failed)

    def _set_toggle(self, button: QPushButton, enabled: bool) -> None:
        button.setText("已打开" if enabled else "已关闭")
        button.setObjectName("success" if enabled else "")
        button.style().unpolish(button)
        button.style().polish(button)

    def _refresh_all(self) -> None:
        self.step_bar.set_step(self.current_step)
        self.step_info.setText("步骤：{}/{}".format(self.current_step + 1, len(self.steps)))
        self.prev_button.setEnabled(self.current_step > 0)
        self.next_button.setText("新一轮测试" if self.current_step == len(self.steps) - 1 else "下一步")
        self._refresh_stage_active()
        self._refresh_result_labels()
        self._refresh_camera_toolbar()
        self._refresh_image_info()
        self._refresh_zoom_status()
        self._refresh_roi_status()

    def _refresh_stage_active(self) -> None:
        active = 0 if self.current_step <= 1 else 1 if self.current_step in (2, 3) else 2
        for index, frame in enumerate(self.stage_frames):
            frame.setObjectName("stageItemActive" if index == active else "stageItem")
            frame.style().unpolish(frame)
            frame.style().polish(frame)

    def _refresh_result_labels(self) -> None:
        self.base_param_label.setText("基准光轴参数：像元大小：{} μm    焦距：{} mm".format(self._field(self.base_data, "pixel_size"), self._field(self.base_data, "focal_length")))
        self.base_offset_label.setText("基准光轴偏移：像素(px)：X={}, Y={}    角度(°)：X={}, Y={}".format(
            self._field(self.base_data, "offset_x"), self._field(self.base_data, "offset_y"), self._field(self.base_data, "angle_x_deg"), self._field(self.base_data, "angle_y_deg")
        ))
        self.test_param_label.setText("测试光轴参数：像元大小：{} μm    焦距：{} mm".format(self._field(self.test_data, "pixel_size"), self._field(self.test_data, "focal_length")))
        self.test_offset_label.setText("测试光轴偏移：像素(px)：X={}, Y={}    角度(°)：X={}, Y={}".format(
            self._field(self.test_data, "offset_x"), self._field(self.test_data, "offset_y"), self._field(self.test_data, "angle_x_deg"), self._field(self.test_data, "angle_y_deg")
        ))
        self.total_offset_label.setText("光轴偏移角度：X={}°，Y={}°".format(
            self._angle_difference("angle_x_deg"),
            self._angle_difference("angle_y_deg"),
        ))

    def _refresh_image_info(self) -> None:
        if self.current_image is None:
            values = ("-", "-", "-", "-")
        else:
            h, w = self.current_image.shape[:2]
            cx = "-" if self.current_centroid is None else "{:.2f}".format(self.current_centroid[0])
            cy = "-" if self.current_centroid is None else "{:.2f}".format(self.current_centroid[1])
            values = (w, h, cx, cy)
        self.width_label.setText("宽度(px)：{}".format(values[0]))
        self.height_label.setText("高度(px)：{}".format(values[1]))
        self.cx_label.setText("质心 X(px)：{}".format(values[2]))
        self.cy_label.setText("质心 Y(px)：{}".format(values[3]))

    def _refresh_camera_toolbar(self) -> None:
        is_virtual = self._camera_type() == "virtual"
        is_mvs = self._camera_type() == "mvcamera"
        self.upload_button.setVisible(is_virtual)
        self.settings_button.setVisible(not is_virtual)
        self.refresh_params_button.setVisible(not is_virtual)
        self.refresh_params_button.setEnabled(self.camera_connected)
        self.save_feature_button.setVisible(is_mvs)
        self.load_feature_button.setVisible(is_mvs)
        show_focal_position = self._is_focal_plane_camera()
        self.camera_focus_horizontal_btn.setVisible(show_focal_position)
        self.camera_focus_vertical_btn.setVisible(show_focal_position)

    def _refresh_zoom_status(self) -> None:
        self.zoom_status.setVisible(self.canvas.has_zoom())
        self.zoom_button.setObjectName("warning" if self.canvas._zoom_mode else "")
        self.zoom_button.style().unpolish(self.zoom_button)
        self.zoom_button.style().polish(self.zoom_button)

    def _refresh_roi_status(self) -> None:
        has_roi = self.current_roi is not None
        self.roi_status.setVisible(has_roi)
        self.clear_roi_button.setEnabled(has_roi)
        self.roi_button.setObjectName("success" if self.canvas._roi_mode or has_roi else "")
        self.roi_button.style().unpolish(self.roi_button)
        self.roi_button.style().polish(self.roi_button)

    def _sync_slider_settings(self) -> None:
        cfg = self._camera_config()
        self.threshold_slider.setValue(int(cfg.get("threshold", 128)))
        self.median_slider.setValue(int(cfg.get("medianKernelSize", 0)))

    def _field(self, data, key):
        if not data:
            return "-"
        value = data.get(key)
        if value is None:
            return "-"
        if isinstance(value, float):
            return "{:.3f}".format(value)
        return value

    def _angle_difference(self, key):
        if not self.base_data or not self.test_data:
            return "-"
        difference = calculate_optical_difference(
            self.base_data.get("centroid_x"),
            self.base_data.get("centroid_y"),
            self.test_data.get("centroid_x"),
            self.test_data.get("centroid_y"),
            self.base_data.get("angle_x_deg"),
            self.base_data.get("angle_y_deg"),
            self.test_data.get("angle_x_deg"),
            self.test_data.get("angle_y_deg"),
        )
        if not difference.valid:
            return "无效"
        value = getattr(difference, key)
        return "{:.3f}".format(value)

    @staticmethod
    def _calc_angle(pixel_size_um, focal_length_mm, offset_px):
        if pixel_size_um <= 0 or focal_length_mm <= 0:
            return 0.0
        return math.atan(offset_px * (pixel_size_um / 1000.0) / focal_length_mm) * 180.0 / math.pi
