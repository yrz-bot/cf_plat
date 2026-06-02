import os
import sys
from pathlib import Path


def source_root() -> Path:
    return Path(__file__).resolve().parents[2]


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def runtime_root() -> Path:
    override = os.environ.get("PLAT_OPTICS_HOME")
    if override:
        return Path(override).expanduser().resolve()
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return source_root()


def resource_root() -> Path:
    if is_frozen():
        bundle_root = getattr(sys, "_MEIPASS", None)
        if bundle_root:
            return Path(bundle_root).resolve()
    return source_root()


def project_root() -> Path:
    return runtime_root()


def default_config_dir() -> Path:
    override = os.environ.get("PLAT_OPTICS_CONFIG_DIR")
    if override:
        return Path(override).expanduser().resolve()
    return runtime_root() / "config"


def resolve_runtime_path(path_text: str) -> Path:
    path = Path(path_text)
    if path.is_absolute():
        return path
    return runtime_root() / path


def resolve_resource_path(path_text: str) -> Path:
    path = Path(path_text)
    if path.is_absolute():
        return path
    runtime_candidate = runtime_root() / path
    if runtime_candidate.exists():
        return runtime_candidate
    return resource_root() / path


def resolve_project_path(path_text: str) -> Path:
    return resolve_runtime_path(path_text)

