"""main.py — Orquestador principal del job.

Flujo:
  1. Arranca el panel (FastAPI) en thread + flaregui tunnel.
  2. Descarga bootstrapper.
  3. Crea layout del workload.
  4. Escanea + hashea archivos.
  5. Sube faltantes a ToDus.
  6. Actualiza master.json.
  7. (No borra nada automáticamente.)
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

# ─── Asegurar que SERVER/ esté en sys.path ────────────────────────────────
_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

import asyncio
import threading
import uuid
import logging

from config import (
    DEFAULT_YEAR, DEFAULT_EDITION, DEFAULT_LANGUAGE,
    DEFAULT_WORKLOAD, DEFAULT_INCLUDE_RECOMMENDED,
    DEFAULT_INCLUDE_OPTIONAL, DEFAULT_FORCE,
    LAYOUT_DIR,
)
from workloads import WORKLOAD_BY_ID
from state import STATE
from todus_helper import ToDusHelper
from vs_downloader import download_bootstrapper, create_layout
from uploader import scan_layout, plan_upload, upload_files
from master_json import (
    load_master, save_master, merge_workload,
    workload_key_prefix, base_url_for,
)
import panel_server

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
log = logging.getLogger("main")


def _get_input(name: str, default: str) -> str:
    """Lee input de GitHub Action (env vars INPUT_*)."""
    return os.environ.get(f"INPUT_{name.upper()}", default)


async def run_job() -> None:
    # ─── Inputs ────────────────────────────────────────────────────────
    year = int(_get_input("year", str(DEFAULT_YEAR)))
    edition = _get_input("edition", DEFAULT_EDITION).lower()
    language = _get_input("language", DEFAULT_LANGUAGE)
    workload_id = _get_input("workload", DEFAULT_WORKLOAD)
    include_recommended = _get_input("include_recommended",
                                     str(DEFAULT_INCLUDE_RECOMMENDED)).lower() == "true"
    include_optional = _get_input("include_optional",
                                  str(DEFAULT_INCLUDE_OPTIONAL)).lower() == "true"
    force = _get_input("force", str(DEFAULT_FORCE)).lower() == "true"

    workload = WORKLOAD_BY_ID.get(workload_id)
    if not workload:
        STATE.log_error(f"Workload desconocido: {workload_id}")
        STATE.status = "ERROR"
        STATE.last_error = f"Workload desconocido: {workload_id}"
        return

    # ─── Estado inicial ────────────────────────────────────────────────
    STATE.job_id = f"job_{uuid.uuid4().hex[:8]}"
    STATE.status = "RUNNING"
    STATE.year = year
    STATE.edition = edition
    STATE.language = language
    STATE.workload = workload_id
    STATE.workload_display = workload.display_name
    STATE.reset_progress()
    STATE.last_error = None

    STATE.log_step(f"Job {STATE.job_id} iniciado")
    STATE.log_info(f"Año={year} Edición={edition} Idioma={language}")
    STATE.log_info(f"Workload={workload_id} ({workload.display_name})")
    STATE.log_info(f"includeRecommended={include_recommended} "
                   f"includeOptional={include_optional} force={force}")

    helper = ToDusHelper()

    try:
        # ─── 1. Bootstrapper ───────────────────────────────────────────
        STATE.phase = "bootstrapper"
        STATE.phase_detail = "Descargando bootstrapper"

        def _boot_cb(done, total):
            STATE.update_progress(
                bytes_done=done, bytes_total=total,
                phase_detail=f"Bootstrapper {done}/{total}",
            )

        await asyncio.to_thread(download_bootstrapper, year, edition, _boot_cb)

        # ─── 2. Layout ─────────────────────────────────────────────────
        STATE.phase = "layout"
        STATE.reset_progress()
        await create_layout(
            workload_id=workload_id,
            language=language,
            include_recommended=include_recommended,
            include_optional=include_optional,
            estimated_gb=workload.estimated_gb,
        )

        # ─── 3. Escaneo + hash ─────────────────────────────────────────
        STATE.phase = "scan"
        STATE.phase_detail = "Escaneando archivos locales"
        STATE.log_info(f"Escaneando {LAYOUT_DIR} …")

        local_files = await asyncio.to_thread(scan_layout, LAYOUT_DIR)
        total_local = sum(f.size for f in local_files)
        STATE.log_ok(f"Encontrados {len(local_files)} archivos ({total_local} bytes)")

        # ─── 4. Master existente ───────────────────────────────────────
        STATE.phase = "master"
        STATE.phase_detail = "Leyendo master.json remoto"
        master = await asyncio.to_thread(load_master, helper, year, edition, language)

        already = {}
        wl_entry = master.get("workloads", {}).get(workload_id, {})
        for f in wl_entry.get("files", []):
            already[f["rel_path"]] = {
                "sha256": f["sha256"],
                "size": f["size"],
            }

        # ─── 5. Plan de subida ─────────────────────────────────────────
        pending = plan_upload(local_files, already, force=force)
        skip = len(local_files) - len(pending)
        STATE.log_info(f"Archivos: total={len(local_files)} "
                       f"pendientes={len(pending)} omitidos={skip}")

        # ─── 6. Subida ─────────────────────────────────────────────────
        STATE.phase = "upload"
        STATE.reset_progress()
        STATE.files_total = len(pending)
        STATE.bytes_total = sum(f.size for f in pending)

        key_prefix = workload_key_prefix(year, edition, language, workload_id)

        async def _up_cb(done, total, rel):
            STATE.update_progress(
                files_done=done,
                phase_detail=rel,
            )

        uploaded = await upload_files(
            helper=helper,
            workload_id=workload_id,
            files=pending,
            key_prefix=key_prefix,
            progress_cb=_up_cb,
        )

        # ─── 7. Actualizar master con TODOS los archivos ───────────────
        STATE.phase = "master"
        STATE.phase_detail = "Actualizando master.json"
        files_info = {}
        for f in local_files:
            files_info[f.rel_path] = {"size": f.size, "sha256": f.sha256}

        bootstrapper_info = None
        if os.path.isfile(os.path.join(LAYOUT_DIR, "vs_community.exe")):
            pass  # el bootstrapper se sube como un archivo más del layout si está

        merge_workload(
            master=master,
            workload_id=workload_id,
            display_name=workload.display_name,
            estimated_gb=workload.estimated_gb,
            include_recommended=include_recommended,
            include_optional=include_optional,
            files_info=files_info,
            bootstrapper=bootstrapper_info,
        )

        ok = await asyncio.to_thread(
            save_master, helper, year, edition, language, master,
        )
        if not ok:
            raise RuntimeError("No se pudo subir master.json")

        STATE.status = "DONE"
        STATE.phase = "done"
        STATE.phase_detail = f"Workload {workload_id} completado"
        STATE.log_ok(f"✅ Completado. master.json en "
                     f"{base_url_for(helper, year, edition, language)}")

    except InterruptedError as e:
        STATE.status = "CANCELLED"
        STATE.log_warn(f"Job cancelado: {e}")
    except Exception as e:
        STATE.status = "ERROR"
        STATE.last_error = str(e)
        STATE.log_error(f"❌ Error: {e}")
        log.exception("Error en job")


def _start_panel() -> None:
    """Arranca el panel FastAPI en un thread separado."""
    try:
        panel_server.run_in_thread()
    except Exception as e:
        log.exception(f"Panel no pudo arrancar: {e}")


def main() -> None:
    # Arrancar panel antes del job (así se ve desde el inicio)
    _start_panel()
    # Dar margen al panel/túnel para arrancar
    import time
    time.sleep(2)

    asyncio.run(run_job())

    # Mantener el panel vivo un rato al terminar
    # (el job de GitHub Action finalizará cuando el proceso salga)
    if os.environ.get("KEEP_ALIVE", "0") == "1":
        log.info("KEEP_ALIVE activo. Ctrl+C para salir.")
        try:
            while True:
                time.sleep(60)
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()