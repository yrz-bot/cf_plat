import atexit
import os
import sys
import threading
from ctypes import POINTER, byref, c_ubyte, cast, memset, sizeof, string_at
from pathlib import Path
from typing import List, Optional

import numpy as np


_SDK_INIT_ATTR = "_plat_optics_initialized"
_SDK_FINALIZE_REGISTERED_ATTR = "_plat_optics_finalize_registered"
_DLL_SEARCH_HANDLES = []
_DLL_SEARCH_DIRS = set()
MV_E_LOAD_LIBRARY = 0x8000000C
MV_E_NODATA = 0x80000007


class MvsNoDataError(RuntimeError):
    """Raised when the SDK has no image data ready for this poll."""

    def __init__(self, code: int = MV_E_NODATA) -> None:
        self.code = int(code)
        super().__init__("MVS 暂无图像数据: ret=0x{:x}".format(self.code))


def _bundle_roots() -> List[Path]:
    roots = []
    bundle_root = getattr(sys, "_MEIPASS", None)
    if bundle_root:
        roots.append(Path(bundle_root).resolve())
    if getattr(sys, "frozen", False):
        roots.append(Path(sys.executable).resolve().parent)
    roots.append(Path(__file__).resolve().parents[2])

    seen = set()
    unique_roots = []
    for root in roots:
        text = str(root)
        if text not in seen:
            unique_roots.append(root)
            seen.add(text)
    return unique_roots


def _existing_dirs(paths: List[Path]) -> List[Path]:
    result = []
    seen = set()
    for path in paths:
        if path.exists() and path.is_dir():
            resolved = path.resolve()
            text = str(resolved)
            if text not in seen:
                result.append(resolved)
                seen.add(text)
    return result


def _sdk_import_dirs(sdk_env: str) -> List[str]:
    candidates = []
    root = os.getenv(sdk_env)
    if root:
        candidates.append(Path(root) / "Samples" / "python" / "MvImport")
    for bundle_root in _bundle_roots():
        candidates.extend(
            [
                bundle_root / "mvs" / "MvImport",
                bundle_root / "MvImport",
            ]
        )
    return [str(path) for path in _existing_dirs(candidates)]


def _mvs_runtime_dirs(sdk_env: str) -> List[Path]:
    candidates = []
    for bundle_root in _bundle_roots():
        candidates.extend(
            [
                bundle_root / "mvs" / "runtime",
                bundle_root / "mvs" / "runtime" / "ThirdParty",
            ]
        )

    if sys.platform == "win32":
        runtime_arch = "Win64_x64" if sys.maxsize > 2**32 else "Win32_i86"
        program_files = [
            os.environ.get("ProgramFiles(x86)"),
            os.environ.get("ProgramFiles"),
        ]
        for base in program_files:
            if base:
                candidates.append(Path(base) / "Common Files" / "MVS" / "Runtime" / runtime_arch)

    root = os.getenv(sdk_env)
    if root:
        candidates.extend(
            [
                Path(root),
                Path(root) / "Runtime",
            ]
        )
    return _existing_dirs(candidates)


def _prepare_dll_search_path(sdk_env: str) -> None:
    if sys.platform != "win32":
        return
    paths = _mvs_runtime_dirs(sdk_env)
    if not paths:
        return

    current_path = os.environ.get("PATH", "")
    current_parts = set(current_path.split(os.pathsep)) if current_path else set()
    for path in reversed(paths):
        text = str(path)
        if text not in current_parts:
            current_path = text + os.pathsep + current_path
            current_parts.add(text)
    os.environ["PATH"] = current_path

    add_dll_directory = getattr(os, "add_dll_directory", None)
    if add_dll_directory is None:
        return
    for path in paths:
        text = str(path)
        if text in _DLL_SEARCH_DIRS:
            continue
        try:
            _DLL_SEARCH_HANDLES.append(add_dll_directory(text))
            _DLL_SEARCH_DIRS.add(text)
        except OSError:
            pass


