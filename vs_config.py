"""vs_config.py — Carga config.ini y variables de entorno."""
import os
import configparser
from pathlib import Path

_HERE = Path(__file__).parent
CONFIG_FILE = _HERE / "config.ini"

def _load():
    cfg = configparser.ConfigParser()
    if CONFIG_FILE.exists():
        cfg.read(CONFIG_FILE, encoding="utf-8")
    return cfg

cfg = _load()

# Prioridad: variables de entorno (GitHub Secrets) > config.ini
API_ID = int(os.environ.get("TG_API_ID", cfg.get("Telegram", "api_id", fallback="0")))
API_HASH = os.environ.get("TG_API_HASH", cfg.get("Telegram", "api_hash", fallback=""))
BOT_TOKEN = os.environ.get("TG_BOT_TOKEN", cfg.get("Telegram", "bot_token", fallback=""))
OWNER_ID = int(os.environ.get("TG_OWNER_ID", cfg.get("Telegram", "owner_id", fallback="0")))

EDITION = cfg.get("VS", "edition", fallback="community").lower()
LANGUAGE = cfg.get("VS", "language", fallback="es-ES")
LAYOUT_DIR = cfg.get("VS", "layout_dir", fallback="C:/vs_layout")
INCLUDE_RECOMMENDED = cfg.getboolean("VS", "include_recommended", fallback=True)
INCLUDE_OPTIONAL = cfg.getboolean("VS", "include_optional", fallback=True)

_raw_workloads = cfg.get("VS", "workloads", fallback="")
WORKLOADS = [w.strip() for w in _raw_workloads.split(",") if w.strip()]

VOLUME_MB = cfg.getint("Compression", "volume_mb", fallback=1024)
COMPRESSION_LEVEL = cfg.getint("Compression", "compression_level", fallback=3)

BOOTSTRAPPER = cfg.get("Paths", "bootstrapper", fallback="C:/vs_bootstrapper.exe")
TEMP_DIR = cfg.get("Paths", "temp_dir", fallback="C:/vs_temp")

os.makedirs(TEMP_DIR, exist_ok=True)

BOOTSTRAPPER_URLS = {
    "community": "https://aka.ms/vs/18/stable/vs_community.exe",
    "professional": "https://aka.ms/vs/18/stable/vs_professional.exe",
    "enterprise": "https://aka.ms/vs/18/stable/vs_enterprise.exe",
}
