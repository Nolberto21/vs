"""master_json.py — Lectura/escritura incremental de master.json en ToDus.

Esquema: uno por (year, edition, language).
Ruta: nc/vs/{year}/{edition}/{language}/master.json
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


def workload_key_prefix(year: int, edition: str, language: str, workload_id: str) -> str:
    return f"{TODUS_PREFIX}/{year}/{edition.lower()}/{language}/{workload_id}"


def base_url_for(helper: ToDusHelper, year: int, edition: str, language: str) -> str:
    key = f"{TODUS_PREFIX}/{year}/{edition.lower()}/{language}"
    return helper.public_url(key) + "/"


def load_master(helper: ToDusHelper, year: int, edition: str, language: str) -> dict:
    """Lee master.json. Si no existe, devuelve uno vacío."""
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


def save_master(
    helper: ToDusHelper,
    year: int,
    edition: str,
    language: str,
    master: dict,
) -> bool:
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
    files_info: Dict[str, dict],  # rel_path -> {size, sha256}
    bootstrapper: Optional[dict] = None,
) -> None:
    """Fusiona/actualiza el workload en el master."""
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

    entry = {
        "display_name": display_name,
        "estimated_gb": estimated_gb,
        "include_recommended": include_recommended,
        "include_optional": include_optional,
        "total_size": total_size,
        "file_count": len(files_list),
        "files": files_list,
        "uploaded_at": _now(),
    }
    if bootstrapper is not None:
        entry["bootstrapper"] = bootstrapper

    master.setdefault("workloads", {})[workload_id] = entry


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")