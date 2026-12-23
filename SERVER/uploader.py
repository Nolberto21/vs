"""uploader.py — Subida cruda del layout a ToDus con alias cortos."""

from __future__ import annotations

import os
import hashlib
import asyncio
import time
import logging
from dataclasses import dataclass
from typing import List, Dict, Optional, Callable, Awaitable

from todus_helper import ToDusHelper

log = logging.getLogger(__name__)

# Longitud máx. de cada componente de ruta en ToDus (con margen)
MAX_COMPONENT = 40
# Longitud máx. total de la key relativa
MAX_REL_LEN = 200


@dataclass
class LocalFile:
    rel_path: str
    abs_path: str
    size: int
    sha256: str


@dataclass
class UploadFileInfo:
    rel_path: str
    size: int
    sha256: str
    key: str


def _safe_short_name(rel_path: str, sha256: str) -> str:
    """Devuelve un nombre corto y único (hash + extensión original)."""
    base = os.path.basename(rel_path)
    _, ext = os.path.splitext(base)
    ext = ext.lower()
    if len(ext) > 10:
        ext = ""
    h = hashlib.sha1(rel_path.encode("utf-8")).hexdigest()[:16]
    return f"{h}{ext}"


def short_rel_for(rel_path: str) -> str:
    """Ruta corta en ToDus para un rel_path del layout.

    Estructura:
      s/<2 primeros del hash>/<hash>.<ext>
    Ej.: packages/foo.vsix -> s/1a/1abc...9f.vsix
    """
    if len(rel_path) <= MAX_REL_LEN and not _has_long_component(rel_path):
        return rel_path
    short = _safe_short_name(rel_path, "")
    h = short[:16]
    return f"s/{h[:2]}/{short}"


def _has_long_component(rel_path: str) -> bool:
    return any(len(part) > MAX_COMPONENT for part in rel_path.split("/"))


def scan_layout(layout_dir: str) -> List[LocalFile]:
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
    already: Dict[str, dict],   # rel_path -> {"sha256", "size"}
    force: bool = False,
) -> List[LocalFile]:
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
    key_prefix: str,
    progress_cb: Optional[Callable[[int, int, int, int, str], Awaitable[None]]] = None,
    cancel_event: Optional[asyncio.Event] = None,
    max_retries: int = 2,
) -> Dict[str, UploadFileInfo]:
    """Sube cada archivo usando una key CORTA en ToDus.

    Devuelve dict rel_path (real) -> UploadFileInfo con key (corta).
    """
    uploaded: Dict[str, UploadFileInfo] = {}
    total_files = len(files)
    total_bytes = sum(f.size for f in files)
    bytes_done = 0
    files_done = 0
    loop = asyncio.get_running_loop()

    for f in files:
        if cancel_event and cancel_event.is_set():
            raise InterruptedError("Subida cancelada")

        short_rel = short_rel_for(f.rel_path)
        key = f"{key_prefix}/{short_rel}"
        base_bytes = bytes_done
        last_emit = [0.0]

        def _file_progress(current_uploaded: int, current_total: int):
            now = time.time()
            if current_uploaded < current_total and now - last_emit[0] < 0.5:
                return
            last_emit[0] = now
            if progress_cb:
                asyncio.run_coroutine_threadsafe(
                    progress_cb(
                        base_bytes + current_uploaded,
                        total_bytes,
                        files_done,
                        total_files,
                        f.rel_path,
                    ),
                    loop,
                )

        last_err = None
        for attempt in range(max_retries + 1):
            if cancel_event and cancel_event.is_set():
                raise InterruptedError("Subida cancelada")

            res = await asyncio.to_thread(
                helper.upload_file,
                f.abs_path,
                key,
                _file_progress,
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

        bytes_done += f.size
        files_done += 1
        if progress_cb:
            await progress_cb(bytes_done, total_bytes, files_done, total_files, f.rel_path)

    return uploaded