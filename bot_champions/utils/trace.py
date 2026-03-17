from __future__ import annotations

from datetime import datetime
from time import perf_counter

from bot_champions.core.config import CHAMPIONS_TRACE


def trace(message: str) -> None:
    if not CHAMPIONS_TRACE:
        return
    stamp = datetime.now().strftime("%H:%M:%S")
    print(f"[CHAMPIONS][{stamp}] {message}", flush=True)


def trace_elapsed(label: str, started_at: float, extra: str = "") -> None:
    if not CHAMPIONS_TRACE:
        return
    elapsed = perf_counter() - started_at
    suffix = f" | {extra}" if extra else ""
    trace(f"{label} | {elapsed:.2f}s{suffix}")
