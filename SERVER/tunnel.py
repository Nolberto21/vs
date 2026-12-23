"""tunnel.py — cloudflared.exe (descarga directa + HTTP/2) y flaregui (IPv4 forzado)."""

from __future__ import annotations

import os
import re
import time
import logging
import shutil
import subprocess
import threading
from pathlib import Path
from typing import Dict, Optional, Tuple

import requests

log = logging.getLogger(__name__)

_URL_RE = re.compile(r"https://[a-zA-Z0-9-]+\.trycloudflare\.com")

_HERE = Path(__file__).resolve().parent
CLOUDFLARED_EXE = _HERE / "cloudflared.exe"
CLOUDFLARED_URLS = [
    "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe",
    "https://github.com/cloudflare/cloudflared/releases/download/2024.12.2/cloudflared-windows-amd64.exe",
]
CLOUDFLARED_LOG = _HERE / "cloudflared_output.log"
FLAREGUI_LOG = _HERE / "flaregui_output.log"


def asegurar_cloudflared() -> Path:
    """Descarga cloudflared.exe si no existe o está incompleto y verifica que ejecute."""
    if CLOUDFLARED_EXE.exists() and CLOUDFLARED_EXE.stat().st_size > 5_000_000:
        return CLOUDFLARED_EXE

    last_err = None
    for url in CLOUDFLARED_URLS:
        print(f"[Cloudflared] Descargando {url} ...", flush=True)
        try:
            tmp = CLOUDFLARED_EXE.with_suffix(".exe.part")
            with requests.get(url, stream=True, timeout=(15, 300), allow_redirects=True) as r:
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
                            print(f"[Cloudflared] {done*100//total}% ({done//1048576} MB)", flush=True)
            os.replace(tmp, CLOUDFLARED_EXE)
            print(f"[Cloudflared] [OK] Guardado ({CLOUDFLARED_EXE.stat().st_size} bytes)", flush=True)
            # Verificar versión
            v = subprocess.run([str(CLOUDFLARED_EXE), "--version"], capture_output=True, text=True, timeout=15)
            print(f"[Cloudflared] {v.stdout.strip() or v.stderr.strip()}", flush=True)
            return CLOUDFLARED_EXE
        except Exception as e:
            last_err = e
            print(f"[Cloudflared] [WARN] Falló descarga: {e}", flush=True)

    raise RuntimeError(f"No se pudo descargar cloudflared.exe: {last_err}")


def _stream_log_to_console(path: Path, prefix: str, stop_evt: threading.Event) -> None:
    """Lee un archivo de log en tiempo real y lo imprime en consola."""
    def _run():
        f = None
        try:
            f = open(path, "r", encoding="utf-8", errors="replace")
            while not stop_evt.is_set():
                line = f.readline()
                if line:
                    print(f"{prefix} {line.rstrip()}", flush=True)
                else:
                    time.sleep(0.3)
        except Exception:
            pass
        finally:
            if f:
                f.close()
    threading.Thread(target=_run, daemon=True).start()


def _parse_url_from_file(path: Path) -> Optional[str]:
    try:
        txt = path.read_text(encoding="utf-8", errors="replace")
        m = _URL_RE.search(txt)
        if m:
            return m.group(0)
    except Exception:
        pass
    return None


