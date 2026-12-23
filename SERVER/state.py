"""state.py — Estado vivo del job + buffer de logs + SSE thread-safe."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import List, Optional, Dict


@dataclass
class LogEntry:
    ts: float
    level: str
    message: str


@dataclass
class JobState:
    job_id: str = ""
    status: str = "IDLE"
    year: int = 0
    edition: str = ""
    language: str = ""
    workload: str = ""
    workload_display: str = ""

    include_recommended: bool = True
    include_optional: bool = False
    force: bool = False

    phase: str = ""
    phase_detail: str = ""

    bytes_done: int = 0
    bytes_total: int = 0
    files_done: int = 0
    files_total: int = 0
    speed_bps: float = 0.0
    eta_seconds: Optional[float] = None
    last_progress_ts: float = 0.0

    last_error: Optional[str] = None
    logs: List[LogEntry] = field(default_factory=list)

    public_urls: Dict[str, Optional[str]] = field(
        default_factory=lambda: {"cloudflared": None, "flaregui": None}
    )

    _subs: List[asyncio.Queue] = field(default_factory=list, repr=False)
    _loop: Optional[asyncio.AbstractEventLoop] = field(default=None, repr=False)

    def set_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def set_public_urls(self, urls: Dict[str, Optional[str]]) -> None:
        self.public_urls = dict(urls)
        self._broadcast({
            "type": "state",
            "state": self.snapshot(),
            "public_urls": self.public_urls,
            "public_url": self.public_urls.get("cloudflared") or self.public_urls.get("flaregui"),
        })

    # ─── Logging ───────────────────────────────────────────────────────

    def log(self, level: str, message: str) -> None:
        level = level.upper()
        entry = LogEntry(time.time(), level, message)
        self.logs.append(entry)
        if len(self.logs) > 5000:
            self.logs = self.logs[-3000:]
        self._broadcast({"type": "log", "entry": _entry_dict(entry)})

    def log_debug(self, m: str): self.log("DEBUG", m)
    def log_info(self, m: str):  self.log("INFO", m)
    def log_ok(self, m: str):    self.log("OK", m)
    def log_warn(self, m: str):  self.log("WARN", m)
    def log_error(self, m: str): self.log("ERROR", m)
    def log_step(self, m: str):  self.log("STEP", m)

    # ─── Progreso ──────────────────────────────────────────────────────

    def update_progress(self, **kwargs) -> None:
        now = time.time()
        if "bytes_done" in kwargs and self.bytes_done != kwargs["bytes_done"]:
            dt = now - self.last_progress_ts if self.last_progress_ts else 0
            db = kwargs["bytes_done"] - self.bytes_done
            if dt >= 0.4:
                self.speed_bps = db / dt
                self.last_progress_ts = now
        for k, v in kwargs.items():
            setattr(self, k, v)
        if self.speed_bps > 0 and self.bytes_total > 0:
            remaining = max(0, self.bytes_total - self.bytes_done)
            self.eta_seconds = remaining / self.speed_bps
        self._broadcast({
            "type": "state",
            "state": self.snapshot(),
            "public_urls": self.public_urls,
            "public_url": self.public_urls.get("cloudflared") or self.public_urls.get("flaregui"),
        })

    def reset_progress(self) -> None:
        self.bytes_done = 0
        self.bytes_total = 0
        self.files_done = 0
        self.files_total = 0
        self.speed_bps = 0.0
        self.eta_seconds = None
        self.last_progress_ts = 0.0

    def snapshot(self) -> dict:
        pct = 0.0
        if self.bytes_total > 0:
            pct = min(100.0, self.bytes_done * 100.0 / self.bytes_total)
        return {
            "job_id": self.job_id,
            "status": self.status,
            "year": self.year,
            "edition": self.edition,
            "language": self.language,
            "workload": self.workload,
            "workload_display": self.workload_display,
            "include_recommended": self.include_recommended,
            "include_optional": self.include_optional,
            "force": self.force,
            "phase": self.phase,
            "phase_detail": self.phase_detail,
            "bytes_done": self.bytes_done,
            "bytes_total": self.bytes_total,
            "files_done": self.files_done,
            "files_total": self.files_total,
            "speed_bps": self.speed_bps,
            "eta_seconds": self.eta_seconds,
            "percent": pct,
            "error": self.last_error,
            "public_urls": self.public_urls,
        }

    # ─── Suscriptores SSE ──────────────────────────────────────────────

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=500)
        self._subs.append(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        try:
            self._subs.remove(q)
        except ValueError:
            pass

    def _broadcast(self, payload: dict) -> None:
        def _put(queue: asyncio.Queue):
            try:
                queue.put_nowait(payload)
            except asyncio.QueueFull:
                pass

        if self._loop and self._loop.is_running():
            for q in list(self._subs):
                try:
                    self._loop.call_soon_threadsafe(_put, q)
                except Exception:
                    pass
        else:
            for q in list(self._subs):
                _put(q)


def _entry_dict(e: LogEntry) -> dict:
    return {"ts": e.ts, "level": e.level, "message": e.message}


STATE = JobState()