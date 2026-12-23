"""panel_server.py — FastAPI + SSE para el panel de control.

Se arranca en un thread desde main.py. El job NO arranca automáticamente:
se dispara cuando el usuario pulsa "Iniciar" en el HTML → POST /api/start.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import threading
import time
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import (
    HTMLResponse, JSONResponse, StreamingResponse, FileResponse,
)
from fastapi.staticfiles import StaticFiles

from config import PANEL_HOST, PANEL_PORT, LAYOUT_DIR
from state import STATE
from workloads import WORKLOADS, LANGUAGES, EDITIONS, YEARS, WORKLOAD_BY_ID
from todus_helper import ToDusHelper
from master_json import load_master, save_master, workload_key_prefix
from tunnel import iniciar_flaregui

log = logging.getLogger(__name__)

app = FastAPI(title="VS Offline Uploader Panel")

_STATIC_DIR = Path(__file__).parent / "static"
app.mount("/static", StaticFiles(directory=str(_STATIC_DIR)), name="static")

_flaregui_proc = None
_public_url: Optional[str] = None

# Referencia al job en ejecución (para poder cancelar)
_job_runner = None


# ─── Rutas ────────────────────────────────────────────────────────────────

@app.get("/", response_class=HTMLResponse)
async def index():
    return FileResponse(_STATIC_DIR / "index.html")


@app.get("/api/state")
async def api_state():
    return JSONResponse({
        **STATE.snapshot(),
        "public_url": _public_url,
    })


@app.get("/api/events")
async def api_events(request: Request):
    async def gen():
        q = STATE.subscribe()
        try:
            initial = {
                "type": "state",
                "state": STATE.snapshot(),
                "public_url": _public_url,
            }
            yield f"data: {json.dumps(initial)}\n\n"

            for e in STATE.logs[-200:]:
                payload = {
                    "type": "log",
                    "entry": {"ts": e.ts, "level": e.level, "message": e.message},
                }
                yield f"data: {json.dumps(payload)}\n\n"

            while True:
                if await request.is_disconnected():
                    break
                try:
                    payload = await asyncio.wait_for(q.get(), timeout=15)
                    if payload.get("type") == "state":
                        payload["public_url"] = _public_url
                    yield f"data: {json.dumps(payload)}\n\n"
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            STATE.unsubscribe(q)

    return StreamingResponse(gen(), media_type="text/event-stream")


@app.get("/api/workloads")
async def api_workloads():
    return JSONResponse({
        "workloads": [
            {"id": w.id, "display_name": w.display_name,
             "estimated_gb": w.estimated_gb}
            for w in WORKLOADS
        ],
        "languages": [{"code": c, "label": lbl} for c, lbl in LANGUAGES],
        "editions": [{"id": i, "label": lbl} for i, lbl in EDITIONS],
        "years": [{"year": y, "channel": ch} for y, ch in YEARS],
    })


@app.get("/api/master")
async def api_master(year: int, edition: str, language: str):
    helper = ToDusHelper()
    data = await asyncio.to_thread(load_master, helper, year, edition, language)
    return JSONResponse(data)


@app.post("/api/start")
async def api_start(req: Request):
    """Dispara el pipeline (descarga + hash + subida) con los parámetros del HTML."""
    global _job_runner

    if STATE.status == "RUNNING":
        raise HTTPException(409, "Ya hay un job en ejecución")

    body = await req.json()

    year = int(body.get("year", 2026))
    edition = str(body.get("edition", "community")).lower()
    language = str(body.get("language", "es-ES"))
    workload_id = str(body.get("workload", ""))
    include_recommended = bool(body.get("include_recommended", True))
    include_optional = bool(body.get("include_optional", False))
    force = bool(body.get("force", False))

    workload = WORKLOAD_BY_ID.get(workload_id)
    if not workload:
        raise HTTPException(400, f"Workload desconocido: {workload_id}")

    # Import diferido para no cargar main.py en import-time del panel
    from main import run_job

    _job_runner = threading.Thread(
        target=lambda: asyncio.run(run_job(
            year=year,
            edition=edition,
            language=language,
            workload_id=workload_id,
            include_recommended=include_recommended,
            include_optional=include_optional,
            force=force,
        )),
        daemon=True,
        name="vs_job",
    )
    _job_runner.start()

    return JSONResponse({"ok": True, "message": "Job lanzado"})


@app.post("/api/delete-remote")
async def api_delete_remote(req: Request):
    body = await req.json()
    year = int(body["year"])
    edition = body["edition"].lower()
    language = body["language"]
    workload = body["workload"]

    helper = ToDusHelper()
    prefix = workload_key_prefix(year, edition, language, workload)

    def _do():
        n = helper.delete_prefix(prefix)
        master = load_master(helper, year, edition, language)
        if workload in master.get("workloads", {}):
            del master["workloads"][workload]
            save_master(helper, year, edition, language, master)
        return n

    deleted = await asyncio.to_thread(_do)
    STATE.log_info(f"🗑️ Borrado remoto: {workload} → {deleted} archivos")
    return JSONResponse({"ok": True, "deleted_files": deleted})


@app.post("/api/delete-local")
async def api_delete_local(req: Request):
    def _do():
        if os.path.isdir(LAYOUT_DIR):
            shutil.rmtree(LAYOUT_DIR, ignore_errors=True)
            return True
        return False

    ok = await asyncio.to_thread(_do)
    STATE.log_info(f"🗑️ Borrado local: {LAYOUT_DIR} → {ok}")
    return JSONResponse({"ok": True, "deleted": ok})


# ─── Arranque en thread ───────────────────────────────────────────────────

def _esperar_panel(timeout: int = 30) -> bool:
    import requests
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            r = requests.get(f"http://127.0.0.1:{PANEL_PORT}/api/state", timeout=2)
            if r.ok:
                return True
        except Exception:
            pass
        time.sleep(0.5)
    return False


def run_in_thread() -> None:
    """Arranca uvicorn + flaregui en threads daemon."""
    import uvicorn

    def _serve():
        uvicorn.run(
            app,
            host=PANEL_HOST,
            port=PANEL_PORT,
            log_level="warning",
            access_log=False,
        )

    t = threading.Thread(target=_serve, daemon=True, name="uvicorn")
    t.start()

    if not _esperar_panel():
        log.warning("[panel] uvicorn no respondió a tiempo")
        return

    global _flaregui_proc, _public_url

    def _tunnel_thread():
        global _flaregui_proc, _public_url
        proc, url = iniciar_flaregui(PANEL_PORT)
        _flaregui_proc = proc
        _public_url = url
        if url:
            STATE.log_info(f"🌐 Panel público: {url}")
        else:
            STATE.log_warn("⚠️ No se pudo crear el túnel público")

    threading.Thread(target=_tunnel_thread, daemon=True, name="flaregui").start()