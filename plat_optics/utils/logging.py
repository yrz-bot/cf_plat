import logging
from pathlib import Path


def configure_logging(level_name: str, data_dir: Path) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    level = getattr(logging, level_name.upper(), logging.INFO)
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=[
            logging.StreamHandler(),
            logging.FileHandler(str(data_dir / "plat_optics.log"), encoding="utf-8"),
        ],
    )

