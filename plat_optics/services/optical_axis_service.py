import json
import math
from datetime import datetime
from pathlib import Path
from typing import Optional, Tuple

import cv2
import numpy as np

from plat_optics.domain.errors import OpticalAxisError
from plat_optics.domain.models import OpticalAxisResult
from plat_optics.domain.optical_results import calculate_optical_difference


ROI = Optional[Tuple[int, int, int, int]]


class OpticalAxisService:
    def load_image(self, path: str) -> np.ndarray:
        image = cv2.imdecode(np.fromfile(path, dtype=np.uint8), cv2.IMREAD_COLOR)
        if image is None or image.size == 0:
            raise OpticalAxisError("图像为空或无法读取: {}".format(path))
        return image

    def analyze_centroid(self, image: np.ndarray, threshold: int = 128, median_kernel_size: int = 0, roi: ROI = None):
        if image is None or image.size == 0:
            raise OpticalAxisError("图像为空")
        if not (0 <= int(threshold) <= 255):
            raise OpticalAxisError("阈值必须在0到255之间")
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if image.ndim == 3 else image.copy()
        if median_kernel_size and median_kernel_size > 1:
            if median_kernel_size % 2 == 0:
                median_kernel_size += 1
            gray = cv2.medianBlur(gray, int(median_kernel_size))
        mask_source = gray
        if roi is not None:
            x, y, w, h = self._normalize_roi(roi, gray.shape[1], gray.shape[0])
            roi_mask = np.zeros_like(gray)
            roi_mask[y:y + h, x:x + w] = gray[y:y + h, x:x + w]
            mask_source = roi_mask
        _, binary = cv2.threshold(mask_source, int(threshold), 255, cv2.THRESH_BINARY)
        moments = cv2.moments(binary)
        if moments["m00"] == 0:
            raise OpticalAxisError("阈值分割后没有有效光斑")
        cx = float(moments["m10"] / moments["m00"])
        cy = float(moments["m01"] / moments["m00"])
        return cx, cy, binary

    def compare_images(
        self,
        base_path: str,
        test_path: str,
        focal_length_mm: float,
        pixel_size_um: float,
        threshold: int = 128,
        median_kernel_size: int = 0,
        base_roi: ROI = None,
        test_roi: ROI = None,
        operator: str = "",
        camera_name: str = "",
        remark: str = "",
    ) -> OpticalAxisResult:
        if focal_length_mm is None or float(focal_length_mm) <= 0:
            raise OpticalAxisError("焦距必须为正数")
        if pixel_size_um is None or float(pixel_size_um) <= 0:
            raise OpticalAxisError("像元尺寸必须为正数")
        base = self.load_image(base_path)
        test = self.load_image(test_path)
        bcx, bcy, _ = self.analyze_centroid(base, threshold, median_kernel_size, base_roi)
        tcx, tcy, _ = self.analyze_centroid(test, threshold, median_kernel_size, test_roi)
        pixel_size_mm = float(pixel_size_um) / 1000.0
        base_angle_x = math.degrees(math.atan(bcx * pixel_size_mm / float(focal_length_mm)))
        base_angle_y = math.degrees(math.atan(bcy * pixel_size_mm / float(focal_length_mm)))
        test_angle_x = math.degrees(math.atan(tcx * pixel_size_mm / float(focal_length_mm)))
        test_angle_y = math.degrees(math.atan(tcy * pixel_size_mm / float(focal_length_mm)))
        difference = calculate_optical_difference(
            bcx,
            bcy,
            tcx,
            tcy,
            base_angle_x,
            base_angle_y,
            test_angle_x,
            test_angle_y,
        )
        return OpticalAxisResult(
            base_image_path=str(base_path),
            test_image_path=str(test_path),
            base_width=int(base.shape[1]),
            base_height=int(base.shape[0]),
            test_width=int(test.shape[1]),
            test_height=int(test.shape[0]),
            base_centroid_x=bcx,
            base_centroid_y=bcy,
            test_centroid_x=tcx,
            test_centroid_y=tcy,
            delta_x_pixels=difference.delta_x_pixels,
            delta_y_pixels=difference.delta_y_pixels,
            distance_pixels=difference.distance_pixels,
            focal_length_mm=float(focal_length_mm),
            pixel_size_um=float(pixel_size_um),
            angle_x_mrad=difference.angle_x_mrad,
            angle_y_mrad=difference.angle_y_mrad,
            threshold=int(threshold),
            median_kernel_size=int(median_kernel_size),
            base_roi_json=json.dumps(base_roi),
            test_roi_json=json.dumps(test_roi),
            operator=operator,
            camera_name=camera_name,
            remark=remark,
            base_focal_length=float(focal_length_mm),
            base_pixel_size=float(pixel_size_um),
            base_offset_x=base_angle_x,
            base_offset_y=base_angle_y,
            test_focal_length=float(focal_length_mm),
            test_pixel_size=float(pixel_size_um),
            test_offset_x=test_angle_x,
            test_offset_y=test_angle_y,
        )

    def save_image_copy(self, source_path: str, image_dir: Path, prefix: str) -> str:
        image_dir.mkdir(parents=True, exist_ok=True)
        src = Path(source_path)
        target = image_dir / "{}_{}_{}".format(prefix, datetime.now().strftime("%Y%m%d_%H%M%S_%f"), src.name)
        data = src.read_bytes()
        target.write_bytes(data)
        return str(target)

    def _normalize_roi(self, roi, width: int, height: int):
        x, y, w, h = [int(v) for v in roi]
        x = max(0, min(x, width - 1))
        y = max(0, min(y, height - 1))
        w = max(1, min(w, width - x))
        h = max(1, min(h, height - y))
        return x, y, w, h
