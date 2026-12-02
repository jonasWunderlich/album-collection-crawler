"""
Laufende Anfragen abbrechen, damit ein Lauf nie an einer Quelle hängen bleibt.

    request_stop()        s/q/Strg+C (core/run_control.py): alle wartenden und neuen Anfragen brechen sofort ab
    reset()               zu Beginn einer Phase
    entry_deadline(sec)   pro Eintrag (core/workers.py): nach `sec` Sekunden startet dieser Worker keine Anfrage mehr
    check()               wirft Cancelled, wenn abgebrochen werden soll (sources/http.py, sources/rate_limit.py)
    sleep(sec)            wartet, bricht aber sofort ab, wenn abgebrochen werden soll

Eine Anfrage, die schon läuft, endet spätestens mit ihrem Timeout.
"""

import threading
import time
from contextlib import contextmanager
from typing import Iterator, Optional

_stop = threading.Event()
_local = threading.local()


class Cancelled(Exception):
    """Anfrage nicht ausgeführt: Phase übersprungen/beendet oder Zeit für den Eintrag abgelaufen."""


def request_stop() -> None:
    _stop.set()


def reset() -> None:
    _stop.clear()


def _deadline() -> Optional[float]:
    return getattr(_local, "deadline", None)


@contextmanager
def entry_deadline(seconds: Optional[float]) -> Iterator[None]:
    """Höchstens `seconds` Sekunden für alle Anfragen dieses Eintrags (in diesem Thread)."""
    previous = _deadline()
    _local.deadline = time.monotonic() + seconds if seconds else None
    try:
        yield
    finally:
        _local.deadline = previous


def check() -> None:
    if _stop.is_set():
        raise Cancelled("abgebrochen (überspringen/beenden)")
    deadline = _deadline()
    if deadline is not None and time.monotonic() >= deadline:
        raise Cancelled("Zeit für diesen Eintrag abgelaufen")


def sleep(seconds: float) -> None:
    """Wie time.sleep(), endet aber bei Abbruch oder abgelaufener Zeit sofort mit Cancelled (prüft alle 0,5 s)."""
    remaining = seconds
    while True:
        check()
        if remaining <= 0:
            return
        chunk = min(remaining, 0.5)
        time.sleep(chunk)
        remaining -= chunk
