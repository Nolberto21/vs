"""vs_main.py — Orquestador: descarga → layout → compresión → subida."""
import asyncio
import os
import shutil

from vs_config import WORKLOADS, OWNER_ID, VOLUME_MB
from vs_downloader import download_bootstrapper, create_layout
from vs_compress import compress_with_progress
from vs_uploader import make_client, upload_volumes, VSProgress


async def process_workload(app, workload, index, total, progress):
    header = f"[{index}/{total}] {workload}"

    await progress.update(f"{header}\n⬇️ Descargando bootstrapper…")
    await asyncio.to_thread(download_bootstrapper)

    await progress.update(
        f"{header}\n📥 Creando layout completo "
        f"(recomendados + opcionales, esto tarda)…"
    )
    await asyncio.to_thread(create_layout, workload)

    await progress.update(
        f"{header}\n🗜️ Comprimiendo en volúmenes de {VOLUME_MB} MB…"
    )
    dest_base = f"C:/vs_{_safe(workload)}"

    async def _compress_cb(done, tot):
        await progress.update(
            f"{header}\n🗜️ Comprimiendo… {done}/{tot} volúmenes"
        )

    volumes = await compress_with_progress(
        "C:/vs_layout", dest_base, VOLUME_MB,
        progress_cb=_compress_cb,
    )

    await progress.update(
        f"{header}\n📤 Subiendo {len(volumes)} volumen(es)…"
    )
    await upload_volumes(volumes, workload, progress)

    # Limpieza
    shutil.rmtree("C:/vs_layout", ignore_errors=True)
    for v in volumes:
        try:
            os.remove(v)
        except Exception:
            pass

    await progress.update(f"{header}\n✅ Completado.")


def _safe(name):
    return "".join(c if c.isalnum() or c in "._-" else "_" for c in name)


async def main():
    app = make_client()
    await app.start()
    progress = VSProgress(app, OWNER_ID)
    await progress.start("🚀 Iniciando VS Uploader…")

    try:
        for i, w in enumerate(WORKLOADS, 1):
            await process_workload(app, w, i, len(WORKLOADS), progress)
        await progress.update("✅ Todos los workloads procesados.")
    finally:
        await app.stop()


if __name__ == "__main__":
    asyncio.run(main())