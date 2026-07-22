from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Tuple

from .enums import CommandEncoding


Encoder = Callable[[Dict[str, Any]], bytes]
Validator = Callable[[bytes, bytes], Tuple[bool, str, Optional[Dict[str, Any]]]]


@dataclass(frozen=True)
class SerialEndpoint:
    device_key: str
    display_name: str
    transport: str = "tcp"
    host: str = ""
    port: int = 0
    port_name: str = ""
    baudrate: int = 38400
    bytesize: int = 8
    parity: str = "N"
    stopbits: float = 2
    slave_id: int = 1
    connect_timeout_ms: int = 1000
    response_timeout_ms: int = 2000
    idle_timeout_ms: int = 100

    @property
    def endpoint_label(self) -> str:
        if self.transport == "serial":
            stopbits = int(self.stopbits) if float(self.stopbits).is_integer() else self.stopbits
            return "{} @{} {}{}{}".format(
                self.port_name,
                self.baudrate,
                self.bytesize,
                self.parity,
                stopbits,
            )
        return "{}:{}".format(self.host, self.port)


@dataclass(frozen=True)
class CommandParameter:
    name: str
    label: str
    value_type: str = "str"
    required: bool = True
    minimum: Optional[float] = None
    maximum: Optional[float] = None
    default: Any = None


@dataclass(frozen=True)
class CommandSpec:
    key: str
    label: str
    device_key: str
    encoding: CommandEncoding
    template: Optional[str] = None
    parameters: List[CommandParameter] = field(default_factory=list)
    wait_response: bool = True
    encoder: Optional[Encoder] = None
    validator: Optional[Validator] = None
    description: str = ""


@dataclass
class CommandResult:
    device_key: str
    device_name: str
    command_key: str
    command_label: str
    params: Dict[str, Any]
    request_bytes: bytes
    response_bytes: bytes
    success: bool
    message: str
    parsed: Optional[Dict[str, Any]] = None
    timestamp: datetime = field(default_factory=datetime.now)

    @property
    def request_hex(self) -> str:
        return self.request_bytes.hex(" ")

    @property
    def response_hex(self) -> str:
        return self.response_bytes.hex(" ")


@dataclass
class OpticalAxisResult:
    base_image_path: str
    test_image_path: str
    base_width: int
    base_height: int
    test_width: int
    test_height: int
    base_centroid_x: Optional[float]
    base_centroid_y: Optional[float]
    test_centroid_x: Optional[float]
    test_centroid_y: Optional[float]
    delta_x_pixels: Optional[float]
    delta_y_pixels: Optional[float]
    distance_pixels: Optional[float]
    focal_length_mm: float
    pixel_size_um: float
    angle_x_mrad: Optional[float]
    angle_y_mrad: Optional[float]
    threshold: int
    median_kernel_size: int
    base_roi_json: str
    test_roi_json: str
    operator: str = ""
    camera_name: str = ""
    remark: str = ""
    base_camera_id: int = 0
    base_camera_name: str = ""
    test_camera_id: int = 0
    test_camera_name: str = ""
    base_focal_length: float = 0.0
    base_pixel_size: float = 0.0
    base_offset_x: Optional[float] = 0.0
    base_offset_y: Optional[float] = 0.0
    test_focal_length: float = 0.0
    test_pixel_size: float = 0.0
    test_offset_x: Optional[float] = 0.0
    test_offset_y: Optional[float] = 0.0