def _iniciar_cloudflared(port: int, timeout: int = 60) -> Tuple[Optional[subprocess.Popen], Optional[str]]:
    """Lanza cloudflared directo contra 127.0.0.1 (IPv4) forzando HTTP/2."""
    try:
        exe = asegurar_cloudflared()
    except Exception as e:
        print(f"[Cloudflared] [ERROR] {e}", flush=True)
        return None, None

    CLOUDFLARED_LOG.write_text("", encoding="utf-8")
    f_out = open(CLOUDFLARED_LOG, "a", encoding="utf-8")
    stop_evt = threading.Event()
    _stream_log_to_console(CLOUDFLARED_LOG, "[cloudflared]", stop_evt)

    # --protocol http2 evita bloqueos de UDP/QUIC en VPN o firewalls
    cmd = [
        str(exe),
        "tunnel",
        "--protocol", "http2",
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
        stop_evt.set()
        return None, None

    url = None
    for seg in range(timeout):
        time.sleep(1)
        if proc.poll() is not None:
            print(f"[Cloudflared] [WARN] Terminó en seg {seg} con código {proc.returncode}", flush=True)
            break
        url = _parse_url_from_file(CLOUDFLARED_LOG)
        if url:
            break

    if url:
        print(f"[Cloudflared] [OK] URL detectada: {url}", flush=True)
        return proc, url

    print("[Cloudflared] [WARN] No se detectó URL (ver log arriba)", flush=True)
    return proc, None


def _iniciar_flaregui(port: int, timeout: int = 45) -> Tuple[Optional[subprocess.Popen], Optional[str]]:
    """Lanza flaregui con Node forzado a IPv4 para evitar 502 por localhost -> ::1."""
    npx = shutil.which("npx") or shutil.which("npx.cmd") or "npx.cmd"
    cmd_str = f'"{npx}" -y flaregui --port {port}' if " " in npx else f"{npx} -y flaregui --port {port}"

    env = os.environ.copy()
    # Clave: Node resuelve localhost como 127.0.0.1 (IPv4) en vez de ::1
    existing = env.get("NODE_OPTIONS", "")
    if "ipv4first" not in existing:
        env["NODE_OPTIONS"] = (existing + " --dns-result-order=ipv4first").strip()

    FLAREGUI_LOG.write_text("", encoding="utf-8")
    f_out = open(FLAREGUI_LOG, "a", encoding="utf-8")
    stop_evt = threading.Event()
    _stream_log_to_console(FLAREGUI_LOG, "[flaregui]", stop_evt)

    print(f"[FlareGUI] Ejecutando: {cmd_str} (IPv4 forzado)", flush=True)
    try:
        proc = subprocess.Popen(
            cmd_str,
            shell=True,
            stdout=f_out,
            stderr=subprocess.STDOUT,
            text=True,
            cwd=str(_HERE),
            env=env,
        )
    except Exception as e:
        print(f"[FlareGUI] [ERROR] Popen falló: {e}", flush=True)
        f_out.close()
        stop_evt.set()
        return None, None

    url = None
    for seg in range(timeout):
        time.sleep(1)
        if proc.poll() is not None:
            print(f"[FlareGUI] [WARN] Terminó en seg {seg}", flush=True)
            break
        url = _parse_url_from_file(FLAREGUI_LOG)
        if url:
            break

    if url:
        print(f"[FlareGUI] [OK] URL detectada: {url}", flush=True)
        return proc, url

    return proc, None


def iniciar_tuneles(port: int) -> Dict[str, dict]:
    """Levanta cloudflared.exe y flaregui a la vez y muestra ambas URLs."""
    print(f"\n=== Levantando túneles para http://127.0.0.1:{port} ===", flush=True)

    proc_cf, url_cf = _iniciar_cloudflared(port)
    proc_fg, url_fg = _iniciar_flaregui(port)

    print("\n================ URLs PÚBLICAS ================", flush=True)
    print(f"🌐 Cloudflared: {url_cf or 'SIN URL'}", flush=True)
    print(f"🌐 FlareGUI:    {url_fg or 'SIN URL'}", flush=True)
    print("===============================================\n", flush=True)

    return {
        "cloudflared": {"proc": proc_cf, "url": url_cf},
        "flaregui": {"proc": proc_fg, "url": url_fg},
    }


def iniciar_flaregui(port: int = 3000, max_intentos: int = 1, timeout_por_intento: int = 45):
    return _iniciar_flaregui(port, timeout_por_intento)