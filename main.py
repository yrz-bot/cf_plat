import json
import sys
import traceback
from pathlib import Path

from plat_optics.app.bootstrap import run


def _run_mvs_diagnostics(output_path: str) -> int:
    result = {
        "ok": False,
        "available": False,
        "devices": [],
        "error": "",
        "traceback": "",
    }
    try:
        from plat_optics.hardware.camera_mvs import MvsCameraAdapter

        camera = MvsCameraAdapter()
        result["available"] = camera.is_available()
        if not result["available"]:
            result["error"] = camera.last_error
        else:
            result["devices"] = camera.enumerate_devices()
            result["ok"] = True
    except Exception as exc:
        result["error"] = str(exc)
        result["traceback"] = traceback.format_exc()

    path = Path(output_path).expanduser().resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--mvs-diagnostics":
        raise SystemExit(_run_mvs_diagnostics(sys.argv[2]))
    raise SystemExit(run())
