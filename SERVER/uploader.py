"""uploader.py — Subida cruda del layout de un workload a ToDus.

Escanea C:/vs_layout tras `vs_community.exe --layout`, calcula sha256 por
archivo, compara con master.json existente y sube solo lo que falta.
"""

from __future__ import annotations

import os
import hashlib
import asyncio
import logging
from dataclasses import dataclass
from typing import List, Dict, Optional, Callable, Awaitable

from todus_helper import ToDusHelper

log = logging.getLogger(__name__)


@dataclass
class LocalFile:
    rel_path: str      # relativo a LAYOUT_DIR, con '/' como separador
    abs_path: str
    size: int
    sha256: str


@dataclass
class UploadFileInfo:
    rel_path: str
    size: int
    sha256: str
    key: str


def scan_layout(layout_dir: str) -> List[LocalFile]:
    """Recorre un layout y devuelve la lista de archivos con hash."""
    out: List[LocalFile] = []
    layout_dir = os.path.abspath(layout_dir)
    for root, _, files in os.walk(layout_dir):
        for name in files:
            abs_path = os.path.join(root, name)
            rel = os.path.relpath(abs_path, layout_dir).replace("\\", "/")
            try:
                size = os.path.getsize(abs_path)
                sha = _sha256_file(abs_path)
            except OSError as e:
                log.warning(f"No se pudo leer {abs_path}: {e}")
                continue
            out.append(LocalFile(rel, abs_path, size, sha))
    return out


def _sha256_file(path: str, chunk: int = 1024 * 1024) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(chunk)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def plan_upload(
    files: List[LocalFile],
    already: Dict[str, dict],  # rel_path -> {"sha256", "size"}
    force: bool = False,
) -> List[LocalFile]:
    """Decide qué archivos hay que subir.

    - force=True: sube todos (ignora master.json).
    - force=False: omite los que ya están en `already` con mismo sha256 y tamaño.
    """
    if force:
        return files
    pending = []
    for f in files:
        prev = already.get(f.rel_path)
        if prev and prev.get("sha256") == f.sha256 and prev.get("size") == f.size:
            continue
        pending.append(f)
    return pending


async def upload_files(
    helper: ToDusHelper,
    workload_id: str,
    files: List[LocalFile],
    key_prefix: str,                # ej: nc/vs/2026/community/es-ES/<workload>
    progress_cb: Optional[Callable[[int, int, str], Awaitable[None]]] = None,
    cancel_event: Optional[asyncio.Event] = None,
    max_retries: int = 2,
) -> Dict[str, UploadFileInfo]:
    """Sube una lista de archivos secuencialmente, con reintentos.

    progress_cb(done, total, current_rel) se llama al completar cada archivo.
    Devuelve dict rel_path -> UploadFileInfo.
    """
    uploaded: Dict[str, UploadFileInfo] = {}
    total = len(files)
    done = 0

    for f in files:
        if cancel_event and cancel_event.is_set():
            raise InterruptedError("Subida cancelada")

        key = f"{key_prefix}/{f.rel_path}"

        last_err = None
        for attempt in range(max_retries + 1):
            if cancel_event and cancel_event.is_set():
                raise InterruptedError("Subida cancelada")

            res = await asyncio.to_thread(
                helper.upload_file,
                f.abs_path,
                key,
            )
            if res.success:
                uploaded[f.rel_path] = UploadFileInfo(
                    rel_path=f.rel_path,
                    size=f.size,
                    sha256=f.sha256,
                    key=res.key,
                )
                break
            last_err = res.error
            if attempt < max_retries:
                await asyncio.sleep(2 * (attempt + 1))
        else:
            raise RuntimeError(
                f"No se pudo subir {f.rel_path} tras {max_retries+1} intentos: {last_err}"
            )

        done += 1
        if progress_cb:
            await progress_cb(done, total, f.rel_path)

    return uploaded