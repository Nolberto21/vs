"""todus_helper.py — Wrapper de ToDus S3 para subir, leer y borrar archivos.

Reutiliza el S3Client de todusx. Sin límite de tamaño (ToDus soporta >2 GB).
Añade put_bytes() para subir JSON/HTML pequeños en memoria.
"""

from __future__ import annotations

import os
import sys
import re
import logging
import mimetypes
from dataclasses import dataclass
from typing import Optional, Callable

# Asegurar que la raíz del server esté en sys.path para importar todusx
_here = os.path.dirname(os.path.abspath(__file__))
if _here not in sys.path:
    sys.path.insert(0, _here)

from todusx import S3Client
from todusx.exceptions import ToDusError

log = logging.getLogger(__name__)

_INVALID_CHARS = re.compile(r'[<>:"\\|?*\x00-\x1f]')


class UploadCancelled(Exception):
    """Se lanza desde el progress_callback para abortar el PUT en curso."""
    pass


def _sanitize_filename(name: str, fallback: str = "archivo.bin") -> str:
    name = _INVALID_CHARS.sub("_", name or "").strip()
    return name or fallback


@dataclass
class UploadResult:
    success: bool
    key: str = ""
    size: int = 0
    error: Optional[str] = None
    skipped: bool = False


class ToDusHelper:
    """Subida/descarga/borrado sobre el bucket público de ToDus."""

    def __init__(
        self,
        base_url: str = "https://stickers.todus.cu",
        root_prefix: str = "nc/vs",
    ):
        self.base = (base_url or "https://stickers.todus.cu").rstrip("/")
        self.root_prefix = (root_prefix or "nc/vs").strip("/")
        self.s3 = S3Client(base_url=self.base)

    # ─── Helpers de key ────────────────────────────────────────────────

    def _full_key(self, rel: str) -> str:
        rel = (rel or "").strip("/")
        if rel.startswith(self.root_prefix + "/") or rel == self.root_prefix:
            return rel
        return f"{self.root_prefix}/{rel}" if rel else self.root_prefix

    def public_url(self, key: str) -> str:
        key = (key or "").strip("/")
        if not key.startswith(self.root_prefix + "/"):
            key = f"{self.root_prefix}/{key}"
        return f"{self.base}/{key}"

    # ─── Subida de archivos ────────────────────────────────────────────

    def upload_file(
        self,
        local_path: str,
        key: str,
        progress_callback: Optional[Callable[[int, int], None]] = None,
        cancel_event=None,
    ) -> UploadResult:
        """Sube un archivo local a ToDus (sin límite de tamaño).

        Verifica tamaño remoto tras la subida.
        """
        if not os.path.isfile(local_path):
            return UploadResult(False, error=f"Archivo local inexistente: {local_path}")

        size = os.path.getsize(local_path)
        if size == 0:
            return UploadResult(False, error="Archivo local vacío (0 bytes)")

        full_key = self._full_key(key)
        filename = _sanitize_filename(os.path.basename(full_key))

        # Envolver callback con comprobación de cancelación
        if cancel_event is not None:
            _user_cb = progress_callback

            def _guarded(uploaded, total):
                if cancel_event.is_set():
                    raise UploadCancelled("Subida cancelada")
                if _user_cb:
                    _user_cb(uploaded, total)

            progress_callback = _guarded

        try:
            content_type = (
                mimetypes.guess_type(filename)[0] or "application/octet-stream"
            )
            raw = self.s3.put(
                local_path=local_path,
                key=full_key,
                content_type=content_type,
                filename=filename,
                show_progress=False,
                progress_callback=progress_callback,
            )
            if not raw.get("success", False):
                return UploadResult(
                    False, key=full_key, size=size,
                    error=raw.get("error") or "Error desconocido en S3",
                )
        except UploadCancelled:
            try:
                self.s3.delete(full_key)
            except Exception:
                pass
            return UploadResult(False, key=full_key, size=size, error="cancelado")
        except Exception as e:
            return UploadResult(False, key=full_key, size=size, error=str(e))

        # Verificación de tamaño remoto
        try:
            meta = self.s3.head(full_key)
            remote_size = meta.get("size", -1) if meta else -1
            if remote_size != size:
                try:
                    self.s3.delete(full_key)
                except Exception:
                    pass
                return UploadResult(
                    False, key=full_key, size=size,
                    error=f"Tamaño remoto ({remote_size}) != local ({size})",
                )
        except Exception as e:
            log.warning(f"No se pudo verificar tamaño remoto de {full_key}: {e}")

        return UploadResult(True, key=full_key, size=size)

    # ─── Subida de bytes en memoria (JSON, HTML) ───────────────────────

    def put_bytes(
        self,
        key: str,
        data: bytes,
        content_type: str = "application/octet-stream",
        filename: Optional[str] = None,
    ) -> UploadResult:
        """Sube bytes en memoria sin pasar por disco (útil para master.json)."""
        full_key = self._full_key(key)
        filename = filename or os.path.basename(full_key)
        url = f"{self.base}/{full_key}"

        headers = {
            "Content-Type": content_type,
            "Content-Disposition": f'attachment; filename="{filename}"',
        }
        try:
            r = self.s3._request("PUT", url, data=data, headers=headers)
            if r.status_code != 200:
                return UploadResult(
                    False, key=full_key, size=len(data),
                    error=f"HTTP {r.status_code}: {r.text[:200]}",
                )
        except Exception as e:
            return UploadResult(False, key=full_key, size=len(data), error=str(e))

        return UploadResult(True, key=full_key, size=len(data))

    # ─── Descarga ──────────────────────────────────────────────────────

    def get_bytes(self, key: str) -> Optional[bytes]:
        """Descarga un archivo a memoria. Devuelve None si no existe."""
        full_key = self._full_key(key)
        try:
            res = self.s3.get(key=full_key, local_path=None)
            if res.get("success"):
                return res.get("data", b"")
        except Exception as e:
            log.debug(f"get_bytes({full_key}): {e}")
        return None

    def head(self, key: str) -> Optional[dict]:
        """Metadata remota o None si no existe."""
        return self.s3.head(self._full_key(key))

    def exists(self, key: str) -> bool:
        return self.s3.exists(self._full_key(key))

    # ─── Listado y borrado ─────────────────────────────────────────────

    def list_prefix(self, prefix: str) -> list:
        """Lista recursivamente todas las keys bajo un prefijo."""
        full_prefix = self._full_key(prefix)
        try:
            items = self.s3.list(prefix=full_prefix)
        except Exception as e:
            log.error(f"list_prefix({full_prefix}): {e}")
            return []
        return [it for it in items if it.get("Key") and not it["Key"].endswith("/")]

    def delete(self, key: str) -> bool:
        return self.s3.delete(self._full_key(key))

    def delete_prefix(self, prefix: str) -> int:
        """Borra todos los archivos bajo un prefijo. Devuelve cuántos borró."""
        items = self.list_prefix(prefix)
        deleted = 0
        for it in items:
            if self.s3.delete(it["Key"]):
                deleted += 1
        return deleted