"""master_json.py — master.json con mapping rel_path → key corta en ToDus.

Esquema:
{
  "schema_version": 1,
  "year": 2026, "edition": "community", "language": "es-ES",
  "base_url": "https://stickers.todus.cu/nc/vs/2026/community/es-ES/",
  "updated_at": "...",
  "workloads": {
     "<workload_id>": {
        "display_name": "...",
        "estimated_gb": 5.21,
        "include_recommended": true,
        "include_optional": false,
        "total_size": 123,
        "file_count": 207,
        "uploaded_at": "...",
        "files": [
           {"rel_path": "Catalog.json", "size": 1234, "sha256": "…",
            "key": "Catalog.json"},
           {"rel_path": "packages/VeryLongName.vsix", "size": 999, "sha256": "…",
            "key": "s/1a/1abc2def...9f.vsix"}
        ]
     }
  }
}
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Dict

from todus_helper import ToDusHelper
from config import TODUS_PREFIX

SCHEMA_VERSION = 1


def master_key(year: int, edition: str, language: str) -> str:
    return f"{TODUS_PREFIX}/{year}/{edition.lower()}/{language}/master.json"


def layout_prefix(year: int, edition: str, language: str) -> str:
    return f"{TODUS_PREFIX}/{year}/{edition.lower()}/{language}"


def base_url_for(helper: ToDusHelper, year: int, edition: str, language: str) -> str:
    return helper.public_url(layout_prefix(year, edition, language)) + "/"


def load_master(helper: ToDusHelper, year: int, edition: str, language: str) -> dict:
    key = master_key(year, edition, language)
    data = helper.get_bytes(key)
    if not data:
        return {
            "schema_version": SCHEMA_VERSION,
            "year": year, "edition": edition.lower(), "language": language,
            "base_url": base_url_for(helper, year, edition, language),
            "updated_at": _now(),
            "workloads": {},
        }
    try:
        return json.loads(data.decode("utf-8"))
    except Exception:
        return {
            "schema_version": SCHEMA_VERSION,
            "year": year, "edition": edition.lower(), "language": language,
            "base_url": base_url_for(helper, year, edition, language),
            "updated_at": _now(),
            "workloads": {},
        }


def save_master(helper, year, edition, language, master) -> bool:
    master["schema_version"] = SCHEMA_VERSION
    master["updated_at"] = _now()
    key = master_key(year, edition, language)
    blob = json.dumps(master, indent=2, ensure_ascii=False).encode("utf-8")
    return helper.put_bytes(key, blob, content_type="application/json").success


def merge_workload(
    master: dict,
    workload_id: str,
    display_name: str,
    estimated_gb: float,
    include_recommended: bool,
    include_optional: bool,
    files_info: Dict[str, dict],   # rel_path -> {size, sha256, key}
) -> None:
    existing = master.get("workloads", {}).get(workload_id, {})
    existing_files = {f["rel_path"]: f for f in existing.get("files", [])}

    for rel, info in files_info.items():
        existing_files[rel] = {
            "rel_path": rel,
            "size": info["size"],
            "sha256": info["sha256"],
            "key": info.get("key") or rel,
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