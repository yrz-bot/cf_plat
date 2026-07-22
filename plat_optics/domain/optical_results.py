import math
from dataclasses import dataclass
from typing import Dict, Optional


@dataclass(frozen=True)
class OpticalDifference:
    status: str
    reason: str
    delta_x_pixels: Optional[float] = None
    delta_y_pixels: Optional[float] = None
    distance_pixels: Optional[float] = None
    angle_x_deg: Optional[float] = None
    angle_y_deg: Optional[float] = None
    angle_x_mrad: Optional[float] = None
    angle_y_mrad: Optional[float] = None

    @property
    def valid(self) -> bool:
        return self.status == "valid"


def calculate_optical_difference(
    base_centroid_x,
    base_centroid_y,
    test_centroid_x,
    test_centroid_y,
    base_angle_x_deg,
    base_angle_y_deg,
    test_angle_x_deg,
    test_angle_y_deg,
) -> OpticalDifference:
    centroid_values = (
        _centroid_value(base_centroid_x),
        _centroid_value(base_centroid_y),
        _centroid_value(test_centroid_x),
        _centroid_value(test_centroid_y),
    )
    if any(value is None for value in centroid_values):
        return OpticalDifference("invalid", "质心缺失")

    bcx, bcy, tcx, tcy = centroid_values
    dx = tcx - bcx
    dy = tcy - bcy
    distance = math.sqrt(dx * dx + dy * dy)
    angle_values = (
        _finite_value(base_angle_x_deg),
        _finite_value(base_angle_y_deg),
        _finite_value(test_angle_x_deg),
        _finite_value(test_angle_y_deg),
    )
    if any(value is None for value in angle_values):
        return OpticalDifference(
            "invalid",
            "角度参数缺失",
            delta_x_pixels=dx,
            delta_y_pixels=dy,
            distance_pixels=distance,
        )

    base_x, base_y, test_x, test_y = angle_values
    angle_x_deg = test_x - base_x
    angle_y_deg = test_y - base_y
    return OpticalDifference(
        "valid",
        "",
        delta_x_pixels=dx,
        delta_y_pixels=dy,
        distance_pixels=distance,
        angle_x_deg=angle_x_deg,
        angle_y_deg=angle_y_deg,
        angle_x_mrad=math.radians(angle_x_deg) * 1000.0,
        angle_y_mrad=math.radians(angle_y_deg) * 1000.0,
    )


def optical_difference_from_row(row: Dict) -> OpticalDifference:
    if not row.get("test_image_path"):
        return OpticalDifference("incomplete", "测试尚未完成")
    return calculate_optical_difference(
        row.get("base_centroid_x"),
        row.get("base_centroid_y"),
        row.get("test_centroid_x"),
        row.get("test_centroid_y"),
        row.get("base_offset_x"),
        row.get("base_offset_y"),
        row.get("test_offset_x"),
        row.get("test_offset_y"),
    )


def normalize_optical_row(row: Dict) -> Dict:
    normalized = dict(row)
    for key in ("base_centroid_x", "base_centroid_y", "test_centroid_x", "test_centroid_y"):
        if _centroid_value(normalized.get(key)) is None:
            normalized[key] = None
    difference = optical_difference_from_row(normalized)
    normalized["delta_x_pixels"] = difference.delta_x_pixels
    normalized["delta_y_pixels"] = difference.delta_y_pixels
    normalized["distance_pixels"] = difference.distance_pixels
    normalized["angle_x_mrad"] = difference.angle_x_mrad
    normalized["angle_y_mrad"] = difference.angle_y_mrad
    normalized["final_angle_x_deg"] = difference.angle_x_deg
    normalized["final_angle_y_deg"] = difference.angle_y_deg
    normalized["optical_result_status"] = difference.status
    normalized["optical_result_reason"] = difference.reason
    return normalized


def _centroid_value(value) -> Optional[float]:
    number = _finite_value(value)
    if number is None or number < 0:
        return None
    return number


def _finite_value(value) -> Optional[float]:
    if value in (None, ""):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None
