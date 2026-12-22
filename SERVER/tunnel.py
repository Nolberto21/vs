"""tunnel.py — Arranque de flaregui (npx) con reintentos.

Basado en tu main.py de HLS: usa `npx -y flaregui --port {PORT}` y parsea
la URL trycloudflare.com desde su output.
"""

from __future__ import annotations

import os
import re
import subprocess
import time
import logging
from pathlib import Path
from typing import Optional

from config import PANEL_PORT

log = logging.getLogger(__name__)

_URL_RE = re.compile(r"https://[a-zA-Z0-9-]+\.trycloudflare\.com")
LOG_FILE = Path("flaregui_output.log")


def iniciar_flaregui(port: int = PANEL_PORT, max_intentos: int = 3,
                     timeout_por_intento: int = 60):
    """Arranca flaregui y devuelve (process, url) o (None, None)."""
    for intento in range(1, max_intentos + 1):
        log.info(f"[FlareGUI] Intento {intento}/{max_intentos}")
        print(f"[FlareGUI] Iniciando túnel (Intento {intento}/{max_intentos})...",
              flush=True)

        LOG_FILE.write_text("", encoding="utf-8")
        f_out = open(LOG_FILE, "a", encoding="utf-8")

        process = subprocess.Popen(
            f"npx -y flaregui --port {port}",
            shell=True,
            stdout=f_out,
            stderr=subprocess.STDOUT,
            text=True,
        )

        url = None
        for segundo in range(timeout_por_intento):
            time.sleep(1)
            if process.poll() is not None:
                log.warning(f"[FlareGUI] Proceso terminó en segundo {segundo}")
                break
            try:
                content = LOG_FILE.read_text(encoding="utf-8")
                m = _URL_RE.search(content)
                if m:
                    url = m.group(0)
                    break
            except Exception:
                pass

        if url:
            log.info(f"[FlareGUI] URL detectada: {url}")
            print(f"\n🌐 PANEL PÚBLICO: {url}\n", flush=True)
            return process, url

        try:
            process.terminate()
        except Exception:
            pass
        finally:
            f_out.close()

        try:
            lines = LOG_FILE.read_text(encoding="utf-8").splitlines()
            print("[FlareGUI] Últimas líneas del log:")
            for line in lines[-10:]:
                print("  ", line)
        except Exception:
            pass

        time.sleep(3)

    log.error("[FlareGUI] No se pudo obtener la URL tras varios intentos")
    return None, None