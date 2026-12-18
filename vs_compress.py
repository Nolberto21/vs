"""vs_compress.py — Compresión con 7-Zip mostrando progreso por volúmenes."""
import asyncio
import glob
import os


async def compress_with_progress(src_dir, dest_base, volume_mb,
                                  progress_cb=None, cancel_event=None):
    total_src = _dir_size(src_dir)
    volume_bytes = volume_mb * 1024 * 1024
    total_volumes = max(1, (total_src + volume_bytes - 1) // volume_bytes)

    cmd = [
        "7z", "a", "-t7z", f"-v{volume_mb}m", "-mx=3",
        f"{dest_base}.7z", src_dir,
    ]

    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
    )

    while proc.returncode is None:
        if cancel_event is not None and cancel_event.is_set():
            proc.terminate()
            await proc.wait()
            raise InterruptedError("Compresión cancelada")

        volumes = glob.glob(f"{dest_base}.7z.*")
        if progress_cb:
            await progress_cb(len(volumes), total_volumes)

        await asyncio.sleep(1.5)

    if proc.returncode != 0:
        raise RuntimeError(f"7-Zip falló con código {proc.returncode}")

    return sorted(glob.glob(f"{dest_base}.7z.*"))


def _dir_size(path):
    total = 0
    for root, _, files in os.walk(path):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    return total
