"""Where the app keeps its files (per user, no admin rights needed)."""

import os
import sys
from pathlib import Path

APP_DIR_NAME = "yt-dlp-gui"
IS_WIN = sys.platform == "win32"
IS_MAC = sys.platform == "darwin"


def _base(kind: str) -> Path:
    home = Path.home()
    if IS_WIN:
        env = "LOCALAPPDATA" if kind == "data" else "APPDATA"
        return Path(os.environ.get(env) or home / "AppData" / ("Local" if kind == "data" else "Roaming"))
    if IS_MAC:
        return home / "Library" / "Application Support"
    if kind == "data":
        return Path(os.environ.get("XDG_DATA_HOME") or home / ".local" / "share")
    return Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config")


DATA_DIR = _base("data") / APP_DIR_NAME      # tools + logs
CONFIG_DIR = _base("config") / APP_DIR_NAME  # settings
TOOLS_DIR = DATA_DIR / "tools"
LOG_DIR = DATA_DIR / "logs"
SETTINGS_FILE = CONFIG_DIR / "settings.json"
TEMP_DIR = DATA_DIR / "temp"


def downloads_dir() -> str:
    return str(Path.home() / "Downloads")


def ensure_dirs() -> None:
    for d in (DATA_DIR, CONFIG_DIR, TOOLS_DIR, LOG_DIR, TEMP_DIR):
        d.mkdir(parents=True, exist_ok=True)
