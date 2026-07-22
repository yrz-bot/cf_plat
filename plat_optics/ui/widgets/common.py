import numpy as np

from PySide2.QtCore import QObject, QRunnable, Qt, QThreadPool, QTimer, Signal, Slot
from PySide2.QtGui import QImage, QPainter, QPen, QPixmap
from PySide2.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)


class Panel(QFrame):
    def __init__(self, title: str = "", parent=None, title_style: str = "plain") -> None:
        super().__init__(parent)
        self.setObjectName("panel")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        if title:
            header = QFrame()
            accent = title_style == "accent"
            header.setObjectName("panelHeaderAccent" if accent else "panelHeader")
            header.setFixedHeight(28 if accent else 24)
            header_layout = QHBoxLayout(header)
            header_layout.setContentsMargins(8, 2, 8, 2)
            label = QLabel(title)
            label.setObjectName("panelTitleAccent" if accent else "panelTitle")
            header_layout.addWidget(label)
            header_layout.addStretch()
            layout.addWidget(header)
        self.body = QWidget()
        self.body_layout = QVBoxLayout(self.body)
        self.body_layout.setContentsMargins(4, 8, 4, 4)
        self.body_layout.setSpacing(4)
        layout.addWidget(self.body, 1)


class StatusTag(QLabel):
    def __init__(self, text: str, state: str = "info", parent=None) -> None:
        super().__init__(text, parent)
        self.set_state(state)

    def set_state(self, state: str) -> None:
        if state == "success":
            self.setObjectName("tagSuccess")
        elif state == "danger":
            self.setObjectName("tagDanger")
        else:
            self.setObjectName("tagInfo")
        self.style().unpolish(self)
        self.style().polish(self)


class WorkerSignals(QObject):
    finished = Signal(object)
    failed = Signal(str)


class FunctionWorker(QRunnable):
    def __init__(self, fn, *args, **kwargs) -> None:
        super().__init__()
        self.fn = fn
        self.args = args
        self.kwargs = kwargs
        self.signals = WorkerSignals()

    @Slot()
    def run(self) -> None:
        try:
            self.signals.finished.emit(self.fn(*self.args, **self.kwargs))
        except Exception as exc:
            self.signals.failed.emit(str(exc))


class ThreadRunner:
    def __init__(self) -> None:
        self.pool = QThreadPool.globalInstance()

    def run(self, fn, on_success, on_error, *args, **kwargs) -> None:
        worker = FunctionWorker(fn, *args, **kwargs)
        worker.signals.finished.connect(on_success)
        worker.signals.failed.connect(on_error)
        self.pool.start(worker)


class ButtonBusyIndicator:
    def __init__(self, button, text: str = "处理中") -> None:
        self.button = button
        self.text = text
        self.frames = ["|", "/", "-", "\\"]
        self.index = 0
        self.original_text = button.text()
        self.original_enabled = button.isEnabled()
        self.timer = QTimer(button)
        self.timer.timeout.connect(self._tick)
        button.setEnabled(False)
        self._tick()
        self.timer.start(160)

    def _tick(self) -> None:
        frame = self.frames[self.index % len(self.frames)]
        self.index += 1
        self.button.setText("{} {}".format(self.text, frame))

    def stop(self) -> None:
        self.timer.stop()
        self.timer.deleteLater()
        self.button.setText(self.original_text)
        self.button.setEnabled(self.original_enabled)


def pixmap_from_cv(image) -> QPixmap:
    if image is None:
        return QPixmap()
    image = np.asarray(image)
    if image.ndim == 2:
        grayscale = np.ascontiguousarray(image)
        height, width = grayscale.shape
        qimage = QImage(
            grayscale.data,
            width,
            height,
            int(grayscale.strides[0]),
            QImage.Format_Grayscale8,
        ).copy()
        return QPixmap.fromImage(qimage)
    if image.ndim != 3 or image.shape[2] != 3:
        raise ValueError("仅支持灰度或 BGR 三通道图像")
    rgb = np.ascontiguousarray(image[:, :, ::-1])
    height, width, _channels = rgb.shape
    qimage = QImage(rgb.data, width, height, int(rgb.strides[0]), QImage.Format_RGB888).copy()
    return QPixmap.fromImage(qimage)


class ImageViewport(QLabel):
    roiChanged = Signal(tuple)

    def __init__(self, text: str = "未加载图像", parent=None) -> None:
        super().__init__(text, parent)
        self.setObjectName("imageViewport")
        self.setAlignment(Qt.AlignCenter)
        self.setMinimumSize(320, 240)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._pixmap = QPixmap()
        self._roi = None
        self._draw_roi = None
        self._drag_start = None
        self._drag_end = None

    def set_pixmap(self, pixmap: QPixmap) -> None:
        self._pixmap = pixmap
        self._roi = None
        self._draw_roi = None
        self.update()

    def roi(self):
        return self._roi

    def clear_roi(self) -> None:
        self._roi = None
        self._draw_roi = None
        self._drag_start = None
        self._drag_end = None
        self.update()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        if not self._pixmap.isNull():
            scaled = self._pixmap.scaled(self.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
            x = (self.width() - scaled.width()) // 2
            y = (self.height() - scaled.height()) // 2
            painter.drawPixmap(x, y, scaled)
        rect = self._draw_roi
        if self._drag_start is not None and self._drag_end is not None:
            rect = self._rect_from_points(self._drag_start, self._drag_end)
        if rect is not None:
            painter.setPen(QPen(Qt.green, 2))
            painter.drawRect(rect[0], rect[1], rect[2], rect[3])

    def mousePressEvent(self, event) -> None:
        self._drag_start = event.pos()
        self._drag_end = event.pos()
        self.update()

    def mouseMoveEvent(self, event) -> None:
        self._drag_end = event.pos()
        self.update()

    def mouseReleaseEvent(self, event) -> None:
        self._drag_end = event.pos()
        draw_rect = self._rect_from_points(self._drag_start, self._drag_end)
        self._draw_roi = draw_rect
        self._roi = self._map_widget_rect_to_image(draw_rect)
        self.roiChanged.emit(self._roi)
        self.update()

    def _rect_from_points(self, p1, p2):
        x1, y1 = p1.x(), p1.y()
        x2, y2 = p2.x(), p2.y()
        x = min(x1, x2)
        y = min(y1, y2)
        return (x, y, abs(x2 - x1), abs(y2 - y1))

    def _display_rect(self):
        if self._pixmap.isNull():
            return None
        scaled = self._pixmap.scaled(self.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
        x = (self.width() - scaled.width()) // 2
        y = (self.height() - scaled.height()) // 2
        return (x, y, scaled.width(), scaled.height())

    def _map_widget_rect_to_image(self, rect):
        display = self._display_rect()
        if display is None:
            return rect
        dx, dy, dw, dh = display
        rx, ry, rw, rh = rect
        ix1 = max(rx, dx)
        iy1 = max(ry, dy)
        ix2 = min(rx + rw, dx + dw)
        iy2 = min(ry + rh, dy + dh)
        if ix2 <= ix1 or iy2 <= iy1:
            return None
        sx = float(self._pixmap.width()) / float(dw)
        sy = float(self._pixmap.height()) / float(dh)
        return (
            int((ix1 - dx) * sx),
            int((iy1 - dy) * sy),
            int((ix2 - ix1) * sx),
            int((iy2 - iy1) * sy),
        )
