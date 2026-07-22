import math
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from openpyxl import load_workbook

from plat_optics.domain.models import OpticalAxisResult
from plat_optics.domain.optical_results import (
    calculate_optical_difference,
    normalize_optical_row,
)
from plat_optics.storage.database import Database
from plat_optics.storage.repositories import OpticalAxisRepository
from plat_optics.ui.views.optical_axis_view import OpticalAxisView
from plat_optics.ui.views.records_view import RecordsView


def optical_result(
    base_centroid_x=100.0,
    base_centroid_y=100.0,
    test_centroid_x=110.0,
    test_centroid_y=90.0,
    base_offset_x=1.0,
    base_offset_y=2.0,
    test_offset_x=1.5,
    test_offset_y=1.5,
    stored_angle_x_mrad=999.0,
    stored_angle_y_mrad=999.0,
):
    return OpticalAxisResult(
        base_image_path="missing-base.png",
        test_image_path="missing-test.png",
        base_width=1280,
        base_height=1024,
        test_width=1280,
        test_height=1024,
        base_centroid_x=base_centroid_x,
        base_centroid_y=base_centroid_y,
        test_centroid_x=test_centroid_x,
        test_centroid_y=test_centroid_y,
        delta_x_pixels=999.0,
        delta_y_pixels=999.0,
        distance_pixels=999.0,
        focal_length_mm=50.0,
        pixel_size_um=3.45,
        angle_x_mrad=stored_angle_x_mrad,
        angle_y_mrad=stored_angle_y_mrad,
        threshold=128,
        median_kernel_size=0,
        base_roi_json="null",
        test_roi_json="null",
        operator="tester",
        base_focal_length=50.0,
        base_pixel_size=3.45,
        base_offset_x=base_offset_x,
        base_offset_y=base_offset_y,
        test_focal_length=50.0,
        test_pixel_size=3.45,
        test_offset_x=test_offset_x,
        test_offset_y=test_offset_y,
    )


class OpticalDifferenceTests(unittest.TestCase):
    def test_relative_result_uses_test_minus_base_for_pixels_and_angles(self):
        result = calculate_optical_difference(10, 20, 14, 15, 1.0, -2.0, 1.5, -1.0)

        self.assertTrue(result.valid)
        self.assertEqual(result.delta_x_pixels, 4.0)
        self.assertEqual(result.delta_y_pixels, -5.0)
        self.assertAlmostEqual(result.distance_pixels, math.sqrt(41.0))
        self.assertEqual(result.angle_x_deg, 0.5)
        self.assertEqual(result.angle_y_deg, 1.0)
        self.assertAlmostEqual(result.angle_x_mrad, math.radians(0.5) * 1000.0)
        self.assertAlmostEqual(result.angle_y_mrad, math.radians(1.0) * 1000.0)

    def test_missing_and_legacy_negative_centroids_are_invalid(self):
        source = {
            "test_image_path": "test.png",
            "base_centroid_x": -1.0,
            "base_centroid_y": -1.0,
            "test_centroid_x": -1.0,
            "test_centroid_y": -1.0,
            "base_offset_x": 1.0,
            "base_offset_y": 1.0,
            "test_offset_x": 1.0,
            "test_offset_y": 1.0,
            "angle_x_mrad": 0.0,
            "angle_y_mrad": 0.0,
        }

        normalized = normalize_optical_row(source)

        self.assertEqual(source["base_centroid_x"], -1.0)
        self.assertEqual(normalized["optical_result_status"], "invalid")
        self.assertEqual(normalized["optical_result_reason"], "质心缺失")
        self.assertIsNone(normalized["base_centroid_x"])
        self.assertIsNone(normalized["delta_x_pixels"])
        self.assertIsNone(normalized["angle_x_mrad"])

    def test_page_and_record_helpers_use_same_angle_difference(self):
        base = {"centroid_x": 10.0, "centroid_y": 20.0, "angle_x_deg": 1.0, "angle_y_deg": 2.0}
        test = {"centroid_x": 14.0, "centroid_y": 18.0, "angle_x_deg": 1.5, "angle_y_deg": 1.0}
        view = SimpleNamespace(base_data=base, test_data=test)
        row = {
            "test_image_path": "test.png",
            "base_centroid_x": 10.0,
            "base_centroid_y": 20.0,
            "test_centroid_x": 14.0,
            "test_centroid_y": 18.0,
            "base_offset_x": 1.0,
            "base_offset_y": 2.0,
            "test_offset_x": 1.5,
            "test_offset_y": 1.0,
        }

        self.assertEqual(OpticalAxisView._angle_difference(view, "angle_x_deg"), "0.500")
        self.assertEqual(OpticalAxisView._angle_difference(view, "angle_y_deg"), "-1.000")
        self.assertEqual(RecordsView._final_optical_offset(row), "X: 0.5000°, Y: -1.0000°")

    def test_workflow_build_result_persists_canonical_difference(self):
        base = {
            "image_path": "base.png", "width": 100, "height": 80,
            "centroid_x": 10.0, "centroid_y": 20.0,
            "pixel_size": 3.45, "focal_length": 50.0,
            "angle_x_deg": 1.0, "angle_y_deg": 2.0,
            "camera_id": 1, "camera_name": "base", "roi": None,
        }
        test = {
            "image_path": "test.png", "width": 100, "height": 80,
            "centroid_x": 14.0, "centroid_y": 18.0,
            "pixel_size": 3.45, "focal_length": 50.0,
            "angle_x_deg": 1.5, "angle_y_deg": 1.0,
            "camera_id": 2, "camera_name": "test", "roi": None,
        }
        view = SimpleNamespace(
            base_data=base,
            test_data=test,
            threshold_spin=SimpleNamespace(value=lambda: 128),
            median_spin=SimpleNamespace(value=lambda: 0),
            operator="tester",
            remark=SimpleNamespace(toPlainText=lambda: ""),
        )

        result = OpticalAxisView._build_result(view)

        self.assertEqual(result.delta_x_pixels, 4.0)
        self.assertEqual(result.delta_y_pixels, -2.0)
        self.assertAlmostEqual(result.angle_x_mrad, math.radians(0.5) * 1000.0)
        self.assertAlmostEqual(result.angle_y_mrad, math.radians(-1.0) * 1000.0)

    def test_workflow_build_result_keeps_missing_centroid_invalid(self):
        base = {
            "image_path": "base.png", "width": 100, "height": 80,
            "centroid_x": None, "centroid_y": None,
            "pixel_size": 3.45, "focal_length": 50.0,
            "angle_x_deg": None, "angle_y_deg": None,
            "camera_id": 1, "camera_name": "base", "roi": None,
        }
        test = {
            "image_path": "test.png", "width": 100, "height": 80,
            "centroid_x": 14.0, "centroid_y": 18.0,
            "pixel_size": 3.45, "focal_length": 50.0,
            "angle_x_deg": 1.5, "angle_y_deg": 1.0,
            "camera_id": 2, "camera_name": "test", "roi": None,
        }
        view = SimpleNamespace(
            base_data=base,
            test_data=test,
            threshold_spin=SimpleNamespace(value=lambda: 128),
            median_spin=SimpleNamespace(value=lambda: 0),
            operator="tester",
            remark=SimpleNamespace(toPlainText=lambda: ""),
        )

        result = OpticalAxisView._build_result(view)

        self.assertIsNone(result.base_centroid_x)
        self.assertIsNone(result.delta_x_pixels)
        self.assertIsNone(result.distance_pixels)
        self.assertIsNone(result.angle_x_mrad)


class OpticalRepositoryNormalizationTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database = Database(Path(self.temp_dir.name) / "records.db")
        self.database.initialize()
        self.repository = OpticalAxisRepository(self.database)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_historical_record_is_recalculated_on_read_without_database_rewrite(self):
        record_id = self.repository.add(optical_result())

        row = self.repository.list(limit=None)[0]
        self.assertEqual(row["id"], record_id)
        self.assertEqual(row["final_angle_x_deg"], 0.5)
        self.assertEqual(row["final_angle_y_deg"], -0.5)
        self.assertEqual(row["delta_x_pixels"], 10.0)
        self.assertEqual(row["delta_y_pixels"], -10.0)
        self.assertAlmostEqual(row["angle_x_mrad"], math.radians(0.5) * 1000.0)

        conn = self.database.connect()
        raw = conn.execute(
            "SELECT angle_x_mrad, delta_x_pixels FROM optical_axis_tests WHERE id=?",
            (record_id,),
        ).fetchone()
        conn.close()
        self.assertEqual(raw["angle_x_mrad"], 999.0)
        self.assertEqual(raw["delta_x_pixels"], 999.0)

    def test_excel_and_pdf_exports_use_normalized_values(self):
        self.repository.add(optical_result())
        rows = self.repository.list(limit=None)
        xlsx_path = Path(self.temp_dir.name) / "optical.xlsx"
        pdf_path = Path(self.temp_dir.name) / "optical.pdf"

        self.repository.export_excel(xlsx_path, rows)
        self.repository.export_pdf(pdf_path, rows)

        worksheet = load_workbook(xlsx_path, data_only=True).active
        self.assertEqual(worksheet.cell(2, 4).value, 0.5)
        self.assertEqual(worksheet.cell(2, 5).value, -0.5)
        self.assertEqual(worksheet.cell(2, 12).value, 10.0)
        self.assertEqual(worksheet.cell(2, 13).value, -10.0)
        self.assertAlmostEqual(worksheet.cell(2, 14).value, math.radians(0.5) * 1000.0)
        self.assertTrue(pdf_path.exists())
        self.assertGreater(pdf_path.stat().st_size, 0)

    def test_invalid_historical_record_exports_explicit_invalid_values(self):
        self.repository.add(
            optical_result(
                base_centroid_x=-1.0,
                base_centroid_y=-1.0,
                test_centroid_x=-1.0,
                test_centroid_y=-1.0,
                base_offset_x=1.0,
                base_offset_y=1.0,
                test_offset_x=1.0,
                test_offset_y=1.0,
                stored_angle_x_mrad=0.0,
                stored_angle_y_mrad=0.0,
            )
        )
        rows = self.repository.list(limit=None)
        xlsx_path = Path(self.temp_dir.name) / "invalid.xlsx"

        self.repository.export_excel(xlsx_path, rows)

        worksheet = load_workbook(xlsx_path, data_only=True).active
        for column in (4, 5, 12, 13, 14, 15):
            self.assertEqual(worksheet.cell(2, column).value, "无效")


if __name__ == "__main__":
    unittest.main()
