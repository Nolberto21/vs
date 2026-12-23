"""config.py — Configuración central del server."""

from __future__ import annotations

import os
import configparser
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent

# Busca config.ini en SERVER/ primero, luego en la raíz del repo
_CANDIDATES = [_HERE / "config.ini", _ROOT / "config.ini"]
CONFIG_FILE = next((p for p in _CANDIDATES if p.exists()), _HERE / "config.ini")


def _load_cfg() -> configparser.ConfigParser:
    cfg = configparser.ConfigParser()
    if CONFIG_FILE.exists():
        cfg.read(CONFIG_FILE, encoding="utf-8")
    return cfg


cfg = _load_cfg()


def _get(section: str, key: str, default: str = "") -> str:
    return os.environ.get(key.upper(), cfg.get(section, key, fallback=default))


# ─── ToDus ────────────────────────────────────────────────────────────────
TODUS_BASE_URL = _get("ToDus", "base_url", "https://stickers.todus.cu")
TODUS_PREFIX = _get("ToDus", "prefix", "nc/vs")


# ─── Rutas locales ────────────────────────────────────────────────────────
LAYOUT_DIR = _get("Paths", "layout_dir", "C:/vs_layout")
BOOTSTRAPPER_PATH = _get("Paths", "bootstrapper", "C:/vs_bootstrapper.exe")
TEMP_DIR = _get("Paths", "temp_dir", "C:/vs_temp")

os.makedirs(TEMP_DIR, exist_ok=True)
os.makedirs(os.path.dirname(BOOTSTRAPPER_PATH) or ".", exist_ok=True)


# ─── Panel ────────────────────────────────────────────────────────────────
PANEL_HOST = _get("Panel", "host", "0.0.0.0")
PANEL_PORT = int(_get("Panel", "port", "24716"))
PANEL_PUBLIC_MODE = _get("Panel", "public_mode", "true").lower() == "true"


# ─── Job defaults ─────────────────────────────────────────────────────────
DEFAULT_YEAR = int(_get("Job", "default_year", "2026"))
DEFAULT_EDITION = _get("Job", "default_edition", "community")
DEFAULT_LANGUAGE = _get("Job", "default_language", "es-ES")
DEFAULT_WORKLOAD = _get(
    "Job", "default_workload",
    "Microsoft.VisualStudio.Workload.ManagedDesktop",
)
DEFAULT_INCLUDE_RECOMMENDED = _get("Job", "include_recommended", "true").lower() == "true"
DEFAULT_INCLUDE_OPTIONAL = _get("Job", "include_optional", "false").lower() == "true"
DEFAULT_FORCE = _get("Job", "force", "false").lower() == "true"