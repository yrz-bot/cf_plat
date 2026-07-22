import json
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from plat_optics.domain.models import CommandResult, OpticalAxisResult
from plat_optics.domain.optical_results import normalize_optical_row, optical_difference_from_row
from plat_optics.storage.database import Database


def _pdf_font_name() -> str:
    try:
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont

        for font_path in (
            Path("C:/Windows/Fonts/simsun.ttc"),
            Path("C:/Windows/Fonts/msyh.ttc"),
            Path("C:/Windows/Fonts/simhei.ttf"),
        ):
            if font_path.exists():
                pdfmetrics.registerFont(TTFont("PLATChinese", str(font_path)))
                return "PLATChinese"
    except Exception:
        pass
    return "Helvetica"


class SerialLogRepository:
    def __init__(self, database: Database, endpoints, limit: int = 1000) -> None:
        self.database = database
        self.endpoints = endpoints
        self.limit = limit

    def add(self, result: CommandResult) -> int:
        endpoint = self.endpoints[result.device_key]
        conn = self.database.connect()
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO serial_logs (
                timestamp, device_key, device_name, endpoint, command_key, command_label,
                params_json, request_hex, response_hex, success, message
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                result.timestamp.isoformat(sep=" ", timespec="seconds"),
                result.device_key,
                result.device_name,
                endpoint.endpoint_label,
                result.command_key,
                result.command_label,
                json.dumps(result.params, ensure_ascii=False),
                result.request_hex,
                result.response_hex,
                1 if result.success else 0,
                result.message,
            ),
        )
        log_id = cur.lastrowid
        cur.execute(
            """
            DELETE FROM serial_logs WHERE id IN (
                SELECT id FROM serial_logs ORDER BY id DESC LIMIT -1 OFFSET ?
            )
            """,
            (self.limit,),
        )
        conn.commit()
        conn.close()
        return int(log_id)

    def _where(self, device_key: str = None, endpoint: str = None, start_time: str = None, end_time: str = None) -> Tuple[str, list]:
        clauses = []
        params = []
        if device_key:
            clauses.append("device_key=?")
            params.append(device_key)
        if endpoint:
            clauses.append("endpoint=?")
            params.append(endpoint)
        if start_time:
            clauses.append("timestamp>=?")
            params.append(start_time)
        if end_time:
            clauses.append("timestamp<=?")
            params.append(end_time)
        return (" WHERE " + " AND ".join(clauses)) if clauses else "", params

    def list(
        self,
        device_key: str = None,
        endpoint: str = None,
        start_time: str = None,
        end_time: str = None,
        limit: int = 200,
        offset: int = 0,
    ) -> List[Dict]:
        conn = self.database.connect()
        cur = conn.cursor()
        where, params = self._where(device_key, endpoint, start_time, end_time)
        query = "SELECT * FROM serial_logs{} ORDER BY id DESC".format(where)
        if limit is None:
            cur.execute(query, params)
        else:
            cur.execute(query + " LIMIT ? OFFSET ?", params + [int(limit), int(offset)])
        rows = [dict(row) for row in cur.fetchall()]
        conn.close()
        return rows

    def count(self, device_key: str = None, endpoint: str = None, start_time: str = None, end_time: str = None) -> int:
        conn = self.database.connect()
        cur = conn.cursor()
        where, params = self._where(device_key, endpoint, start_time, end_time)
        cur.execute("SELECT COUNT(*) FROM serial_logs{}".format(where), params)
        value = int(cur.fetchone()[0])
        conn.close()
        return value

    def endpoint_labels(self, device_key: str = None) -> List[str]:
        conn = self.database.connect()
        cur = conn.cursor()
        if device_key:
            cur.execute("SELECT DISTINCT endpoint FROM serial_logs WHERE device_key=? ORDER BY endpoint", (device_key,))
        else:
            cur.execute("SELECT DISTINCT endpoint FROM serial_logs ORDER BY endpoint")
        rows = [row[0] for row in cur.fetchall() if row[0]]
        conn.close()
        return rows

    def delete(self, log_id: int) -> bool:
        conn = self.database.connect()
        cur = conn.cursor()
        cur.execute("DELETE FROM serial_logs WHERE id=?", (log_id,))
        ok = cur.rowcount > 0
        conn.commit()
        conn.close()
        return ok

    def clear(self) -> int:
        conn = self.database.connect()
        cur = conn.cursor()
        cur.execute("DELETE FROM serial_logs")
        count = cur.rowcount
        conn.commit()
        conn.close()
        return int(count)

    def export_excel(self, path: Path, rows: Optional[List[Dict]] = None) -> None:
        from openpyxl import Workbook

        rows = rows if rows is not None else self.list(limit=1000)
        wb = Workbook()
        ws = wb.active
        ws.title = "串口操作日志"
        headers = ["ID", "时间", "设备", "端点", "命令", "请求HEX", "响应HEX", "成功", "消息"]
        ws.append(headers)
        for row in rows:
            ws.append([
                row.get("id"), row.get("timestamp"), row.get("device_name"), row.get("endpoint"),
                row.get("command_label"), row.get("request_hex"), row.get("response_hex"),
                "是" if row.get("success") else "否", row.get("message"),
            ])
        wb.save(str(path))

    def export_pdf(self, path: Path, rows: Optional[List[Dict]] = None) -> None:
        from reportlab.lib.pagesizes import A4
        from reportlab.pdfgen import canvas

        rows = rows if rows is not None else self.list(limit=200)
        pdf = canvas.Canvas(str(path), pagesize=A4)
        width, height = A4
        y = height - 40
        pdf.setFont("Helvetica", 10)
        pdf.drawString(40, y, "Serial Command Logs")
        y -= 24
        for row in rows[:80]:
            text = "#{id} {timestamp} {device_name} {command_label} {success} {message}".format(**row)
            pdf.drawString(40, y, text[:110])
            y -= 14
            if y < 40:
                pdf.showPage()
                pdf.setFont("Helvetica", 10)
                y = height - 40
        pdf.save()


