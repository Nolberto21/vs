"""master_json.py — Lectura/escritura incremental de master.json en ToDus.

Esquema: uno por (year, edition, language).
Ruta: nc/vs/{year}/{edition}/{language}/master.json

Estructura en ToDus (preserva el layout de Microsoft):
  nc/vs/{year}/{edition}/{language}/
      master.json
      vs_community.exe
      catalog.json
      packages/...
      ... (exactamente lo que creó --layout)

Cada archivo del layout se referencia por su `rel_path` relativo a la raíz
del layout. No se añade ninguna carpeta extra.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Dict, Optional

from todus_helper import ToDusHelper
from config import TODUS_PREFIX


SCHEMA_VERSION = 1


def master_key(year: int, edition: str, language: str) -> str:
    return f"{TODUS_PREFIX}/{year}/{edition.lower()}/{language}/master.json"


def layout_prefix(year: int, edition: str, language: str) -> str:
    """Prefijo base del layout de Microsoft en ToDus."""
    return f"{TODUS_PREFIX}/{year}/{edition.lower()}/{language}"


def base_url_for(helper: ToDusHelper, year: int, edition: str, language: str) -> str:
    return helper.public_url(layout_prefix(year, edition, language)) + "/"


def load_master(helper: ToDusHelper, year: int, edition: str, language: str) -> dict:
    key = master_key(year, edition, language)
    data = helper.get_bytes(key)
    if not data:
        return {
            "schema_version": SCHEMA_VERSION,
            "year": year,
            "edition": edition.lower(),
            "language": language,
            "base_url": base_url_for(helper, year, edition, language),
            "updated_at": _now(),
            "workloads": {},
        }
    try:
        return json.loads(data.decode("utf-8"))
    except Exception:
        return {
            "schema_version": SCHEMA_VERSION,
            "year": year,
            "edition": edition.lower(),
            "language": language,
            "base_url": base_url_for(helper, year, edition, language),
            "updated_at": _now(),
            "workloads": {},
        }


def save_master(helper: ToDusHelper, year: int, edition: str, language: str, master: dict) -> bool:
    master["schema_version"] = SCHEMA_VERSION
    master["updated_at"] = _now()
    key = master_key(year, edition, language)
    blob = json.dumps(master, indent=2, ensure_ascii=False).encode("utf-8")
    res = helper.put_bytes(key, blob, content_type="application/json")
    return res.success


def merge_workload(
    master: dict,
    workload_id: str,
    display_name: str,
    estimated_gb: float,
    include_recommended: bool,
    include_optional: bool,
    files_info: Dict[str, dict],     # rel_path (relativo a layout) -> {size, sha256}
) -> None:
    """Registra/actualiza un workload en master.

    files_info contiene TODOS los archivos vistos en el layout tras --add <workload>.
    Se acumulan en la entrada del workload (por rel_path) sin duplicar si coinciden.
    """
    existing = master.get("workloads", {}).get(workload_id, {})
    existing_files = {f["rel_path"]: f for f in existing.get("files", [])}

    for rel, info in files_info.items():
        existing_files[rel] = {
            "rel_path": rel,
            "size": info["size"],
            "sha256": info["sha256"],
        }

    files_list = sorted(existing_files.values(), key=lambda x: x["rel_path"])
    total_size = sum(f["size"] for f in files_list)

    master.setdefault("workloads", {})[workload_id] = {
        "display_name": display_name,
        "estimated_gb": estimated_gb,
        "include_recommended": include_recommended,
        "include_optional": include_optional,
        "total_size": total_size,
        "file_count": len(files_list),
        "files": files_list,
        "uploaded_at": _now(),
    }


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")