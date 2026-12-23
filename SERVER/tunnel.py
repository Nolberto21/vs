"""tunnel.py — Descarga cloudflared.exe y levanta cloudflared + flaregui a la vez."""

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
CLOUDFLARED_URL = (
    "https://github.com/cloudflare/cloudflared/releases/latest/download/"
    "cloudflared-windows-amd64.exe"
)
CLOUDFLARED_LOG = _HERE / "cloudflared_output.log"
FLAREGUI_LOG = _HERE / "flaregui_output.log"


def asegurar_cloudflared() -> Path:
    if CLOUDFLARED_EXE.exists() and CLOUDFLARED_EXE.stat().st_size > 5_000_000:
        return CLOUDFLARED_EXE
    print(f"[Cloudflared] Descargando {CLOUDFLARED_URL} ...", flush=True)
    tmp = CLOUDFLARED_EXE.with_suffix(".exe.part")
    with requests.get(CLOUDFLARED_URL, stream=True, timeout=(15, 300)) as r:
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
                    print(f"[Cloudflared] {done*100//total}%", flush=True)
    os.replace(tmp, CLOUDFLARED_EXE)
    print(f"[Cloudflared] [OK] {CLOUDFLARED_EXE.stat().st_size} bytes", flush=True)
    return CLOUDFLARED_EXE


def _stream_log(path: Path, prefix: str) -> None:
    def _run():
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                while True:
                    line = f.readline()
                    if line:
                        print(f"{prefix} {line.rstrip()}", flush=True)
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


def _iniciar_cloudflared(port: int, timeout: int = 60):
    try:
        exe = asegurar_cloudflared()
    except Exception as e:
        print(f"[Cloudflared] [ERROR] {e}", flush=True)
        return None, None

    CLOUDFLARED_LOG.write_text("", encoding="utf-8")
    f_out = open(CLOUDFLARED_LOG, "a", encoding="utf-8")
    _stream_log(CLOUDFLARED_LOG, "[cloudflared]")

    cmd = [
        str(exe), "tunnel",
        "--url", f"http://127.0.0.1:{port}",
        "--no-autoupdate",
        "--loglevel", "info",
    ]
    print(f"[Cloudflared] {' '.join(cmd)}", flush=True)
    proc = subprocess.Popen(cmd, stdout=f_out, stderr=subprocess.STDOUT, text=True, cwd=str(_HERE))

    url = None
    for seg in range(timeout):
        time.sleep(1)
        if proc.poll() is not None:
            print(f"[Cloudflared] Terminó en seg {seg}", flush=True)
            break
        url = _parse_url(CLOUDFLARED_LOG)
        if url:
            break
    if url:
        print(f"[Cloudflared] [OK] URL: {url}", flush=True)
    return proc, url


def _iniciar_flaregui(port: int, timeout: int = 45):
    npx = shutil.which("npx") or shutil.which("npx.cmd") or "npx.cmd"
    cmd = f'"{npx}" -y flaregui --port {port}' if " " in npx else f"{npx} -y flaregui --port {port}"

    env = os.environ.copy()
    opts = env.get("NODE_OPTIONS", "")
    if "ipv4first" not in opts:
        env["NODE_OPTIONS"] = (opts + " --dns-result-order=ipv4first").strip()

    FLAREGUI_LOG.write_text("", encoding="utf-8")
    f_out = open(FLAREGUI_LOG, "a", encoding="utf-8")
    _stream_log(FLAREGUI_LOG, "[flaregui]")

    print(f"[FlareGUI] {cmd} (IPv4)", flush=True)
    proc = subprocess.Popen(cmd, shell=True, stdout=f_out, stderr=subprocess.STDOUT, text=True, cwd=str(_HERE), env=env)

    url = None
    for seg in range(timeout):
        time.sleep(1)
        if proc.poll() is not None:
            print(f"[FlareGUI] Terminó en seg {seg}", flush=True)
            break
        url = _parse_url(FLAREGUI_LOG)
        if url:
            break
    if url:
        print(f"[FlareGUI] [OK] URL: {url}", flush=True)
    return proc, url


def iniciar_tuneles(port: int) -> Dict[str, dict]:
    print(f"\n=== Levantando túneles para 127.0.0.1:{port} ===", flush=True)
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