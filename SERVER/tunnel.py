"""tunnel.py — Arranque de flaregui (npx) con reintentos, igual que HLS."""

from __future__ import annotations

import re
import subprocess
import time
import logging
from pathlib import Path

log = logging.getLogger(__name__)

_URL_RE = re.compile(r"https://[a-zA-Z0-9-]+\.trycloudflare\.com")
LOG_FILE = Path(__file__).resolve().parent / "flaregui_output.log"


def iniciar_flaregui(port: int = 3000, max_intentos: int = 3,
                     timeout_por_intento: int = 60):
    """Arranca `npx -y flaregui --port {port}` y devuelve (process, url)."""
    for intento in range(1, max_intentos + 1):
        print(f"[FlareGUI] Iniciando túnel (Intento {intento}/{max_intentos})...",
              flush=True)
        log.info(f"[FlareGUI] Intento {intento}/{max_intentos}")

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
                print(f"[FlareGUI] [WARN] El proceso terminó en segundo {segundo}.",
                      flush=True)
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
            print(f"[FlareGUI] [OK] URL detectada: {url}", flush=True)
            print(f"\n🌐 PANEL PÚBLICO: {url}\n", flush=True)
            return process, url

        print(f"[FlareGUI] [WARN] No se detectó URL en intento {intento}.", flush=True)
        try:
            process.terminate()
        except Exception:
            pass
        finally:
            f_out.close()

        try:
            lines = LOG_FILE.read_text(encoding="utf-8").splitlines()
            print("[FlareGUI] Últimas líneas del log:", flush=True)
            for line in lines[-10:]:
                print("  ", line, flush=True)
        except Exception:
            pass

        time.sleep(3)

    print(f"[FlareGUI] [ERROR] No se obtuvo URL tras {max_intentos} intentos.",
          flush=True)
    return None, None