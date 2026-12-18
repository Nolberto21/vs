"""vs_downloader.py — Descarga el bootstrapper y crea el layout del workload."""
import asyncio
import os
import time
import requests

from vs_config import (
    BOOTSTRAPPER, BOOTSTRAPPER_URLS, EDITION, LANGUAGE,
    LAYOUT_DIR, INCLUDE_RECOMMENDED, INCLUDE_OPTIONAL,
)

# Estimación de tamaño final del layout por workload (GB).
# Sirve solo para calcular % y ETA aproximados; el tamaño real se mide del disco.
_ESTIMATED_GB = {
    "Microsoft.VisualStudio.Workload.CoreEditor": 0.6,
    "Microsoft.VisualStudio.Workload.ManagedDesktop": 7.0,
    "Microsoft.VisualStudio.Workload.NetWeb": 10.0,
    "Microsoft.VisualStudio.Workload.NativeDesktop": 18.0,
    "Microsoft.VisualStudio.Workload.Universal": 12.0,
    "Microsoft.VisualStudio.Workload.Data": 4.0,
    "Microsoft.VisualStudio.Workload.ManagedGame": 6.0,
    "Microsoft.VisualStudio.Workload.NativeGame": 16.0,
    "Microsoft.VisualStudio.Workload.Node": 3.0,
    "Microsoft.VisualStudio.Workload.Python": 2.5,
}
_DEFAULT_ESTIMATED_GB = 10.0


def download_bootstrapper(progress_cb=None):
    url = BOOTSTRAPPER_URLS.get(EDITION)
    if not url:
        raise ValueError(f"Edición no soportada: {EDITION}")

    with requests.get(url, stream=True, timeout=60) as r:
        r.raise_for_status()
        total = int(r.headers.get("Content-Length", 0))
        done = 0
        with open(BOOTSTRAPPER, "wb") as f:
            for chunk in r.iter_content(chunk_size=256 * 1024):
                if not chunk:
                    continue
                f.write(chunk)
                done += len(chunk)
                if progress_cb:
                    progress_cb(done, total)
    return BOOTSTRAPPER


async def create_layout(workload, progress_cb=None, cancel_event=None,
                        estimated_gb=None):
    """
    Ejecuta el bootstrapper en modo layout (async) y reporta progreso.
    progress_cb(size_now, size_total, elapsed) se invoca cada 3 s.
    size_total es una estimación basada en el workload.
    """
    args = [
        BOOTSTRAPPER,
        "--layout", LAYOUT_DIR,
        "--add", workload,
        "--lang", LANGUAGE,
        "--quiet",
    ]
    if INCLUDE_RECOMMENDED:
        args.append("--includeRecommended")
    if INCLUDE_OPTIONAL:
        args.append("--includeOptional")

    if estimated_gb is None:
        estimated_gb = _ESTIMATED_GB.get(workload, _DEFAULT_ESTIMATED_GB)
    size_total_est = int(estimated_gb * 1024 ** 3)

    proc = await asyncio.create_subprocess_exec(
        *args,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
    )

    start = time.time()

    while proc.returncode is None:
        if cancel_event is not None and cancel_event.is_set():
            proc.terminate()
            await proc.wait()
            raise InterruptedError("Layout cancelado")

        if progress_cb:
            size_now = _dir_size(LAYOUT_DIR)
            elapsed = time.time() - start
            await progress_cb(size_now, size_total_est, elapsed)

        await asyncio.sleep(3)

    if proc.returncode != 0:
        raise RuntimeError(f"El bootstrapper falló con código {proc.returncode}")

    return LAYOUT_DIR


def _dir_size(path):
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
