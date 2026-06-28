from dataclasses import dataclass, field

from plat_optics.hardware.camera_mvs import MvsCameraAdapter
from plat_optics.hardware.camera_sdi import SdiCameraAdapter
from plat_optics.hardware.virtual_camera import VirtualCameraAdapter
from plat_optics.hardware.virtual_serial_server import VirtualSerialServerManager
from plat_optics.hardware.serial_server import SerialServerManager
from plat_optics.services.command_service import CommandService
from plat_optics.services.config_service import ConfigService
from plat_optics.services.laser_distance_service import LaserDistanceService
from plat_optics.services.optical_axis_service import OpticalAxisService
from plat_optics.services.rail_motor_service import RailMotorService
from plat_optics.storage.database import Database
from plat_optics.storage.repositories import OpticalAxisRepository, SerialLogRepository
from plat_optics.utils.logging import configure_logging


@dataclass
class AppContainer:
    config_service: ConfigService
    serial_manager: SerialServerManager
    command_service: CommandService
    rail_motor_service: RailMotorService
    laser_distance_service: LaserDistanceService
    optical_axis_service: OpticalAxisService
    virtual_camera: VirtualCameraAdapter
    mvs_camera: MvsCameraAdapter
    sdi_camera: SdiCameraAdapter
    database: Database
    serial_logs: SerialLogRepository
    optical_records: OpticalAxisRepository
    virtual_serial_server: VirtualSerialServerManager = field(default_factory=VirtualSerialServerManager)

    def reload_serial_runtime(self) -> None:
        endpoints = self.config_service.serial_endpoints()
        try:
            self.serial_manager.disconnect_all()
        except Exception:
            pass
        self.serial_manager = SerialServerManager(endpoints)
        self.command_service = CommandService(self.serial_manager, endpoints)
        self.rail_motor_service = RailMotorService(
            self.serial_manager,
            endpoints,
            self.config_service.rail_motor_config,
        )
        self.serial_logs.endpoints = endpoints
        self.serial_logs.limit = int(self.config_service.app_config().get("serial_log_limit", 1000))
        self.laser_distance_service = LaserDistanceService(
            self.command_service,
            self.serial_logs,
            self.config_service.motion_positions_config,
        )

    def reload_app_runtime(self) -> None:
        self.config_service.data_dir().mkdir(parents=True, exist_ok=True)
        self.config_service.image_dir().mkdir(parents=True, exist_ok=True)
        self.database = Database(self.config_service.database_path())
        self.database.initialize()
        endpoints = self.config_service.serial_endpoints()
        self.serial_logs = SerialLogRepository(
            self.database,
            endpoints,
            int(self.config_service.app_config().get("serial_log_limit", 1000)),
        )
        self.optical_records = OpticalAxisRepository(self.database)
        self.laser_distance_service = LaserDistanceService(
            self.command_service,
            self.serial_logs,
            self.config_service.motion_positions_config,
        )
        self.rail_motor_service = RailMotorService(
            self.serial_manager,
            endpoints,
            self.config_service.rail_motor_config,
        )

    def reload_camera_runtime(self) -> None:
        camera_cfg = self.config_service.camera_config()
        try:
            self.mvs_camera.close()
        except Exception:
            pass
        try:
            self.sdi_camera.close()
        except Exception:
            pass
        self.mvs_camera = MvsCameraAdapter(camera_cfg.get("mvs_camera", {}).get("sdk_env", "MVCAM_COMMON_RUNENV"))
        self.sdi_camera = SdiCameraAdapter(camera_cfg.get("sdi_camera", {}).get("dll_path", ""))


def build_container() -> AppContainer:
    config_service = ConfigService()
    config_service.reload()
    configure_logging(config_service.app_config()["log_level"], config_service.data_dir())
    config_service.data_dir().mkdir(parents=True, exist_ok=True)
    config_service.image_dir().mkdir(parents=True, exist_ok=True)
    endpoints = config_service.serial_endpoints()
    camera_cfg = config_service.camera_config()
    mvs_camera = MvsCameraAdapter(camera_cfg.get("mvs_camera", {}).get("sdk_env", "MVCAM_COMMON_RUNENV"))
    sdi_camera = SdiCameraAdapter(camera_cfg.get("sdi_camera", {}).get("dll_path", ""))
    database = Database(config_service.database_path())
    database.initialize()
    serial_manager = SerialServerManager(endpoints)
    command_service = CommandService(serial_manager, endpoints)
    rail_motor_service = RailMotorService(
        serial_manager,
        endpoints,
        config_service.rail_motor_config,
    )
    serial_logs = SerialLogRepository(
        database,
        endpoints,
        int(config_service.app_config().get("serial_log_limit", 1000)),
    )
    laser_distance_service = LaserDistanceService(
        command_service,
        serial_logs,
        config_service.motion_positions_config,
    )
    optical_records = OpticalAxisRepository(database)
    return AppContainer(
        config_service=config_service,
        serial_manager=serial_manager,
        command_service=command_service,
        rail_motor_service=rail_motor_service,
        laser_distance_service=laser_distance_service,
        optical_axis_service=OpticalAxisService(),
        virtual_camera=VirtualCameraAdapter(),
        mvs_camera=mvs_camera,
        sdi_camera=sdi_camera,
        database=database,
        serial_logs=serial_logs,
        optical_records=optical_records,
    )
