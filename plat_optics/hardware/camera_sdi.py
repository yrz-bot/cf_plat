import os
from pathlib import Path
from typing import Optional

from plat_optics.utils.paths import resolve_resource_path


def vendor_dir() -> Path:
    return resolve_resource_path("plat_optics/hardware/sdi_vendor")


def default_dll_path() -> Path:
    return vendor_dir() / "hwsys.dll"


class SdiCameraAdapter:
    """Lazy wrapper around the vendor hwsys.dll video capture interface."""

    def __init__(self, dll_path: str = "") -> None:
        self.dll_path = resolve_resource_path(dll_path) if dll_path else default_dll_path()
        self._capture = None
        self._last_error = ""
        self._channel = 0
        self._brightness = 136
        self._contrast = 146
        self._saturation = 136
        self._hue = 0
        self._last_width = 0
        self._last_height = 0

    @property
    def last_error(self) -> str:
        return self._last_error

    def is_open(self, channel: Optional[int] = None) -> bool:
        if self._capture is None:
            return False
        checker = getattr(self._capture, "is_channel_open", None)
        if checker is None:
            return True
        target_channel = self._channel if channel is None else int(channel)
        try:
            return bool(checker(target_channel))
        except Exception as exc:
            self._last_error = str(exc)
            return False

    def is_available(self) -> bool:
        if not self.dll_path.exists():
            self._last_error = "hwsys.dll 不存在: {}".format(self.dll_path)
            return False
        try:
            capture_class = self._load_capture_class()
            capture = capture_class(str(self.dll_path))
            capture.close()
            return True
        except Exception as exc:
            self._last_error = str(exc)
            return False

    def initialize(self, max_video_width: int = 1920, max_video_height: int = 1200) -> bool:
        capture_class = self._load_capture_class()
        self._capture = capture_class(str(self.dll_path))
        return bool(self._capture.initialize(max_video_width, max_video_height))

    def get_video_devices(self):
        self._ensure_initialized()
        return self._capture.get_video_devices()

    def open_channel(self, channel: int = 0, video_index: Optional[int] = None, resolution_index: int = 0) -> None:
        self._ensure_initialized()
        ok = self._capture.open_channel(channel, video_index=video_index, resolution_index=resolution_index)
        if not ok:
            raise RuntimeError("SDI 打开通道失败: channel={}".format(channel))

        self._channel = int(channel)
        self.apply_video_parameters(channel=channel)

    def start_preview(self, channel: int = 0, window_handle: Optional[int] = None) -> None:
        self._ensure_initialized()
        self._capture.start_preview(channel, window_handle=window_handle)

    def get_latest_frame(self, channel: int = 0):
        self._ensure_initialized()
        getter = getattr(self._capture, "get_latest_frame", None)
        if getter is None:
            getter = getattr(self._capture, "get_frame", None)
        if getter is None:
            raise RuntimeError("SDI vendor capture does not expose a frame getter")
        frame = getter(channel)
        if frame is not None:
            self._last_width = int(getattr(frame, "width", 0) or 0)
            self._last_height = int(getattr(frame, "height", 0) or 0)
        return frame

    def get_video_parameters(self) -> dict:
        return {
            "brightness": self._brightness,
            "contrast": self._contrast,
            "saturation": self._saturation,
            "hue": self._hue,
            "width": self._last_width,
            "height": self._last_height,
        }

    def set_video_parameters(
        self,
        brightness: Optional[int] = None,
        contrast: Optional[int] = None,
        saturation: Optional[int] = None,
        hue: Optional[int] = None,
        channel: Optional[int] = None,
    ) -> None:
        if brightness is not None:
            self._brightness = self._clamp(int(brightness), 0, 255)
        if contrast is not None:
            self._contrast = self._clamp(int(contrast), 0, 255)
        if saturation is not None:
            self._saturation = self._clamp(int(saturation), 0, 255)
        if hue is not None:
            self._hue = self._clamp(int(hue), -128, 127)
        self.apply_video_parameters(channel=channel)

    def set_brightness(self, value: int, channel: Optional[int] = None) -> None:
        self.set_video_parameters(brightness=value, channel=channel)

    def set_contrast(self, value: int, channel: Optional[int] = None) -> None:
        self.set_video_parameters(contrast=value, channel=channel)

    def set_saturation(self, value: int, channel: Optional[int] = None) -> None:
        self.set_video_parameters(saturation=value, channel=channel)

    def set_hue(self, value: int, channel: Optional[int] = None) -> None:
        self.set_video_parameters(hue=value, channel=channel)

    def apply_video_parameters(self, channel: Optional[int] = None) -> None:
        self._ensure_initialized()
        target_channel = self._channel if channel is None else int(channel)
        setter = getattr(self._capture, "set_video_parameters", None)
        if setter is None:
            setter = getattr(self._capture, "set_video_params", None)
        if setter is None:
            raise RuntimeError("SDI vendor capture does not expose video parameter controls")
        setter(
            target_channel,
            brightness=self._brightness,
            contrast=self._contrast,
            saturation=self._saturation,
            hue=self._hue,
        )

    def close(self) -> None:
        if self._capture is not None:
            self._capture.close()
            self._capture = None

    def _ensure_initialized(self) -> None:
        if self._capture is None:
            self.initialize()

    def _load_capture_class(self):
        for path in (vendor_dir(), self.dll_path.parent):
            path_text = str(path)
            if hasattr(os, "add_dll_directory"):
                os.add_dll_directory(path_text)
            if path_text not in os.environ.get("PATH", ""):
                os.environ["PATH"] = path_text + os.pathsep + os.environ.get("PATH", "")
        from plat_optics.hardware.sdi_vendor.video_capture import VideoCapture

        return VideoCapture

    @staticmethod
    def _clamp(value: int, minimum: int, maximum: int) -> int:
        return max(minimum, min(maximum, value))
