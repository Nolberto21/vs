"""tunnel.py — Descarga cloudflared.exe y levanta cloudflared + flaregui a la vez.

cloudflared se ejecuta apuntando a http://127.0.0.1:{port} (IPv4 explícito)
para evitar el 502 Bad Gateway causado por localhost -> ::1 (IPv6) en Windows.
"""

from __future__ import annotations

import os
import re
import sys
import time
import logging
import shutil
import subprocess
import threading
from pathlib import Path
from typing import Optional, Tuple, List, Dict

import requests

log = logging.getLogger(__name__)

_URL_RE = re.compile(r"https://[a-zA-Z0-9-]+\.trycloudflare\.com")

_HERE = Path(__file__).resolve().parent
CLOUDFLARED_EXE = _HERE / "cloudflared.exe"
CLOUDFLARED_URL = (
    "https://github.com/cloudflare/cloudflared/releases/latest/download/"
    "cloudflared-windows-amd64.exe"
)
FLAREGUI_LOG = _HERE / "flaregui_output.log"
CLOUDFLARED_LOG = _HERE / "cloudflared_output.log"


def asegurar_cloudflared() -> Path:
    """Descarga cloudflared.exe si no existe o está vacío."""
    if CLOUDFLARED_EXE.exists() and CLOUDFLARED_EXE.stat().st_size > 1_000_000:
        return CLOUDFLARED_EXE

    print(f"[Cloudflared] Descargando {CLOUDFLARED_URL} ...", flush=True)
    log.info(f"[Cloudflared] Descargando {CLOUDFLARED_URL}")

    tmp = CLOUDFLARED_EXE.with_suffix(".exe.part")
    with requests.get(CLOUDFLARED_URL, stream=True, timeout=120) as r:
        r.raise_for_status()
        total = int(r.headers.get("Content-Length", 0))
        done = 0
        with open(tmp, "wb") as f:
            for chunk in r.iter_content(chunk_size=256 * 1024):
                if not chunk:
                    continue
                f.write(chunk)
                done += len(chunk)
                if total and done % (5 * 1024 * 1024) < 256 * 1024:
                    print(f"[Cloudflared] {done*100//total}% ({done//1048576} MB)", flush=True)

    os.replace(tmp, CLOUDFLARED_EXE)
    print(f"[Cloudflared] [OK] Guardado en {CLOUDFLARED_EXE} "
          f"({CLOUDFLARED_EXE.stat().st_size} bytes)", flush=True)
    return CLOUDFLARED_EXE


def _parse_url_from_file(path: Path) -> Optional[str]:
    try:
        content = path.read_text(encoding="utf-8", errors="replace")
        m = _URL_RE.search(content)
        if m:
            return m.group(0)
    except Exception:
        pass
    return None


def _iniciar_cloudflared(port: int, timeout: int = 45) -> Tuple[Optional[subprocess.Popen], Optional[str]]:
    """Lanza cloudflared apuntando a 127.0.0.1 (IPv4)."""
    try:
        exe = asegurar_cloudflared()
    except Exception as e:
        print(f"[Cloudflared] [ERROR] No se pudo descargar: {e}", flush=True)
        return None, None

    CLOUDFLARED_LOG.write_text("", encoding="utf-8")
    f_out = open(CLOUDFLARED_LOG, "a", encoding="utf-8")

    cmd = [
        str(exe),
        "tunnel",
        "--url", f"http://127.0.0.1:{port}",
        "--no-autoupdate",
        "--loglevel", "info",
    ]
    print(f"[Cloudflared] Ejecutando: {' '.join(cmd)}", flush=True)

    try:
        proc = subprocess.Popen(
            cmd,
            stdout=f_out,
            stderr=subprocess.STDOUT,
            text=True,
            cwd=str(_HERE),
        )
    except Exception as e:
        print(f"[Cloudflared] [ERROR] Popen falló: {e}", flush=True)
        f_out.close()
        return None, None

    url = None
    for seg in range(timeout):
        time.sleep(1)
        if proc.poll() is not None:
            print(f"[Cloudflared] [WARN] Proceso terminó en seg {seg}", flush=True)
            break
        url = _parse_url_from_file(CLOUDFLARED_LOG)
        if url:
            break

    if url:
        print(f"[Cloudflared] [OK] URL detectada: {url}", flush=True)
        return proc, url

    try:
        lines = CLOUDFLARED_LOG.read_text(encoding="utf-8", errors="replace").splitlines()
        print("[Cloudflared] Últimas líneas del log:", flush=True)
        for line in lines[-10:]:
            print("  ", line, flush=True)
    except Exception:
        pass
    return proc, None


def _iniciar_flaregui(port: int, timeout: int = 45) -> Tuple[Optional[subprocess.Popen], Optional[str]]:
    """Lanza flaregui como segundo túnel (por si se necesita)."""
    npx = shutil.which("npx") or ("npx.cmd" if os.name == "nt" else "npx")
    cmd = f'"{npx}" -y flaregui --port {port}' if " " in npx else f"{npx} -y flaregui --port {port}"

    FLAREGUI_LOG.write_text("", encoding="utf-8")
    f_out = open(FLAREGUI_LOG, "a", encoding="utf-8")

    print(f"[FlareGUI] Ejecutando: {cmd}", flush=True)
    try:
        proc = subprocess.Popen(
            cmd,
            shell=True,
            stdout=f_out,
            stderr=subprocess.STDOUT,
            text=True,
            cwd=str(_HERE),
        )
    except Exception as e:
        print(f"[FlareGUI] [ERROR] Popen falló: {e}", flush=True)
        f_out.close()
        return None, None

    url = None
    for seg in range(timeout):
        time.sleep(1)
        if proc.poll() is not None:
            print(f"[FlareGUI] [WARN] Proceso terminó en seg {seg}", flush=True)
            break
        url = _parse_url_from_file(FLAREGUI_LOG)
        if url:
            break

    if url:
        print(f"[FlareGUI] [OK] URL detectada: {url}", flush=True)
        return proc, url

    return proc, None


def iniciar_tuneles(port: int) -> Dict[str, dict]:
    """Levanta cloudflared.exe y flaregui en paralelo.

    Devuelve:
      {
        "cloudflared": {"proc": Popen, "url": str|None},
        "flaregui":    {"proc": Popen, "url": str|None},
      }
    """
    print(f"\n=== Levantando túneles para http://127.0.0.1:{port} ===", flush=True)
    result: Dict[str, dict] = {}

    # 1) cloudflared directo a 127.0.0.1 (IPv4) -> método principal
    proc_cf, url_cf = _iniciar_cloudflared(port)
    result["cloudflared"] = {"proc": proc_cf, "url": url_cf}

    # 2) flaregui en paralelo (respaldo)
    proc_fg, url_fg = _iniciar_flaregui(port)
    result["flaregui"] = {"proc": proc_fg, "url": url_fg}

    print("\n================ URLs PÚBLICAS ================", flush=True)
    if url_cf:
        print(f"🌐 Cloudflared (recomendada): {url_cf}", flush=True)
    else:
        print("⚠️ Cloudflared: sin URL", flush=True)
    if url_fg:
        print(f"🌐 FlareGUI:                  {url_fg}", flush=True)
    else:
        print("⚠️ FlareGUI: sin URL", flush=True)
    print("===============================================\n", flush=True)

    return result


# Compatibilidad con versiones anteriores que llamaban a iniciar_flaregui(port)
def iniciar_flaregui(port: int = 3000, max_intentos: int = 1, timeout_por_intento: int = 45):
    proc, url = _iniciar_flaregui(port, timeout_por_intento)
    return proc, url