class OpticalAxisRepository:
    def __init__(self, database: Database) -> None:
        self.database = database

    def add(self, result: OpticalAxisResult) -> int:
        conn = self.database.connect()
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO optical_axis_tests (
                timestamp, operator, camera_name, base_image_path, test_image_path,
                base_width, base_height, test_width, test_height,
                base_centroid_x, base_centroid_y, test_centroid_x, test_centroid_y,
                delta_x_pixels, delta_y_pixels, distance_pixels,
                focal_length_mm, pixel_size_um, angle_x_mrad, angle_y_mrad,
                threshold, median_kernel_size, base_roi_json, test_roi_json, remark,
                base_camera_id, base_camera_name, test_camera_id, test_camera_name,
                base_focal_length, base_pixel_size, base_offset_x, base_offset_y,
                test_focal_length, test_pixel_size, test_offset_x, test_offset_y
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                datetime.now().isoformat(sep=" ", timespec="seconds"),
                result.operator,
                result.camera_name,
                result.base_image_path,
                result.test_image_path,
                result.base_width,
                result.base_height,
                result.test_width,
                result.test_height,
                result.base_centroid_x,
                result.base_centroid_y,
                result.test_centroid_x,
                result.test_centroid_y,
                result.delta_x_pixels,
                result.delta_y_pixels,
                result.distance_pixels,
                result.focal_length_mm,
                result.pixel_size_um,
                result.angle_x_mrad,
                result.angle_y_mrad,
                result.threshold,
                result.median_kernel_size,
                result.base_roi_json,
                result.test_roi_json,
                result.remark,
                result.base_camera_id,
                result.base_camera_name,
                result.test_camera_id,
                result.test_camera_name,
                result.base_focal_length,
                result.base_pixel_size,
                result.base_offset_x,
                result.base_offset_y,
                result.test_focal_length,
                result.test_pixel_size,
                result.test_offset_x,
                result.test_offset_y,
            ),
        )
        record_id = cur.lastrowid
        conn.commit()
        conn.close()
        return int(record_id)

    def update(self, record_id: int, result: OpticalAxisResult) -> bool:
        conn = self.database.connect()
        cur = conn.cursor()
        cur.execute(
            """
            UPDATE optical_axis_tests SET
                operator=?, camera_name=?, base_image_path=?, test_image_path=?,
                base_width=?, base_height=?, test_width=?, test_height=?,
                base_centroid_x=?, base_centroid_y=?, test_centroid_x=?, test_centroid_y=?,
                delta_x_pixels=?, delta_y_pixels=?, distance_pixels=?,
                focal_length_mm=?, pixel_size_um=?, angle_x_mrad=?, angle_y_mrad=?,
                threshold=?, median_kernel_size=?, base_roi_json=?, test_roi_json=?, remark=?,
                base_camera_id=?, base_camera_name=?, test_camera_id=?, test_camera_name=?,
                base_focal_length=?, base_pixel_size=?, base_offset_x=?, base_offset_y=?,
                test_focal_length=?, test_pixel_size=?, test_offset_x=?, test_offset_y=?
            WHERE id=?
            """,
            (
                result.operator,
                result.camera_name,
                result.base_image_path,
                result.test_image_path,
                result.base_width,
                result.base_height,
                result.test_width,
                result.test_height,
                result.base_centroid_x,
                result.base_centroid_y,
                result.test_centroid_x,
                result.test_centroid_y,
                result.delta_x_pixels,
                result.delta_y_pixels,
                result.distance_pixels,
                result.focal_length_mm,
                result.pixel_size_um,
                result.angle_x_mrad,
                result.angle_y_mrad,
                result.threshold,
                result.median_kernel_size,
                result.base_roi_json,
                result.test_roi_json,
                result.remark,
                result.base_camera_id,
                result.base_camera_name,
                result.test_camera_id,
                result.test_camera_name,
                result.base_focal_length,
                result.base_pixel_size,
                result.base_offset_x,
                result.base_offset_y,
                result.test_focal_length,
                result.test_pixel_size,
                result.test_offset_x,
                result.test_offset_y,
                record_id,
            ),
        )
        ok = cur.rowcount > 0
        conn.commit()
        conn.close()
        return ok

    def update_remark(self, record_id: int, remark: str) -> bool:
        conn = self.database.connect()
        cur = conn.cursor()
        cur.execute("UPDATE optical_axis_tests SET remark=? WHERE id=?", (remark, record_id))
        ok = cur.rowcount > 0
        conn.commit()
        conn.close()
        return ok

    def _where(self, start_time: str = None, end_time: str = None) -> Tuple[str, list]:
        clauses = []
        params = []
        if start_time:
            clauses.append("timestamp>=?")
            params.append(start_time)
        if end_time:
            clauses.append("timestamp<=?")
            params.append(end_time)
        return (" WHERE " + " AND ".join(clauses)) if clauses else "", params

    def list(self, start_time: str = None, end_time: str = None, limit: int = 200, offset: int = 0) -> List[Dict]:
        conn = self.database.connect()
        cur = conn.cursor()
        where, params = self._where(start_time, end_time)
        query = "SELECT * FROM optical_axis_tests{} ORDER BY id DESC".format(where)
        if limit is None:
            cur.execute(query, params)
        else:
            cur.execute(query + " LIMIT ? OFFSET ?", params + [int(limit), int(offset)])
        rows = [normalize_optical_row(dict(row)) for row in cur.fetchall()]
        conn.close()
        return rows

    def count(self, start_time: str = None, end_time: str = None) -> int:
        conn = self.database.connect()
        cur = conn.cursor()
        where, params = self._where(start_time, end_time)
        cur.execute("SELECT COUNT(*) FROM optical_axis_tests{}".format(where), params)
        value = int(cur.fetchone()[0])
        conn.close()
        return value

    def delete(self, record_id: int) -> bool:
        conn = self.database.connect()
        cur = conn.cursor()
        cur.execute("SELECT base_image_path, test_image_path FROM optical_axis_tests WHERE id=?", (record_id,))
        row = cur.fetchone()
        cur.execute("DELETE FROM optical_axis_tests WHERE id=?", (record_id,))
        ok = cur.rowcount > 0
        conn.commit()
        conn.close()
        if row:
            for value in (row["base_image_path"], row["test_image_path"]):
                try:
                    path = Path(value)
                    if path.exists():
                        path.unlink()
                except Exception:
                    pass
        return ok

    def export_excel(self, path: Path, rows: Optional[List[Dict]] = None) -> None:
        from openpyxl import Workbook

        rows = rows if rows is not None else self.list(limit=1000)
        wb = Workbook()
        ws = wb.active
        ws.title = "光轴一致性测试"
        headers = ["ID", "时间", "操作员", "光轴偏移角度X(°)", "光轴偏移角度Y(°)", "基准相机", "测试相机", "基准质心X", "基准质心Y", "测试质心X", "测试质心Y", "像素差X", "像素差Y", "角度X(mrad)", "角度Y(mrad)", "备注"]
        ws.append(headers)
        for source_row in rows:
            row = normalize_optical_row(source_row)
            difference = optical_difference_from_row(row)
            if difference.valid:
                final_offset_x = difference.angle_x_deg
                final_offset_y = difference.angle_y_deg
                delta_x = difference.delta_x_pixels
                delta_y = difference.delta_y_pixels
                angle_x_mrad = difference.angle_x_mrad
                angle_y_mrad = difference.angle_y_mrad
            elif difference.status == "incomplete":
                final_offset_x = final_offset_y = None
                delta_x = delta_y = angle_x_mrad = angle_y_mrad = None
            else:
                final_offset_x = final_offset_y = "无效"
                delta_x = delta_y = angle_x_mrad = angle_y_mrad = "无效"
            ws.append([row.get("id"), row.get("timestamp"), row.get("operator"), final_offset_x, final_offset_y, self._base_camera_name(row), self._test_camera_name(row), row.get("base_centroid_x"), row.get("base_centroid_y"), row.get("test_centroid_x"), row.get("test_centroid_y"), delta_x, delta_y, angle_x_mrad, angle_y_mrad, row.get("remark")])
        wb.save(str(path))

    def export_pdf(self, path: Path, rows: Optional[List[Dict]] = None) -> None:
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.utils import ImageReader
        from reportlab.pdfgen import canvas

        rows = rows if rows is not None else self.list(limit=200)
        pdf = canvas.Canvas(str(path), pagesize=A4)
        width, height = A4
        font_name = _pdf_font_name()
        for index, source_row in enumerate(rows):
            row = normalize_optical_row(source_row)
            difference = optical_difference_from_row(row)
            if index:
                pdf.showPage()
            y = height - 42
            pdf.setFont(font_name, 16)
            pdf.drawString(40, y, "光轴一致性测试报告")
            pdf.setFont(font_name, 9)
            pdf.drawRightString(width - 40, y, "记录 #{}".format(row.get("id", "")))
            y -= 28
            if difference.valid:
                pixel_offset = "X: {}, Y: {}, 距离: {}".format(
                    self._fmt(difference.delta_x_pixels, 3),
                    self._fmt(difference.delta_y_pixels, 3),
                    self._fmt(difference.distance_pixels, 3),
                )
                angle_offset = "X: {} mrad, Y: {} mrad".format(
                    self._fmt(difference.angle_x_mrad, 3),
                    self._fmt(difference.angle_y_mrad, 3),
                )
            elif difference.status == "incomplete":
                pixel_offset = angle_offset = "未完成"
            else:
                pixel_offset = angle_offset = "无效（{}）".format(difference.reason)
            fields = [
                ("测试时间", row.get("timestamp")),
                ("操作员", row.get("operator")),
                ("基准相机", self._base_camera_name(row)),
                ("测试相机", self._test_camera_name(row)),
                ("基准质心", "X: {}, Y: {}".format(self._fmt(row.get("base_centroid_x"), 2), self._fmt(row.get("base_centroid_y"), 2))),
                ("测试质心", "X: {}, Y: {}".format(self._fmt(row.get("test_centroid_x"), 2), self._fmt(row.get("test_centroid_y"), 2))),
                ("像素偏移", pixel_offset),
                ("角度偏移", angle_offset),
                ("基准参数", "焦距 {} mm, 像元 {} um".format(self._fmt(row.get("base_focal_length"), 3), self._fmt(row.get("base_pixel_size"), 3))),
                ("测试参数", "焦距 {} mm, 像元 {} um".format(self._fmt(row.get("test_focal_length") or row.get("focal_length_mm"), 3), self._fmt(row.get("test_pixel_size") or row.get("pixel_size_um"), 3))),
                ("阈值/滤波", "{} / {}".format(row.get("threshold"), row.get("median_kernel_size"))),
                ("备注", row.get("remark") or ""),
            ]
            pdf.setFont(font_name, 10)
            for label, value in fields:
                pdf.drawString(46, y, "{}：{}".format(label, value if value is not None else ""))
                y -= 18
            y -= 8
            image_y = y - 220
            self._draw_pdf_image(pdf, ImageReader, row.get("base_image_path"), 46, image_y, 235, 180, font_name, "基准图像")
            self._draw_pdf_image(pdf, ImageReader, row.get("test_image_path"), 316, image_y, 235, 180, font_name, "测试图像")
        pdf.save()

    @staticmethod
    def _fmt(value, decimals: int) -> str:
        if value in (None, ""):
            return "-"
        return "{:.{}f}".format(float(value), decimals)

    @staticmethod
    def _base_camera_name(row: Dict) -> str:
        return row.get("base_camera_name") or row.get("camera_name") or "-"

    @staticmethod
    def _test_camera_name(row: Dict) -> str:
        if row.get("test_camera_name"):
            return row.get("test_camera_name")
        if row.get("test_image_path"):
            return row.get("camera_name") or "-"
        return "未完成"

    @staticmethod
    def _draw_pdf_image(pdf, image_reader_class, image_path, x, y, w, h, font_name, title) -> None:
        pdf.setFont(font_name, 10)
        pdf.drawString(x, y + h + 10, title)
        try:
            if image_path and Path(image_path).exists():
                pdf.drawImage(image_reader_class(str(image_path)), x, y, width=w, height=h, preserveAspectRatio=True, anchor="c")
                return
        except Exception:
            pass
        pdf.rect(x, y, w, h)
        pdf.drawCentredString(x + w / 2, y + h / 2, "无图像")
