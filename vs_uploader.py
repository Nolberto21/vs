"""vs_uploader.py — Sube los volúmenes a Telegram con Kurigram (bot_token + MTProto).

Incluye throttling anti-flood: nunca edita más de una vez cada `min_interval`
segundos (salvo `force=True`), trunca mensajes al límite de Telegram y
maneja FloodWait / MessageNotModified.
"""
import asyncio
import os
import time

from pyrogram import Client
from pyrogram.errors import FloodWait, MessageNotModified

from vs_config import API_ID, API_HASH, BOT_TOKEN, OWNER_ID

MAX_MSG_LEN = 4000       # margen bajo el límite duro de 4096
MAX_CAPTION_LEN = 1000   # margen bajo el límite duro de 1024
MIN_EDIT_INTERVAL = 3.0  # segundos mínimos entre ediciones (anti-flood)


class VSProgress:
    """Progreso en Telegram con edición throttled para evitar FloodWait."""

    def __init__(self, client: Client, chat_id: int,
                 min_interval: float = MIN_EDIT_INTERVAL):
        self.client = client
        self.chat_id = chat_id
        self.msg = None
        self.min_interval = min_interval
        self._last_edit = 0.0
        self._last_text = None

    @staticmethod
    def _truncate(text: str) -> str:
        if len(text) <= MAX_MSG_LEN:
            return text
        return text[:MAX_MSG_LEN - 20] + "\n…(truncado)"

    async def start(self, text: str):
        self.msg = await self.client.send_message(
            self.chat_id, self._truncate(text)
        )
        self._last_edit = time.monotonic()
        self._last_text = text

    async def update(self, text: str, force: bool = False):
        """Edita el mensaje respetando el throttle.

        - `force=True`: salta el throttle (para cambios de fase).
        - Si el texto es idéntico al último mostrado, no hace nada.
        """
        if not self.msg:
            return
        if text == self._last_text:
            return

        now = time.monotonic()
        if not force and (now - self._last_edit) < self.min_interval:
            return  # demasiado pronto → se omite esta edición

        await self._do_edit(text)

    async def _do_edit(self, text: str):
        truncated = self._truncate(text)
        try:
            await self.msg.edit_text(truncated)
            self._last_text = text
            self._last_edit = time.monotonic()
        except MessageNotModified:
            # Texto idéntico: no es error, solo actualizamos estado.
            self._last_text = text
            self._last_edit = time.monotonic()
        except FloodWait as e:
            wait = int(getattr(e, "value", 5)) + 1
            await asyncio.sleep(wait)
            try:
                await self.msg.edit_text(truncated)
                self._last_text = text
                self._last_edit = time.monotonic()
            except Exception:
                pass
        except Exception:
            # Red caída, mensaje borrado, etc.: no rompemos el flujo.
            pass


def _safe_caption(caption: str) -> str:
    if len(caption) <= MAX_CAPTION_LEN:
        return caption
    return caption[:MAX_CAPTION_LEN - 5] + "…"


async def upload_volumes(volumes, workload, progress: VSProgress, cancel_event=None):
    """Sube cada volumen; el callback de Kurigram se throttlea dentro de VSProgress."""
    app = progress.client

    for i, vol in enumerate(volumes, 1):
        if cancel_event is not None and cancel_event.is_set():
            raise InterruptedError("Subida cancelada")

        size = os.path.getsize(vol)
        header = f"{workload} — Parte {i}/{len(volumes)}"
        start = time.time()

        async def _cb(current, total, _header=header, _start=start):
            elapsed = time.time() - _start or 0.001
            speed = current / elapsed
            eta = (total - current) / speed if speed > 0 and total > current else 0
            pct = current * 100 / total if total else 0
            await progress.update(
                f"{_header}\n"
                f"📤 Subiendo… {pct:.1f}%\n"
                f"📦 {current/1024/1024:.1f}/{total/1024/1024:.1f} MB\n"
                f"🚀 {speed/1024/1024:.2f} MB/s\n"
                f"⏳ ETA: {int(eta)}s"
            )

        caption = _safe_caption(
            f"📦 {os.path.basename(vol)} ({size/1024/1024:.1f} MB)"
        )

        await app.send_document(
            chat_id=progress.chat_id,
            document=vol,
            caption=caption,
            progress=_cb,
            file_name=os.path.basename(vol),
        )

    # Fuerza el estado final visible tras la última parte.
    await progress.update(f"{workload}\n📤 Subida completa.", force=True)


def make_client():
    return Client(
        "vs_uploader",
        api_id=API_ID,
        api_hash=API_HASH,
        bot_token=BOT_TOKEN,
        in_memory=True,
    )