def _load_sdk(sdk_env: str):
    _prepare_dll_search_path(sdk_env)
    for import_dir in reversed(_sdk_import_dirs(sdk_env)):
        if import_dir not in sys.path:
            sys.path.insert(0, import_dir)
    try:
        import MvCameraControl_class as sdk  # type: ignore
    except Exception as exc:
        raise RuntimeError("MVS SDK ???: {}".format(exc))
    _initialize_sdk(sdk)
    return sdk


def _initialize_sdk(sdk) -> None:
    if getattr(sdk, _SDK_INIT_ATTR, False):
        return
    initialize = getattr(sdk.MvCamera, "MV_CC_Initialize", None)
    if initialize is not None:
        ret = initialize()
        if ret != 0:
            raise RuntimeError("MVS SDK 初始化失败: ret=0x{:x}".format(ret))
    setattr(sdk, _SDK_INIT_ATTR, True)
    if not getattr(sdk, _SDK_FINALIZE_REGISTERED_ATTR, False):
        atexit.register(_finalize_sdk, sdk)
        setattr(sdk, _SDK_FINALIZE_REGISTERED_ATTR, True)


def _finalize_sdk(sdk) -> None:
    if not getattr(sdk, _SDK_INIT_ATTR, False):
        return
    finalize = getattr(sdk.MvCamera, "MV_CC_Finalize", None)
    if finalize is not None:
        try:
            finalize()
        except Exception:
            pass
    setattr(sdk, _SDK_INIT_ATTR, False)


def sdk_available(sdk_env: str = "MVCAM_COMMON_RUNENV") -> bool:
    try:
        _load_sdk(sdk_env)
        return True
    except Exception:
        return False


def _cstring(value) -> str:
    try:
        raw = bytes(value)
    except TypeError:
        raw = bytes(bytearray(value))
    return raw.split(b"\x00", 1)[0].decode("utf-8", errors="ignore").strip()


def _mac_text(info) -> str:
    high = int(getattr(info, "nMacAddrHigh", 0))
    low = int(getattr(info, "nMacAddrLow", 0))
    if not high and not low:
        return ""
    value = ((high & 0xFFFF) << 32) | (low & 0xFFFFFFFF)
    return ":".join("{:02X}".format((value >> shift) & 0xFF) for shift in range(40, -1, -8))


def _sdk_value(sdk, name: str) -> int:
    return int(getattr(sdk, name, 0) or 0)


def _device_enum_mask(sdk) -> int:
    names = [
        "MV_GIGE_DEVICE",
        "MV_USB_DEVICE",
    ]
    mask = 0
    for name in names:
        mask |= _sdk_value(sdk, name)
    return mask or _sdk_value(sdk, "MV_GIGE_DEVICE")


def _extended_device_enum_mask(sdk) -> int:
    names = [
        "MV_GIGE_DEVICE",
        "MV_USB_DEVICE",
        "MV_GENTL_GIGE_DEVICE",
        "MV_GENTL_CAMERALINK_DEVICE",
        "MV_GENTL_CXP_DEVICE",
        "MV_GENTL_XOF_DEVICE",
    ]
    mask = 0
    for name in names:
        mask |= _sdk_value(sdk, name)
    return mask or _sdk_value(sdk, "MV_GIGE_DEVICE")


def _virtual_device_enum_mask(sdk) -> int:
    names = ["MV_VIR_GIGE_DEVICE", "MV_VIR_USB_DEVICE", "MV_GENTL_VIR_DEVICE"]
    mask = 0
    for name in names:
        mask |= _sdk_value(sdk, name)
    return mask


def _type_in(sdk, value: int, names: List[str]) -> bool:
    return int(value) in {_sdk_value(sdk, name) for name in names if _sdk_value(sdk, name)}


def _transport_name(sdk, value: int) -> str:
    names = [
        "MV_GIGE_DEVICE",
        "MV_USB_DEVICE",
        "MV_CAMERALINK_DEVICE",
        "MV_VIR_GIGE_DEVICE",
        "MV_VIR_USB_DEVICE",
        "MV_GENTL_GIGE_DEVICE",
        "MV_GENTL_CAMERALINK_DEVICE",
        "MV_GENTL_CXP_DEVICE",
        "MV_GENTL_XOF_DEVICE",
        "MV_GENTL_VIR_DEVICE",
    ]
    for name in names:
        if _sdk_value(sdk, name) == int(value):
            return name
    return "UNKNOWN_{}".format(value)


