"""vs_main.py — Orquestador: descarga → layout → compresión → subida."""
import asyncio
import os
import shutil

from vs_config import WORKLOADS, OWNER_ID, VOLUME_MB
from vs_downloader import download_bootstrapper, create_layout
from vs_compress import compress_with_progress
from vs_uploader import make_client, upload_volumes, VSProgress


def _fmt_size(b):
    if b < 1024:
        return f"{b} B"
    if b < 1024 ** 2:
        return f"{b/1024:.1f} KB"
    if b < 1024 ** 3:
        return f"{b/1024**2:.1f} MB"
    return f"{b/1024**3:.2f} GB"


def _bar(pct, length=12):
    pct = max(0, min(100, pct))
    filled = int(length * pct / 100)
    return "▰" * filled + "▱" * (length - filled)


def _fmt_eta(sec):
    if sec < 0 or sec == float("inf") or sec != sec:  # nan
        return "--:--"
    sec = int(sec)
    if sec < 60:
        return f"{sec}s"
    if sec < 3600:
        return f"{sec//60}m {sec%60}s"
    return f"{sec//3600}h {(sec%3600)//60}m"


async def process_workload(app, workload, index, total, progress):
    header = f"[{index}/{total}] {workload}"

    await progress.update(f"{header}\n⬇️ Descargando bootstrapper…", force=True)
    await asyncio.to_thread(download_bootstrapper)

    await progress.update(f"{header}\n📥 Creando layout…", force=True)

    async def _layout_cb(size_now, size_total, elapsed):
        pct = min(100.0, (size_now * 100 / size_total)) if size_total else 0.0
        if size_now > 0 and elapsed > 0:
            speed = size_now / elapsed
            eta = (size_total - size_now) / speed if speed > 0 else 0
        else:
            speed = 0
            eta = 0
        await progress.update(
            f"{header}\n"
            f"📥 Creando layout…\n"
            f"`{_bar(pct)}` {pct:.1f}%\n"
            f"💾 {_fmt_size(size_now)} / {_fmt_size(size_total)} (est.)\n"
            f"🚀 {_fmt_size(speed)}/s\n"
            f"⏳ ETA: {_fmt_eta(eta)}"
        )

    await create_layout(workload, progress_cb=_layout_cb)

    await progress.update(
        f"{header}\n🗜️ Iniciando compresión en volúmenes de {VOLUME_MB} MB…",
        force=True,
    )
    dest_base = f"C:/vs_{_safe(workload)}"

    async def _compress_cb(done, tot, size_now, size_total, elapsed):
        pct = min(100.0, (done * 100 / tot)) if tot else 0.0
        if done > 0 and elapsed > 0:
            eta = (tot - done) * (elapsed / done)
        else:
            eta = 0
        await progress.update(
            f"{header}\n"
            f"🗜️ Comprimiendo…\n"
            f"`{_bar(pct)}` {pct:.1f}%\n"
            f"📦 Volúmenes: {done}/{tot}\n"
            f"💾 {_fmt_size(size_now)} / {_fmt_size(size_total)}\n"
            f"⏳ ETA: {_fmt_eta(eta)}"
        )

    volumes = await compress_with_progress(
        "C:/vs_layout", dest_base, VOLUME_MB,
        progress_cb=_compress_cb,
    )

    await progress.update(
        f"{header}\n📤 Subiendo {len(volumes)} volumen(es)…",
        force=True,
    )
    await upload_volumes(volumes, workload, progress)

    shutil.rmtree("C:/vs_layout", ignore_errors=True)
    for v in volumes:
        try:
            os.remove(v)
        except Exception:
            pass

    await progress.update(f"{header}\n✅ Completado.", force=True)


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
        await progress.update("✅ Todos los workloads procesados.", force=True)
    finally:
        await app.stop()


if __name__ == "__main__":
    asyncio.run(main())
