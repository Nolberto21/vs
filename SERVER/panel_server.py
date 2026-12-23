"""panel_server.py — FastAPI + SSE + puente IPv6 [::1]:3000 -> 127.0.0.1:3000."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import socket
from pathlib import Path
from typing import Optional, Dict

from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import (
    HTMLResponse, JSONResponse, StreamingResponse, FileResponse,
)
from fastapi.staticfiles import StaticFiles

from config import LAYOUT_DIR, PANEL_PORT
from state import STATE
from workloads import WORKLOADS, LANGUAGES, EDITIONS, YEARS, WORKLOAD_BY_ID
from todus_helper import ToDusHelper
from master_json import load_master, save_master, workload_key_prefix

log = logging.getLogger(__name__)

app = FastAPI(title="VS Offline Uploader Panel")

_STATIC_DIR = Path(__file__).resolve().parent / "static"
app.mount("/static", StaticFiles(directory=str(_STATIC_DIR)), name="static")

_public_urls: Dict[str, Optional[str]] = {"cloudflared": None, "flaregui": None}


def set_public_urls(urls: Dict[str, Optional[str]]) -> None:
    _public_urls.update(urls)
    STATE.set_public_urls(_public_urls)


async def _start_ipv6_bridge(target_port: int) -> None:
    """Escucha en [::1]:target_port y reenvía a 127.0.0.1:target_port."""
    async def handle(reader, writer):
        try:
            r2, w2 = await asyncio.open_connection("127.0.0.1", target_port)
        except Exception:
            writer.close()
            return

        async def pipe(r, w):
            try:
                while True:
                    data = await r.read(65536)
                    if not data:
                        break
                    w.write(data)
                    await w.drain()
            except Exception:
                pass
            finally:
                try:
                    w.close()
                except Exception:
                    pass

        await asyncio.gather(pipe(reader, w2), pipe(r2, writer))

    try:
        sock = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
        sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("::1", target_port))
        sock.listen(128)
        sock.setblocking(False)
        await asyncio.start_server(handle, sock=sock)
        log.info(f"[ipv6-bridge] [::1]:{target_port} -> 127.0.0.1:{target_port}")
    except Exception as e:
        log.warning(f"[ipv6-bridge] No se pudo abrir [::1]:{target_port}: {e}")


@app.on_event("startup")
async def _startup():
    STATE.set_loop(asyncio.get_running_loop())
    await _start_ipv6_bridge(PANEL_PORT)


@app.get("/ping")
async def ping():
    return {"status": "ok"}


@app.get("/", response_class=HTMLResponse)
async def index():
    return FileResponse(_STATIC_DIR / "index.html")


@app.get("/api/state")
async def api_state():
    return JSONResponse({
        **STATE.snapshot(),
        "public_urls": _public_urls,
        "public_url": _public_urls.get("cloudflared") or _public_urls.get("flaregui"),
    })


@app.get("/api/events")
async def api_events(request: Request):
    async def gen():
        q = STATE.subscribe()
        try:
            yield f"data: {json.dumps({'type': 'state', 'state': STATE.snapshot(), 'public_urls': _public_urls})}\n\n"
            for e in STATE.logs[-200:]:
                yield f"data: {json.dumps({'type': 'log', 'entry': {'ts': e.ts, 'level': e.level, 'message': e.message}})}\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    payload = await asyncio.wait_for(q.get(), timeout=15)
                    if payload.get("type") == "state":
                        payload["public_urls"] = _public_urls
                    yield f"data: {json.dumps(payload)}\n\n"
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            STATE.unsubscribe(q)

    return StreamingResponse(gen(), media_type="text/event-stream")


@app.post("/api/_set_urls")
async def _api_set_urls(req: Request):
    body = await req.json()
    set_public_urls(body)
    return JSONResponse({"ok": True})


@app.post("/api/_log")
async def _api_log(req: Request):
    body = await req.json()
    STATE.log(str(body.get("level", "INFO")), str(body.get("message", "")))
    return JSONResponse({"ok": True})


@app.get("/api/workloads")
async def api_workloads():
    return JSONResponse({
        "workloads": [{"id": w.id, "display_name": w.display_name, "estimated_gb": w.estimated_gb} for w in WORKLOADS],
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
    if STATE.status == "RUNNING":
        raise HTTPException(409, "Ya hay un job en ejecución")
    body = await req.json()
    workload_id = str(body.get("workload", ""))
    if workload_id not in WORKLOAD_BY_ID:
        raise HTTPException(400, f"Workload desconocido: {workload_id}")

    from main import run_job
    asyncio.create_task(run_job(
        year=int(body.get("year", 2026)),
        edition=str(body.get("edition", "community")).lower(),
        language=str(body.get("language", "es-ES")),
        workload_id=workload_id,
        include_recommended=bool(body.get("include_recommended", True)),
        include_optional=bool(body.get("include_optional", False)),
        force=bool(body.get("force", False)),
    ))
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