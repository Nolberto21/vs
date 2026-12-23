"""tunnel.py — Solo cloudflared.exe directo a 127.0.0.1 con URL visible en Action."""

from __future__ import annotations

import os
import re
import time
import logging
import shutil
import subprocess
import threading
from pathlib import Path
from typing import Optional, Tuple

import requests

log = logging.getLogger(__name__)

_URL_RE = re.compile(r"https://[a-zA-Z0-9-]+\.trycloudflare\.com")
_HERE = Path(__file__).resolve().parent
CLOUDFLARED_EXE = _HERE / "cloudflared.exe"
CLOUDFLARED_LOG = _HERE / "cloudflared_output.log"
CLOUDFLARED_URL = (
    "https://github.com/cloudflare/cloudflared/releases/latest/download/"
    "cloudflared-windows-amd64.exe"
)


def _notice(msg: str) -> None:
    if os.environ.get("GITHUB_ACTIONS") == "true":
        print(f"::notice title=VS-Panel::{msg}", flush=True)
    print(msg, flush=True)


def _error(msg: str) -> None:
    if os.environ.get("GITHUB_ACTIONS") == "true":
        print(f"::error title=VS-Panel::{msg}", flush=True)
    print(msg, flush=True)


def asegurar_cloudflared() -> Path:
    """Usa cloudflared del PATH si existe; si no, lo descarga a SERVER/cloudflared.exe."""
    in_path = shutil.which("cloudflared")
    if in_path:
        print(f"[Cloudflared] Usando binario en PATH: {in_path}", flush=True)
        return Path(in_path)

    if CLOUDFLARED_EXE.exists() and CLOUDFLARED_EXE.stat().st_size > 5_000_000:
        return CLOUDFLARED_EXE

    print(f"[Cloudflared] Descargando {CLOUDFLARED_URL} ...", flush=True)
    tmp = CLOUDFLARED_EXE.with_suffix(".exe.part")
    with requests.get(CLOUDFLARED_URL, stream=True, timeout=(15, 300), allow_redirects=True) as r:
        r.raise_for_status()
        total = int(r.headers.get("Content-Length", 0))
        done = 0
        with open(tmp, "wb") as f:
            for chunk in r.iter_content(chunk_size=256 * 1024):
                if not chunk:
                    continue
                f.write(chunk)
                done += len(chunk)
                if total and done % (3 * 1024 * 1024) < 256 * 1024:
                    print(f"[Cloudflared] {done * 100 // total}%", flush=True)
    os.replace(tmp, CLOUDFLARED_EXE)
    print(f"[Cloudflared] [OK] {CLOUDFLARED_EXE.stat().st_size} bytes", flush=True)
    return CLOUDFLARED_EXE


def _stream_log(path: Path) -> None:
    def _run():
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                while True:
                    line = f.readline()
                    if line:
                        print(f"[cloudflared] {line.rstrip()}", flush=True)
                    else:
                        time.sleep(0.25)
        except Exception:
            pass
    threading.Thread(target=_run, daemon=True).start()


def _parse_url(path: Path) -> Optional[str]:
    try:
        m = _URL_RE.search(path.read_text(encoding="utf-8", errors="replace"))
        return m.group(0) if m else None
    except Exception:
        return None


def iniciar_cloudflared(port: int, timeout: int = 60) -> Tuple[Optional[subprocess.Popen], Optional[str]]:
    """Lanza cloudflared apuntando a http://127.0.0.1:{port} (IPv4)."""
    try:
        exe = asegurar_cloudflared()
    except Exception as e:
        _error(f"Cloudflared no disponible: {e}")
        return None, None

    CLOUDFLARED_LOG.write_text("", encoding="utf-8")
    f_out = open(CLOUDFLARED_LOG, "a", encoding="utf-8")
    _stream_log(CLOUDFLARED_LOG)

    cmd = [
        str(exe), "tunnel",
        "--url", f"http://127.0.0.1:{port}",
        "--no-autoupdate",
        "--loglevel", "info",
    ]
    print(f"[Cloudflared] {' '.join(cmd)}", flush=True)

    proc = subprocess.Popen(
        cmd, stdout=f_out, stderr=subprocess.STDOUT, text=True, cwd=str(_HERE),
    )

    url = None
    for seg in range(timeout):
        time.sleep(1)
        if proc.poll() is not None:
            print(f"[Cloudflared] Terminó en seg {seg}", flush=True)
            break
        url = _parse_url(CLOUDFLARED_LOG)
        if url:
            break

    if not url:
        _error("Cloudflared no devolvió URL")
        return proc, None

        # Bloque visible en ASCII puro (seguro en cp1252 / GitHub Actions)
    print("\n============================================================", flush=True)
    print("  PANEL URL (copia esta linea):", flush=True)
    print(f"  {url}", flush=True)
    print("============================================================\n", flush=True)

    if os.environ.get("GITHUB_ACTIONS") == "true":
        print(f"::notice title=VS-Panel::PANEL URL -> {url}", flush=True)

    return proc, url

    # Anotación resaltada arriba en la pestaña Actions
    _notice(f"PANEL URL -> {url}")

    return proc, url