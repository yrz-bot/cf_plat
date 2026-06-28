import json
import shutil
from pathlib import Path
from typing import Any, Dict, Mapping

from plat_optics.domain.errors import ConfigError
from plat_optics.domain.models import SerialEndpoint
from plat_optics.utils import paths
from plat_optics.utils.paths import default_config_dir, resolve_runtime_path


class ConfigService:
    def __init__(self, config_dir: Path = None) -> None:
        self.config_dir = Path(config_dir) if config_dir is not None else default_config_dir()
        self._seed_missing_configs = config_dir is None
        self._app_config: Dict[str, Any] = {}
        self._devices_config: Dict[str, Any] = {}
        self._camera_config: Dict[str, Any] = {}
        self._motion_positions_config: Dict[str, Any] = {}
        self._rail_motor_config: Dict[str, Any] = {}

    @property
    def app_config_path(self) -> Path:
        return self.config_dir / "app.json"

    @property
    def devices_config_path(self) -> Path:
        return self.config_dir / "devices.json"

    @property
    def camera_config_path(self) -> Path:
        return self.config_dir / "camera.json"

    @property
    def motion_positions_config_path(self) -> Path:
        return self.config_dir / "motion_positions.json"

    @property
    def rail_motor_config_path(self) -> Path:
        return self.config_dir / "rail_motor.json"

    def reload(self) -> None:
        if self._seed_missing_configs:
            self._ensure_default_config_files()
        self._app_config = self._load_json(self.app_config_path)
        self._devices_config = self._load_json(self.devices_config_path)
        self._camera_config = self._load_json(self.camera_config_path)
        self._motion_positions_config = self._load_json(self.motion_positions_config_path)
        self._rail_motor_config = self._load_json(self.rail_motor_config_path)
        self._validate_app(self._app_config)
        self._validate_devices(self._devices_config)
        self._validate_camera(self._camera_config)
        self._validate_motion_positions(self._motion_positions_config)
        self._validate_rail_motor(self._rail_motor_config)

    def app_config(self) -> Dict[str, Any]:
        if not self._app_config:
            self.reload()
        return dict(self._app_config)

    def devices_config(self) -> Dict[str, Any]:
        if not self._devices_config:
            self.reload()
        return dict(self._devices_config)

    def camera_config(self) -> Dict[str, Any]:
        if not self._camera_config:
            self.reload()
        return dict(self._camera_config)

    def motion_positions_config(self) -> Dict[str, Any]:
        if not self._motion_positions_config:
            self.reload()
        return json.loads(json.dumps(self._motion_positions_config))

    def rail_motor_config(self) -> Dict[str, Any]:
        if not self._rail_motor_config:
            self.reload()
        return json.loads(json.dumps(self._rail_motor_config))

    def serial_endpoints(self) -> Dict[str, SerialEndpoint]:
        data = self.devices_config()["serial_devices"]
        endpoints = {}
        for key, item in data.items():
            transport = item.get("transport", "tcp")
            endpoints[key] = SerialEndpoint(
                device_key=key,
                display_name=item["display_name"],
                transport=transport,
                host=item.get("host", ""),
                port=int(item.get("port", 0) or 0),
                port_name=item.get("port_name", ""),
                baudrate=int(item.get("baudrate", 38400)),
                bytesize=int(item.get("bytesize", 8)),
                parity=str(item.get("parity", "N")).upper(),
                stopbits=float(item.get("stopbits", 2)),
                slave_id=int(item.get("slave_id", 1)),
                connect_timeout_ms=int(item["connect_timeout_ms"]),
                response_timeout_ms=int(item["response_timeout_ms"]),
                idle_timeout_ms=int(item["idle_timeout_ms"]),
            )
        return endpoints

    def data_dir(self) -> Path:
        return resolve_runtime_path(self.app_config()["data_dir"])

    def database_path(self) -> Path:
        return resolve_runtime_path(self.app_config()["database_path"])

    def image_dir(self) -> Path:
        return resolve_runtime_path(self.app_config()["image_dir"])

    def save_devices_text(self, text: str) -> None:
        data = json.loads(text)
        self._validate_devices(data)
        self.devices_config_path.write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        self._devices_config = data

    def save_app_text(self, text: str) -> None:
        data = json.loads(text)
        self._validate_app(data)
        self.app_config_path.write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        self._app_config = data

    def save_camera_text(self, text: str) -> None:
        data = json.loads(text)
        self._validate_camera(data)
        self.camera_config_path.write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        self._camera_config = data

    def save_motion_positions_text(self, text: str) -> None:
        data = json.loads(text)
        self._validate_motion_positions(data)
        self.motion_positions_config_path.write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        self._motion_positions_config = data

    def save_rail_motor_text(self, text: str) -> None:
        data = json.loads(text)
        self._validate_rail_motor(data)
        self.rail_motor_config_path.write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        self._rail_motor_config = data

    def read_config_text(self, name: str) -> str:
        path_map = {
            "app": self.app_config_path,
            "devices": self.devices_config_path,
            "camera": self.camera_config_path,
            "motion_positions": self.motion_positions_config_path,
            "rail_motor": self.rail_motor_config_path,
        }
        return path_map[name].read_text(encoding="utf-8")

    def validate_text(self, name: str, text: str) -> None:
        data = json.loads(text)
        if name == "app":
            self._validate_app(data)
        elif name == "devices":
            self._validate_devices(data)
        elif name == "camera":
            self._validate_camera(data)
        elif name == "motion_positions":
            self._validate_motion_positions(data)
        elif name == "rail_motor":
            self._validate_rail_motor(data)
        else:
            raise ConfigError("未知配置类型: {}".format(name))

    def _ensure_default_config_files(self) -> None:
        source_dir = paths.resource_root() / "config"
        try:
            if source_dir.resolve() == self.config_dir.resolve():
                return
        except FileNotFoundError:
            pass
        if not source_dir.exists():
            return
        self.config_dir.mkdir(parents=True, exist_ok=True)
        for name in ("app.json", "devices.json", "camera.json", "motion_positions.json", "rail_motor.json"):
            source = source_dir / name
            target = self.config_dir / name
            if source.exists() and not target.exists():
                shutil.copy2(str(source), str(target))

    def _load_json(self, path: Path) -> Dict[str, Any]:
        if not path.exists():
            raise ConfigError("配置文件不存在: {}".format(path))
        try:
            with path.open("r", encoding="utf-8") as fh:
                data = json.load(fh)
        except json.JSONDecodeError as exc:
            raise ConfigError("{} JSON格式错误: {}".format(path.name, exc))
        if not isinstance(data, dict):
            raise ConfigError("{} 必须是JSON对象".format(path.name))
        return data

    def _validate_app(self, data: Mapping[str, Any]) -> None:
        for field in ("app_name", "data_dir", "database_path", "image_dir", "log_level"):
            if not data.get(field):
                raise ConfigError("app.json 缺少字段或为空: {}".format(field))
        if int(data.get("serial_log_limit", 1000)) <= 0:
            raise ConfigError("serial_log_limit 必须为正数")

    def _validate_camera(self, data: Mapping[str, Any]) -> None:
        for field in ("virtual_camera", "mvs_camera", "sdi_camera"):
            if field not in data or not isinstance(data[field], dict):
                raise ConfigError("camera.json 缺少对象: {}".format(field))

    def _validate_motion_positions(self, data: Mapping[str, Any]) -> None:
        for field in ("target", "camera", "indicator_laser", "laser_1064nm"):
            if field not in data or not isinstance(data[field], dict):
                raise ConfigError("motion_positions.json 缺少对象: {}".format(field))

        self._require_int(data["target"], "horizontal_axis_pos", "target")
        targets = data["target"].get("targets")
        if not isinstance(targets, list) or not targets:
            raise ConfigError("motion_positions.json target.targets 必须是非空数组")
        for index, item in enumerate(targets):
            if not isinstance(item, dict):
                raise ConfigError("motion_positions.json target.targets[{}] 必须是对象".format(index))
            label = item.get("label")
            if not isinstance(label, str) or not label.strip():
                raise ConfigError("motion_positions.json target.targets[{}] 缺少 label".format(index))
            self._require_int(item, "rotation_axis_pos", "target.targets[{}]".format(index))

        for field in ("horizontal_axis_pos", "vertical_axis_pos"):
            self._require_int(data["camera"], field, "camera")
        for field in ("horizontal_axis_pos", "rotation_axis_pos"):
            self._require_int(data["indicator_laser"], field, "indicator_laser")
        for field in (
            "horizontal_home_distance",
            "vertical_home_distance",
            "horizontal_axis_pos",
            "vertical_axis_pos",
        ):
            self._require_int(data["laser_1064nm"], field, "laser_1064nm")

    def _require_int(self, data: Mapping[str, Any], field: str, prefix: str) -> None:
        value = data.get(field)
        if not isinstance(value, int) or isinstance(value, bool):
            raise ConfigError("motion_positions.json {}.{} 必须是整数".format(prefix, field))

    def _validate_devices(self, data: Mapping[str, Any]) -> None:
        devices = data.get("serial_devices")
        if not isinstance(devices, dict) or not devices:
            raise ConfigError("devices.json 必须包含 serial_devices 对象")
        for key, item in devices.items():
            if not isinstance(item, dict):
                raise ConfigError("{} 必须是设备配置对象".format(key))
            if not item.get("display_name"):
                raise ConfigError("{} 缺少 display_name".format(key))
            transport = item.get("transport", "tcp")
            if transport not in ("tcp", "serial"):
                raise ConfigError("{} transport 必须是 tcp 或 serial".format(key))
            if transport == "tcp":
                if not item.get("host"):
                    raise ConfigError("{} host 不能为空".format(key))
                port = item.get("port")
                if not isinstance(port, int) or not (1 <= port <= 65535):
                    raise ConfigError("{} port 必须是1到65535之间的整数".format(key))
            else:
                if not item.get("port_name"):
                    raise ConfigError("{} port_name 不能为空".format(key))
                baudrate = item.get("baudrate")
                if not isinstance(baudrate, int) or baudrate <= 0:
                    raise ConfigError("{} baudrate 必须为正整数".format(key))
                bytesize = item.get("bytesize")
                if bytesize not in (5, 6, 7, 8):
                    raise ConfigError("{} bytesize 必须为 5、6、7 或 8".format(key))
                parity = str(item.get("parity", "")).upper()
                if parity not in ("N", "E", "O", "M", "S"):
                    raise ConfigError("{} parity 必须为 N、E、O、M 或 S".format(key))
                stopbits = item.get("stopbits")
                if stopbits not in (1, 1.5, 2):
                    raise ConfigError("{} stopbits 必须为 1、1.5 或 2".format(key))
                slave_id = item.get("slave_id")
                if not isinstance(slave_id, int) or not (1 <= slave_id <= 127):
                    raise ConfigError("{} slave_id 必须是1到127之间的整数".format(key))
            for field in ("connect_timeout_ms", "response_timeout_ms", "idle_timeout_ms"):
                value = item.get(field)
                if not isinstance(value, int) or value <= 0:
                    raise ConfigError("{} {} 必须为正整数".format(key, field))

    def _validate_rail_motor(self, data: Mapping[str, Any]) -> None:
        for section in ("continuous", "jog", "home"):
            if section not in data or not isinstance(data[section], dict):
                raise ConfigError("rail_motor.json 缺少对象: {}".format(section))

        continuous = data["continuous"]
        for field in ("default_speed_rpm", "default_accel_ms_per_1000rpm", "default_decel_ms_per_1000rpm"):
            self._require_positive_int(continuous, field, "continuous")
        for field in ("left_direction", "right_direction"):
            value = continuous.get(field)
            if value not in (-1, 1):
                raise ConfigError("rail_motor.json continuous.{} 必须为 -1 或 1".format(field))
        if continuous.get("left_direction") == continuous.get("right_direction"):
            raise ConfigError("rail_motor.json 左右方向不能相同")

        jog = data["jog"]
        for field in ("default_step_pulses", "speed_rpm", "accel_ms_per_1000rpm", "decel_ms_per_1000rpm"):
            self._require_positive_int(jog, field, "jog")
        presets = jog.get("preset_steps_pulses")
        if not isinstance(presets, list) or not presets:
            raise ConfigError("rail_motor.json jog.preset_steps_pulses 必须是非空数组")
        for index, value in enumerate(presets):
            if not isinstance(value, int) or value <= 0:
                raise ConfigError("rail_motor.json jog.preset_steps_pulses[{}] 必须为正整数".format(index))

        home = data["home"]
        for field in (
            "mode",
            "high_speed_rpm",
            "low_speed_rpm",
            "accel_ms_per_1000rpm",
            "decel_ms_per_1000rpm",
        ):
            if field == "mode":
                value = home.get(field)
                if not isinstance(value, int) or value < 0:
                    raise ConfigError("rail_motor.json home.mode 必须为非负整数")
            else:
                self._require_positive_int(home, field, "home")

    def _require_positive_int(self, data: Mapping[str, Any], field: str, prefix: str) -> None:
        value = data.get(field)
        if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
            raise ConfigError("rail_motor.json {}.{} 必须为正整数".format(prefix, field))

