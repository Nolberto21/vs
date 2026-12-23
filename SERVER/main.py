"""main.py — Lanzador (uvicorn subproceso + cloudflared + flaregui) + run_job()."""

from __future__ import annotations

import os
import sys
import time
import uuid
import asyncio
import logging
import subprocess
from pathlib import Path

import requests

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

from config import PANEL_HOST, PANEL_PORT, LAYOUT_DIR
from workloads import WORKLOAD_BY_ID
from state import STATE
from todus_helper import ToDusHelper
from vs_downloader import download_bootstrapper, create_layout
from uploader import scan_layout, plan_upload, upload_files
from master_json import (
    load_master, save_master, merge_workload,
    workload_key_prefix, base_url_for,
)
from tunnel import iniciar_tuneles, asegurar_cloudflared

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
log = logging.getLogger("main")

PORT = PANEL_PORT
SERVER_URL = f"http://127.0.0.1:{PORT}"


async def run_job(
    year: int,
    edition: str,
    language: str,
    workload_id: str,
    include_recommended: bool,
    include_optional: bool,
    force: bool,
) -> None:
    workload = WORKLOAD_BY_ID.get(workload_id)
    if not workload:
        STATE.log_error(f"Workload desconocido: {workload_id}")
        STATE.status = "ERROR"
        STATE.last_error = f"Workload desconocido: {workload_id}"
        return

    STATE.job_id = f"job_{uuid.uuid4().hex[:8]}"
    STATE.status = "RUNNING"
    STATE.year = year
    STATE.edition = edition
    STATE.language = language
    STATE.workload = workload_id
    STATE.workload_display = workload.display_name
    STATE.include_recommended = include_recommended
    STATE.include_optional = include_optional
    STATE.force = force
    STATE.reset_progress()
    STATE.last_error = None

    STATE.log_step(f"Job {STATE.job_id} iniciado")
    STATE.log_info(f"Año={year} Edición={edition} Idioma={language}")
    STATE.log_info(f"Workload={workload_id} ({workload.display_name})")
    STATE.log_info(
        f"includeRecommended={include_recommended} "
        f"includeOptional={include_optional} force={force}"
    )

    helper = ToDusHelper()

    try:
        STATE.phase = "bootstrapper"
        STATE.phase_detail = "Descargando bootstrapper"

        def _boot_cb(done, total):
            STATE.update_progress(
                bytes_done=done, bytes_total=total,
                phase_detail=f"Bootstrapper {done}/{total}",
            )

        await asyncio.to_thread(download_bootstrapper, year, edition, _boot_cb)

        STATE.phase = "layout"
        STATE.reset_progress()
        await create_layout(
            workload_id=workload_id,
            language=language,
            include_recommended=include_recommended,
            include_optional=include_optional,
            estimated_gb=workload.estimated_gb,
        )

        STATE.phase = "scan"
        STATE.phase_detail = "Escaneando archivos locales"
        STATE.log_info(f"Escaneando {LAYOUT_DIR} …")

        local_files = await asyncio.to_thread(scan_layout, LAYOUT_DIR)
        total_local = sum(f.size for f in local_files)
        STATE.log_ok(f"Encontrados {len(local_files)} archivos ({total_local} bytes)")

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

        pending = plan_upload(local_files, already, force=force)
        skip = len(local_files) - len(pending)
        STATE.log_info(
            f"Archivos: total={len(local_files)} "
            f"pendientes={len(pending)} omitidos={skip}"
        )

        STATE.phase = "upload"
        STATE.reset_progress()
        STATE.files_total = len(pending)
        STATE.bytes_total = sum(f.size for f in pending)

        key_prefix = workload_key_prefix(year, edition, language, workload_id)

        async def _up_cb(bytes_done, bytes_total, files_done, files_total, rel):
            STATE.update_progress(
                bytes_done=bytes_done,
                bytes_total=bytes_total,
                files_done=files_done,
                files_total=files_total,
                phase_detail=rel,
            )

        await upload_files(
            helper=helper,
            workload_id=workload_id,
            files=pending,
            key_prefix=key_prefix,
            progress_cb=_up_cb,
        )

        STATE.phase = "master"
        STATE.phase_detail = "Actualizando master.json"
        files_info = {}
        for f in local_files:
            files_info[f.rel_path] = {"size": f.size, "sha256": f.sha256}

        merge_workload(
            master=master,
            workload_id=workload_id,
            display_name=workload.display_name,
            estimated_gb=workload.estimated_gb,
            include_recommended=include_recommended,
            include_optional=include_optional,
            files_info=files_info,
        )

        ok = await asyncio.to_thread(
            save_master, helper, year, edition, language, master,
        )
        if not ok:
            raise RuntimeError("No se pudo subir master.json")

        STATE.status = "DONE"
        STATE.phase = "done"
        STATE.phase_detail = f"Workload {workload_id} completado"
        STATE.log_ok(
            f"✅ Completado. master.json en "
            f"{base_url_for(helper, year, edition, language)}"
        )

    except InterruptedError as e:
        STATE.status = "CANCELLED"
        STATE.log_warn(f"Job cancelado: {e}")
    except Exception as e:
        STATE.status = "ERROR"
        STATE.last_error = str(e)
        STATE.log_error(f"❌ Error: {e}")
        log.exception("Error en job")


