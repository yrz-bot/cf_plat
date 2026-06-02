import sqlite3
from pathlib import Path


class Database:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def initialize(self) -> None:
        conn = self.connect()
        cur = conn.cursor()
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS serial_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                device_key TEXT NOT NULL,
                device_name TEXT NOT NULL,
                endpoint TEXT NOT NULL,
                command_key TEXT NOT NULL,
                command_label TEXT NOT NULL,
                params_json TEXT,
                request_hex TEXT,
                response_hex TEXT,
                success INTEGER NOT NULL,
                message TEXT
            )
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS optical_axis_tests (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                operator TEXT,
                camera_name TEXT,
                base_image_path TEXT,
                test_image_path TEXT,
                base_width INTEGER,
                base_height INTEGER,
                test_width INTEGER,
                test_height INTEGER,
                base_centroid_x REAL,
                base_centroid_y REAL,
                test_centroid_x REAL,
                test_centroid_y REAL,
                delta_x_pixels REAL,
                delta_y_pixels REAL,
                distance_pixels REAL,
                focal_length_mm REAL,
                pixel_size_um REAL,
                angle_x_mrad REAL,
                angle_y_mrad REAL,
                threshold INTEGER,
                median_kernel_size INTEGER,
                base_roi_json TEXT,
                test_roi_json TEXT,
                remark TEXT
            )
            """
        )
        cur.execute("CREATE INDEX IF NOT EXISTS idx_serial_logs_timestamp ON serial_logs(timestamp)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_optical_axis_timestamp ON optical_axis_tests(timestamp)")
        for column, column_type in {
            "base_camera_id": "INTEGER",
            "base_camera_name": "TEXT",
            "test_camera_id": "INTEGER",
            "test_camera_name": "TEXT",
            "base_focal_length": "REAL",
            "base_pixel_size": "REAL",
            "base_offset_x": "REAL",
            "base_offset_y": "REAL",
            "test_focal_length": "REAL",
            "test_pixel_size": "REAL",
            "test_offset_x": "REAL",
            "test_offset_y": "REAL",
        }.items():
            try:
                cur.execute("ALTER TABLE optical_axis_tests ADD COLUMN {} {}".format(column, column_type))
            except sqlite3.OperationalError:
                pass
        conn.commit()
        conn.close()
