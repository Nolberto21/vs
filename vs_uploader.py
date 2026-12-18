"""vs_uploader.py — Sube los volúmenes a Telegram con Kurigram (bot_token + MTProto)."""
import os
import time
from pyrogram import Client

from vs_config import API_ID, API_HASH, BOT_TOKEN, OWNER_ID


class VSProgress:
    """Progreso visible en Telegram editando un mensaje."""

    def __init__(self, client: Client, chat_id: int):
        self.client = client
        self.chat_id = chat_id
        self.msg = None

    async def start(self, text):
        self.msg = await self.client.send_message(self.chat_id, text)

    async def update(self, text):
        if self.msg:
            try:
                await self.msg.edit_text(text)
            except Exception:
                pass


async def upload_volumes(volumes, workload, progress: VSProgress, cancel_event=None):
    """Sube cada volumen con callback de progreso de Kurigram (hasta 2 GB por archivo)."""
    app = progress.client

    for i, vol in enumerate(volumes, 1):
        if cancel_event is not None and cancel_event.is_set():
            raise InterruptedError("Subida cancelada")

        size = os.path.getsize(vol)
        header = f"{workload} — Parte {i}/{len(volumes)}"

        start = time.time()

        async def _cb(current, total):
            elapsed = time.time() - start or 0.001
            speed = current / elapsed
            eta = (total - current) / speed if speed > 0 and total > current else 0
            pct = current * 100 / total if total else 0
            await progress.update(
                f"{header}\n"
                f"📤 Subiendo… {pct:.1f}%\n"
                f"📦 {current/1024/1024:.1f}/{total/1024/1024:.1f} MB\n"
                f"🚀 {speed/1024/1024:.2f} MB/s\n"
                f"⏳ ETA: {int(eta)}s"
            )

        await app.send_document(
            chat_id=progress.chat_id,
            document=vol,
            caption=f"📦 {os.path.basename(vol)} ({size/1024/1024:.1f} MB)",
            progress=_cb,
            file_name=os.path.basename(vol),
        )


def make_client():
    return Client(
        "vs_uploader",
        api_id=API_ID,
        api_hash=API_HASH,
        bot_token=BOT_TOKEN,
        in_memory=True,
    )