def _post_log(level: str, message: str) -> None:
    """Envía un log al proceso de Uvicorn para que salga en la consola web."""
    try:
        requests.post(
            f"{SERVER_URL}/api/_log",
            json={"level": level, "message": message},
            timeout=3,
        )
    except Exception:
        pass


def _post_urls(urls: dict) -> None:
    """Envía las URLs públicas al proceso de Uvicorn."""
    try:
        requests.post(f"{SERVER_URL}/api/_set_urls", json=urls, timeout=5)
    except Exception as e:
        print(f"[VS] [WARN] No se pudieron enviar URLs al panel: {e}", flush=True)


def esperar_servidor(server_process, timeout: int = 60) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if server_process.poll() is not None:
            raise RuntimeError("El servidor web terminó inesperadamente.")
        try:
            if requests.get(f"{SERVER_URL}/ping", timeout=2).ok:
                print(f"[VS] [OK] Servidor local listo en el puerto {PORT}.", flush=True)
                return
        except requests.RequestException:
            pass
        time.sleep(1)
    raise RuntimeError("El servidor web no respondió a tiempo.")


def main() -> None:
    print(f"[VS] Iniciando servidor web en puerto {PORT}...", flush=True)

    # 1) Uvicorn en subproceso
    server_process = subprocess.Popen(
        [
            sys.executable, "-u", "-m", "uvicorn",
            "panel_server:app",
            "--host", PANEL_HOST,
            "--port", str(PORT),
        ],
        cwd=str(_HERE),
    )
    esperar_servidor(server_process)

    # 2) Levantar cloudflared.exe (HTTP/2 a 127.0.0.1) + flaregui (IPv4 forzado)
    _post_log("STEP", "Levantando túneles (cloudflared + flaregui)…")
    tuneles = iniciar_tuneles(PORT)

    urls = {
        "cloudflared": tuneles.get("cloudflared", {}).get("url"),
        "flaregui": tuneles.get("flaregui", {}).get("url"),
    }
    _post_urls(urls)

    cf_url = urls["cloudflared"]
    fg_url = urls["flaregui"]

    if cf_url:
        _post_log("OK", f"🌐 Cloudflared: {cf_url}")
    else:
        _post_log("WARN", "⚠️ Cloudflared no devolvió URL (revisa la consola)")
    if fg_url:
        _post_log("OK", f"🌐 FlareGUI: {fg_url}")
    else:
        _post_log("WARN", "⚠️ FlareGUI no devolvió URL")

    print("\n========================================================", flush=True)
    print(f"✅ PANEL (Cloudflared): {cf_url or 'SIN URL'}", flush=True)
    print(f"✅ PANEL (FlareGUI):    {fg_url or 'SIN URL'}", flush=True)
    print("========================================================\n", flush=True)

    try:
        while True:
            time.sleep(10)
            if server_process.poll() is not None:
                print("[VS] [ERROR] El servidor web ha caído.", flush=True)
                break
    except KeyboardInterrupt:
        print("[VS] Saliendo...", flush=True)


if __name__ == "__main__":
    main()