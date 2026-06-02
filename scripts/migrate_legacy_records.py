"""Best-effort migration from legacy SQLite records into the PySide desktop DB.

The legacy BS version appeared in multiple schema variants. This script only
copies columns that can be mapped safely into the new tables and leaves unknown
legacy fields untouched.
"""

import argparse
import json
import sqlite3
from datetime import datetime
from pathlib import Path


SERIAL_COLUMNS = [
    "timestamp",
    "device_key",
    "device_name",
    "endpoint",
    "command_key",
    "command_label",
    "params_json",
    "request_hex",
    "response_hex",
    "success",
    "message",
]

OPTICAL_COLUMNS = [
    "timestamp",
    "operator",
    "camera_name",
    "base_image_path",
    "test_image_path",
    "base_width",
    "base_height",
    "test_width",
    "test_height",
    "base_centroid_x",
    "base_centroid_y",
    "test_centroid_x",
    "test_centroid_y",
    "delta_x_pixels",
    "delta_y_pixels",
    "distance_pixels",
    "focal_length_mm",
    "pixel_size_um",
    "angle_x_mrad",
    "angle_y_mrad",
    "threshold",
    "median_kernel_size",
    "base_roi_json",
    "test_roi_json",
    "remark",
    "base_camera_id",
    "base_camera_name",
    "test_camera_id",
    "test_camera_name",
    "base_focal_length",
    "base_pixel_size",
    "base_offset_x",
    "base_offset_y",
    "test_focal_length",
    "test_pixel_size",
    "test_offset_x",
    "test_offset_y",
]


def table_columns(conn, table_name):
    return {row[1] for row in conn.execute("PRAGMA table_info({})".format(table_name)).fetchall()}


def table_exists(conn, table_name):
    row = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name=?", (table_name,)).fetchone()
    return row is not None


def initialize_target(conn):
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
            remark TEXT,
            base_camera_id INTEGER,
            base_camera_name TEXT,
            test_camera_id INTEGER,
            test_camera_name TEXT,
            base_focal_length REAL,
            base_pixel_size REAL,
            base_offset_x REAL,
            base_offset_y REAL,
            test_focal_length REAL,
            test_pixel_size REAL,
            test_offset_x REAL,
            test_offset_y REAL
        )
        """
    )
    conn.commit()


def copy_table(source, target, source_table, target_table, columns, defaults):
    if not table_exists(source, source_table):
        return 0
    source_columns = table_columns(source, source_table)
    rows = source.execute("SELECT * FROM {}".format(source_table)).fetchall()
    count = 0
    for row in rows:
        data = dict(row)
        values = []
        for column in columns:
            value = data.get(column) if column in source_columns else defaults.get(column)
            values.append(value)
        placeholders = ", ".join(["?"] * len(columns))
        target.execute(
            "INSERT INTO {} ({}) VALUES ({})".format(target_table, ", ".join(columns), placeholders),
            values,
        )
        count += 1
    target.commit()
    return count


def migrate(legacy_db: Path, target_db: Path):
    source = sqlite3.connect(str(legacy_db))
    source.row_factory = sqlite3.Row
    target_db.parent.mkdir(parents=True, exist_ok=True)
    target = sqlite3.connect(str(target_db))
    target.row_factory = sqlite3.Row
    initialize_target(target)
    now = datetime.now().isoformat(sep=" ", timespec="seconds")
    serial_defaults = {
        "timestamp": now,
        "device_key": "legacy",
        "device_name": "旧版设备",
        "endpoint": "legacy",
        "command_key": "legacy",
        "command_label": "旧版指令",
        "params_json": json.dumps({}, ensure_ascii=False),
        "request_hex": "",
        "response_hex": "",
        "success": 1,
        "message": "legacy import",
    }
    optical_defaults = {
        "timestamp": now,
        "operator": "",
        "camera_name": "旧版相机",
        "base_roi_json": "null",
        "test_roi_json": "null",
    }
    serial_count = copy_table(source, target, "serial_logs", "serial_logs", SERIAL_COLUMNS, serial_defaults)
    optical_count = copy_table(source, target, "optical_axis_tests", "optical_axis_tests", OPTICAL_COLUMNS, optical_defaults)
    if optical_count == 0:
        optical_count = copy_table(source, target, "test_records", "optical_axis_tests", OPTICAL_COLUMNS, optical_defaults)
    source.close()
    target.close()
    return serial_count, optical_count


def main():
    parser = argparse.ArgumentParser(description="Migrate legacy PLAT_Optics SQLite records.")
    parser.add_argument("--legacy-db", required=True, type=Path)
    parser.add_argument("--target-db", default=Path("data/records.db"), type=Path)
    args = parser.parse_args()
    serial_count, optical_count = migrate(args.legacy_db, args.target_db)
    print("Migrated serial logs: {}".format(serial_count))
    print("Migrated optical records: {}".format(optical_count))


if __name__ == "__main__":
    main()
