"""vs_downloader.py — Descarga bootstrapper y ejecuta --layout."""

from __future__ import annotations

import asyncio
import os
import time
from typing import Optional

import requests

from config import LAYOUT_DIR, BOOTSTRAPPER_PATH
from workloads import bootstrapper_url
from state import STATE


def download_bootstrapper(year: int, edition: str, progress_cb=None) -> str:
    """Descarga el bootstrapper de VS al path configurado."""
    url = bootstrapper_url(year, edition)
    STATE.log_info(f"Descargando bootstrapper: {url}")

    with requests.get(url, stream=True, timeout=120) as r:
        r.raise_for_status()
        total = int(r.headers.get("Content-Length", 0))
        done = 0
        with open(BOOTSTRAPPER_PATH, "wb") as f:
            for chunk in r.iter_content(chunk_size=256 * 1024):
                if not chunk:
                    continue
                f.write(chunk)
                done += len(chunk)
                if progress_cb:
                    progress_cb(done, total)

    STATE.log_ok(f"Bootstrapper descargado ({os.path.getsize(BOOTSTRAPPER_PATH)} bytes)")
    return BOOTSTRAPPER_PATH


async def create_layout(
    workload_id: str,
    language: str,
    include_recommended: bool,
    include_optional: bool,
    cancel_event: Optional[asyncio.Event] = None,
    estimated_gb: float = 10.0,
) -> str:
    """Ejecuta el bootstrapper en modo layout para un workload."""
    os.makedirs(LAYOUT_DIR, exist_ok=True)

    args = [
        BOOTSTRAPPER_PATH,
        "--layout", LAYOUT_DIR,
        "--add", workload_id,
        "--lang", language,
        "--passive",
    ]
    if include_recommended:
        args.append("--includeRecommended")
    if include_optional:
        args.append("--includeOptional")

    STATE.log_info("Ejecutando: " + " ".join(args))

    proc = await asyncio.create_subprocess_exec(
        *args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )

    size_total_est = int(estimated_gb * 1024 ** 3)
    start = time.time()
    last_emit = 0.0

    async def _pump():
        while True:
            line = await proc.stdout.readline()
            if not line:
                break
            txt = line.decode("utf-8", errors="replace").rstrip()
            if txt:
                STATE.log_debug(f"[vs] {txt}")

    pump_task = asyncio.create_task(_pump())

    while proc.returncode is None:
        if cancel_event and cancel_event.is_set():
            proc.terminate()
            await proc.wait()
            pump_task.cancel()
            raise InterruptedError("Layout cancelado")

        now = time.time()
        if now - last_emit >= 2.0:
            size_now = _dir_size(LAYOUT_DIR)
            STATE.update_progress(
                phase="layout",
                phase_detail=f"Descargando layout de {workload_id}",
                bytes_done=size_now,
                bytes_total=size_total_est,
            )
            last_emit = now

        await asyncio.sleep(1)

    await pump_task

    if proc.returncode != 0:
        raise RuntimeError(f"El bootstrapper falló con código {proc.returncode}")

    STATE.log_ok(f"Layout creado en {LAYOUT_DIR} ({_dir_size(LAYOUT_DIR)} bytes)")
    return LAYOUT_DIR


def _dir_size(path: str) -> int:
    total = 0
    if not os.path.isdir(path):
        return 0
    for root, _, files in os.walk(path):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    return total