def _ip_text(value: int) -> str:
    value = int(value)
    if not value:
        return ""
    return "{}.{}.{}.{}".format(
        (value >> 24) & 0xFF,
        (value >> 16) & 0xFF,
        (value >> 8) & 0xFF,
        value & 0xFF,
    )


def _gige_device_dict(sdk, index: int, info) -> dict:
    gige = info.SpecialInfo.stGigEInfo
    return {
        "index": index,
        "ip": _ip_text(getattr(gige, "nCurrentIp", 0)),
        "model": _cstring(getattr(gige, "chModelName", b"")),
        "serial_number": _cstring(getattr(gige, "chSerialNumber", b"")),
        "user_defined_name": _cstring(getattr(gige, "chUserDefinedName", b"")),
        "mac_address": _mac_text(info),
        "transport_layer": _transport_name(sdk, info.nTLayerType),
    }


def _usb_device_dict(sdk, index: int, info) -> dict:
    usb = info.SpecialInfo.stUsb3VInfo
    return {
        "index": index,
        "ip": "",
        "model": _cstring(getattr(usb, "chModelName", b"")),
        "serial_number": _cstring(getattr(usb, "chSerialNumber", b"")),
        "user_defined_name": _cstring(getattr(usb, "chUserDefinedName", b"")),
        "mac_address": "",
        "device_id": _cstring(getattr(usb, "chDeviceGUID", b"")),
        "transport_layer": _transport_name(sdk, info.nTLayerType),
    }


def _gentl_virtual_device_dict(sdk, index: int, info) -> dict:
    vir = info.SpecialInfo.stVirInfo
    return {
        "index": index,
        "ip": "",
        "model": _cstring(getattr(vir, "chModelName", b"")),
        "serial_number": _cstring(getattr(vir, "chSerialNumber", b"")),
        "user_defined_name": _cstring(getattr(vir, "chUserDefinedName", b"")),
        "mac_address": "",
        "device_id": _cstring(getattr(vir, "chDeviceID", b"")),
        "transport_layer": _transport_name(sdk, info.nTLayerType),
    }


