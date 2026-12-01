"""Ubicaciones de la aplicacion, la configuracion y los registros."""
import os
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parent.parent
PACKAGE_DIR = Path(__file__).resolve().parent
WEB_DIR = APP_ROOT / "web"
HELPERS_DIR = PACKAGE_DIR / "helpers"


def _home_override():
    value = os.environ.get("PHONECONTROLLER_HOME")
    return Path(value) if value else None


def config_dir() -> Path:
    override = _home_override()
    if override:
        return override
    base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    return Path(base) / "PhoneController"


def data_dir() -> Path:
    override = _home_override()
    if override:
        return override / "data"
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / "PhoneController"


def config_file() -> Path:
    return config_dir() / "config.json"


def log_dir() -> Path:
    return data_dir() / "logs"