class MvsCameraAdapter:
    """Lazy adapter for Hikvision MVS GigE cameras."""

    def __init__(self, sdk_env: str = "MVCAM_COMMON_RUNENV") -> None:
        self.sdk_env = sdk_env
        self.sdk = None
        self.device_list = None
        self.camera = None
        self.running = False
        self.current_device = None
        self._grab_lock = threading.Lock()
        self._last_error = ""

    @property
    def last_error(self) -> str:
        return self._last_error

    def is_open(self) -> bool:
        return self.camera is not None

    def is_available(self) -> bool:
        try:
            self.sdk = _load_sdk(self.sdk_env)
            return True
        except Exception as exc:
            self._last_error = str(exc)
            return False

    def enumerate_devices(self) -> List[dict]:
        sdk = self._ensure_sdk()
        device_list = sdk.MV_CC_DEVICE_INFO_LIST()
        ret = sdk.MvCamera.MV_CC_EnumDevices(_device_enum_mask(sdk), device_list)
        if ret != 0:
            raise RuntimeError("MVS 枚举设备失败: ret=0x{:x}".format(ret))
        if int(device_list.nDeviceNum) == 0:
            extended_mask = _extended_device_enum_mask(sdk)
            if extended_mask and extended_mask != _device_enum_mask(sdk):
                extended_device_list = sdk.MV_CC_DEVICE_INFO_LIST()
                extended_ret = sdk.MvCamera.MV_CC_EnumDevices(extended_mask, extended_device_list)
                if extended_ret == 0:
                    device_list = extended_device_list
                elif int(extended_ret) != MV_E_LOAD_LIBRARY:
                    raise RuntimeError("MVS 枚举设备失败: ret=0x{:x}".format(extended_ret))
        if int(device_list.nDeviceNum) == 0:
            virtual_mask = _virtual_device_enum_mask(sdk)
            if virtual_mask:
                virtual_device_list = sdk.MV_CC_DEVICE_INFO_LIST()
                virtual_ret = sdk.MvCamera.MV_CC_EnumDevices(virtual_mask, virtual_device_list)
                if virtual_ret == 0 and int(virtual_device_list.nDeviceNum) > 0:
                    device_list = virtual_device_list
        self.device_list = device_list
        devices = []
        for index in range(device_list.nDeviceNum):
            info = cast(device_list.pDeviceInfo[index], POINTER(sdk.MV_CC_DEVICE_INFO)).contents
            if _type_in(sdk, info.nTLayerType, ["MV_GIGE_DEVICE", "MV_GENTL_GIGE_DEVICE", "MV_VIR_GIGE_DEVICE"]):
                devices.append(_gige_device_dict(sdk, index, info))
            elif _type_in(sdk, info.nTLayerType, ["MV_USB_DEVICE", "MV_VIR_USB_DEVICE"]):
                devices.append(_usb_device_dict(sdk, index, info))
            elif _type_in(sdk, info.nTLayerType, ["MV_GENTL_VIR_DEVICE"]):
                devices.append(_gentl_virtual_device_dict(sdk, index, info))
        return devices

    def open(
        self,
        index: int = 0,
        camera_ip: str = "",
        serial_number: str = "",
        user_defined_name: str = "",
        mac_address: str = "",
    ) -> None:
        sdk = self._ensure_sdk()
        if self.device_list is None:
            self.enumerate_devices()
        index = self._select_device_index(index, camera_ip, serial_number, user_defined_name, mac_address)
        if self.device_list is None or int(index) >= self.device_list.nDeviceNum:
            raise RuntimeError("MVS 相机索引无效: {}".format(index))
        self.close()
        devices = self.enumerate_devices()
        selected_device = next(
            (dict(device) for device in devices if int(device.get("index", -1)) == int(index)),
            None,
        )
        camera = sdk.MvCamera()
        info = cast(self.device_list.pDeviceInfo[int(index)], POINTER(sdk.MV_CC_DEVICE_INFO)).contents
        ret = camera.MV_CC_CreateHandle(info)
        if ret != 0:
            raise RuntimeError("MVS 创建句柄失败: ret=0x{:x}".format(ret))
        ret = camera.MV_CC_OpenDevice(sdk.MV_ACCESS_Exclusive, 0)
        if ret != 0:
            camera.MV_CC_DestroyHandle()
            raise RuntimeError("MVS 打开设备失败: ret=0x{:x}".format(ret))
        if info.nTLayerType == sdk.MV_GIGE_DEVICE:
            packet_size = camera.MV_CC_GetOptimalPacketSize()
            if int(packet_size) > 0:
                camera.MV_CC_SetIntValue("GevSCPSPacketSize", packet_size)
        camera.MV_CC_SetEnumValue("TriggerMode", sdk.MV_TRIGGER_MODE_OFF)
        ret = camera.MV_CC_StartGrabbing()
        if ret != 0:
            camera.MV_CC_CloseDevice()
            camera.MV_CC_DestroyHandle()
            raise RuntimeError("MVS 开始采集失败: ret=0x{:x}".format(ret))
        self.camera = camera
        self.running = True
        self.current_device = selected_device

    def read_frame(self, timeout_ms: int = 1000) -> np.ndarray:
        sdk = self._ensure_sdk()
        if self.camera is None:
            raise RuntimeError("MVS 相机尚未打开")
        with self._grab_lock:
            frame = sdk.MV_FRAME_OUT()
            memset(byref(frame), 0, sizeof(frame))
            ret = self.camera.MV_CC_GetImageBuffer(frame, timeout_ms)
            if ret != 0:
                if int(ret) == int(getattr(sdk, "MV_E_NODATA", MV_E_NODATA)):
                    raise MvsNoDataError(int(ret))
                raise RuntimeError("MVS 取帧失败: ret=0x{:x}".format(ret))
            try:
                width = int(frame.stFrameInfo.nWidth)
                height = int(frame.stFrameInfo.nHeight)
                pixel_type = int(frame.stFrameInfo.enPixelType)
                mono8 = getattr(sdk, "PixelType_Gvsp_Mono8", None)
                if mono8 is not None and pixel_type == int(mono8):
                    size = int(frame.stFrameInfo.nFrameLen)
                    data = np.frombuffer(string_at(frame.pBufAddr, size), dtype=np.uint8).copy()
                    return data[: width * height].reshape((height, width))
                return self._convert_to_mono8(frame, width, height, pixel_type)
            finally:
                self.camera.MV_CC_FreeImageBuffer(frame)

    def close(self) -> None:
        self.running = False
        self.current_device = None
        if self.camera is None:
            return
        try:
            self.camera.MV_CC_StopGrabbing()
        except Exception:
            pass
        try:
            self.camera.MV_CC_CloseDevice()
        except Exception:
            pass
        try:
            self.camera.MV_CC_DestroyHandle()
        except Exception:
            pass
        self.camera = None

    def stop_grabbing(self) -> None:
        camera = self._require_camera()
        if not self.running:
            return
        ret = camera.MV_CC_StopGrabbing()
        if ret != 0:
            raise RuntimeError("MVS stop grabbing failed: ret=0x{:x}".format(ret))
        self.running = False

    def start_grabbing(self) -> None:
        camera = self._require_camera()
        if self.running:
            return
        ret = camera.MV_CC_StartGrabbing()
        if ret != 0:
            raise RuntimeError("MVS start grabbing failed: ret=0x{:x}".format(ret))
        self.running = True

    def get_all_params(self) -> dict:
        readers = [
            ("width", self.get_width),
            ("height", self.get_height),
            ("offsetX", self.get_offset_x),
            ("offsetY", self.get_offset_y),
            ("exposureTime", self.get_exposure_time),
            ("exposureAuto", self.get_exposure_auto),
            ("gain", self.get_gain),
            ("gainAuto", self.get_gain_auto),
            ("frameRateEnabled", self.get_frame_rate_enabled),
            ("frameRate", self.get_frame_rate),
            ("resultingFrameRate", self.get_resulting_frame_rate),
        ]
        params = {}
        errors = {}
        for key, getter in readers:
            try:
                params[key] = getter()
            except Exception as exc:
                errors[key] = str(exc)
        if errors:
            params["_errors"] = errors
        return params

    def set_frame_rate(self, value: float) -> None:
        self.set_frame_rate_enabled(True)
        self._set_float("AcquisitionFrameRate", float(value))

    def set_frame_rate_enabled(self, enabled: bool) -> None:
        self._set_bool("AcquisitionFrameRateEnable", bool(enabled))

    def get_frame_rate_enabled(self) -> bool:
        return self._get_bool("AcquisitionFrameRateEnable")

    def get_frame_rate(self) -> float:
        return self._get_float("AcquisitionFrameRate")

    def get_resulting_frame_rate(self) -> float:
        return self._get_float("ResultingFrameRate")

    def set_exposure_time(self, value: float) -> None:
        self._set_enum("ExposureAuto", 0)
        self._set_float("ExposureTime", float(value))

    def get_exposure_time(self) -> float:
        return self._get_float("ExposureTime")

    def set_gain(self, value: float) -> None:
        self._set_enum("GainAuto", 0)
        self._set_float("Gain", float(value))

    def get_gain(self) -> float:
        return self._get_float("Gain")

    def set_width(self, value: int) -> None:
        self._set_int("Width", int(value))

    def get_width(self) -> int:
        return self._get_int("Width")

    def set_height(self, value: int) -> None:
        self._set_int("Height", int(value))

    def get_height(self) -> int:
        return self._get_int("Height")

    def set_offset_x(self, value: int) -> None:
        self._set_int("OffsetX", int(value))

    def get_offset_x(self) -> int:
        return self._get_int("OffsetX")

    def set_offset_y(self, value: int) -> None:
        self._set_int("OffsetY", int(value))

    def get_offset_y(self) -> int:
        return self._get_int("OffsetY")

    def set_gamma(self, value: float) -> None:
        self._set_bool("GammaEnable", True)
        self._set_float("Gamma", float(value))

    def get_gamma(self) -> float:
        return self._get_float("Gamma")

    def set_reverse_x(self, enabled: bool) -> None:
        self._set_bool("ReverseX", bool(enabled))

    def get_reverse_x(self) -> bool:
        return self._get_bool("ReverseX")

    def set_reverse_y(self, enabled: bool) -> None:
        self._set_bool("ReverseY", bool(enabled))

    def get_reverse_y(self) -> bool:
        return self._get_bool("ReverseY")

    def set_trigger_mode(self, value: int) -> None:
        self._set_enum("TriggerMode", int(value))

    def get_trigger_mode(self) -> int:
        return self._get_enum("TriggerMode")

    def set_trigger_source(self, value: int) -> None:
        self._set_enum("TriggerSource", int(value))

    def get_trigger_source(self) -> int:
        return self._get_enum("TriggerSource")

    def set_exposure_auto(self, value: int) -> None:
        self._set_enum("ExposureAuto", int(value))

    def get_exposure_auto(self) -> int:
        return self._get_enum("ExposureAuto")

    def set_gain_auto(self, value: int) -> None:
        self._set_enum("GainAuto", int(value))

    def get_gain_auto(self) -> int:
        return self._get_enum("GainAuto")

    def software_trigger(self) -> None:
        camera = self._require_camera()
        was_running = self.running
        try:
            original_mode = self.get_trigger_mode()
        except Exception:
            original_mode = None
        try:
            original_source = self.get_trigger_source()
        except Exception:
            original_source = None

        if self.running:
            self.stop_grabbing()
        try:
            self.set_trigger_source(7)
            self.set_trigger_mode(1)
            self.start_grabbing()
            ret = camera.MV_CC_SetCommandValue("TriggerSoftware")
            if ret != 0:
                raise RuntimeError("MVS software trigger failed: ret=0x{:x}".format(ret))
        finally:
            if self.running:
                try:
                    self.stop_grabbing()
                except Exception:
                    pass
            if original_source is not None:
                try:
                    self.set_trigger_source(original_source)
                except Exception:
                    pass
            if original_mode is not None:
                try:
                    self.set_trigger_mode(original_mode)
                except Exception:
                    pass
            if was_running:
                try:
                    self.start_grabbing()
                except Exception:
                    pass

    def save_feature_file(self, filename: str) -> None:
        camera = self._require_camera()
        ret = camera.MV_CC_FeatureSave(filename)
        if ret != 0:
            raise RuntimeError("MVS feature save failed: ret=0x{:x}".format(ret))

    def load_feature_file(self, filename: str) -> None:
        camera = self._require_camera()
        ret = camera.MV_CC_FeatureLoad(filename)
        if ret != 0:
            raise RuntimeError("MVS feature load failed: ret=0x{:x}".format(ret))

    def _ensure_sdk(self):
        if self.sdk is None:
            self.sdk = _load_sdk(self.sdk_env)
        return self.sdk

    def _require_camera(self):
        if self.camera is None:
            raise RuntimeError("MVS camera is not open")
        return self.camera

    def _set_float(self, name: str, value: float) -> None:
        camera = self._require_camera()
        ret = camera.MV_CC_SetFloatValue(name, float(value))
        if ret != 0:
            raise RuntimeError("MVS set {} failed: ret=0x{:x}".format(name, ret))

    def _get_float(self, name: str) -> float:
        sdk = self._ensure_sdk()
        camera = self._require_camera()
        value = sdk.MVCC_FLOATVALUE()
        memset(byref(value), 0, sizeof(value))
        ret = camera.MV_CC_GetFloatValue(name, value)
        if ret != 0:
            raise RuntimeError("MVS get {} failed: ret=0x{:x}".format(name, ret))
        return float(value.fCurValue)

    def _set_int(self, name: str, value: int) -> None:
        camera = self._require_camera()
        setter = getattr(camera, "MV_CC_SetIntValueEx", None) or getattr(camera, "MV_CC_SetIntValue")
        ret = setter(name, int(value))
        if ret != 0:
            raise RuntimeError("MVS set {} failed: ret=0x{:x}".format(name, ret))

    def _get_int(self, name: str) -> int:
        sdk = self._ensure_sdk()
        camera = self._require_camera()
        value_class = getattr(sdk, "MVCC_INTVALUE_EX", None) or getattr(sdk, "MVCC_INTVALUE")
        value = value_class()
        memset(byref(value), 0, sizeof(value))
        getter = getattr(camera, "MV_CC_GetIntValueEx", None) or getattr(camera, "MV_CC_GetIntValue")
        ret = getter(name, value)
        if ret != 0:
            raise RuntimeError("MVS get {} failed: ret=0x{:x}".format(name, ret))
        return int(value.nCurValue)

    def _set_enum(self, name: str, value: int) -> None:
        camera = self._require_camera()
        ret = camera.MV_CC_SetEnumValue(name, int(value))
        if ret != 0:
            raise RuntimeError("MVS set {} failed: ret=0x{:x}".format(name, ret))

    def _get_enum(self, name: str) -> int:
        sdk = self._ensure_sdk()
        camera = self._require_camera()
        value = sdk.MVCC_ENUMVALUE()
        memset(byref(value), 0, sizeof(value))
        ret = camera.MV_CC_GetEnumValue(name, value)
        if ret != 0:
            raise RuntimeError("MVS get {} failed: ret=0x{:x}".format(name, ret))
        return int(value.nCurValue)

    def _set_bool(self, name: str, value: bool) -> None:
        camera = self._require_camera()
        ret = camera.MV_CC_SetBoolValue(name, bool(value))
        if ret != 0:
            raise RuntimeError("MVS set {} failed: ret=0x{:x}".format(name, ret))

    def _get_bool(self, name: str) -> bool:
        from ctypes import c_bool

        camera = self._require_camera()
        value = c_bool(False)
        ret = camera.MV_CC_GetBoolValue(name, value)
        if ret != 0:
            raise RuntimeError("MVS get {} failed: ret=0x{:x}".format(name, ret))
        return bool(value.value)

    def _convert_to_mono8(self, frame, width: int, height: int, pixel_type: int) -> np.ndarray:
        sdk = self._ensure_sdk()
        camera = self._require_camera()
        convert_class = getattr(sdk, "MV_CC_PIXEL_CONVERT_PARAM_EX", None)
        mono8 = getattr(sdk, "PixelType_Gvsp_Mono8", None)
        if convert_class is None or mono8 is None:
            size = int(frame.stFrameInfo.nFrameLen)
            data = np.frombuffer(string_at(frame.pBufAddr, size), dtype=np.uint8).copy()
            if size >= width * height * 3:
                return data[: width * height * 3].reshape((height, width, 3))
            return data[: width * height].reshape((height, width))

        target_size = width * height
        target_buffer = (c_ubyte * target_size)()
        params = convert_class()
        memset(byref(params), 0, sizeof(params))
        params.nWidth = width
        params.nHeight = height
        params.pSrcData = frame.pBufAddr
        params.nSrcDataLen = int(frame.stFrameInfo.nFrameLen)
        params.enSrcPixelType = pixel_type
        params.enDstPixelType = int(mono8)
        params.pDstBuffer = target_buffer
        params.nDstBufferSize = target_size
        ret = camera.MV_CC_ConvertPixelTypeEx(params)
        if ret != 0:
            raise RuntimeError("MVS pixel convert to Mono8 failed: ret=0x{:x}".format(ret))
        return np.ctypeslib.as_array(target_buffer, shape=(height, width)).copy()

    def _select_device_index(
        self,
        index: int,
        camera_ip: str = "",
        serial_number: str = "",
        user_defined_name: str = "",
        mac_address: str = "",
    ) -> int:
        selectors = [
            ("serial_number", serial_number),
            ("user_defined_name", user_defined_name),
            ("mac_address", mac_address),
            ("ip", camera_ip),
        ]
        devices = self.enumerate_devices()
        for field, expected in selectors:
            expected = str(expected or "").strip()
            if not expected:
                continue
            for device in devices:
                actual = str(device.get(field) or "").strip()
                if field == "mac_address":
                    actual = actual.replace("-", ":").upper()
                    expected = expected.replace("-", ":").upper()
                if actual == expected:
                    return int(device["index"])
            raise RuntimeError("未找到匹配 {}={} 的 MVS 相机".format(field, expected))
        return int(index)

    def _find_index_by_ip(self, camera_ip: str) -> int:
        for device in self.enumerate_devices():
            if device["ip"] == camera_ip:
                return int(device["index"])
        raise RuntimeError("未找到指定IP的MVS相机: {}".format(camera_ip))
