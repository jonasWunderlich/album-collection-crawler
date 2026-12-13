"""
Mehrere Einträge einer Phase gleichzeitig abarbeiten (Worker-Threads).

    with Phase("Alben anreichern", total=len(albums)) as phase:
        run_parallel(phase, albums, work=enrich_one, label=lambda a: a["log_key"], on_done=save_result)

work() läuft in den Worker-Threads, on_done() immer im Hauptthread (dort wird gespeichert).
Nach s/q/Strg+C startet kein neuer Eintrag mehr; die laufenden werden noch fertig und gespeichert.
Wie viele Worker: set_workers() (config.json "workers", Kommandozeile --workers), 1 = nacheinander wie früher.
Die Limits pro Quelle hält sources/rate_limit.py für alle Worker gemeinsam ein.

Die Phase (core/run_control.py) bleibt für Anzeige und Tasten zuständig.
"""

import logging
import threading
from collections.abc import Callable, Iterable
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from typing import Any, TypeVar

from . import cancel
from .run_control import Phase

log = logging.getLogger(__name__)

T = TypeVar("T")

DEFAULT_WORKERS = 4
# Höchstens so lange Anfragen pro Eintrag; danach bekommen die restlichen Schritte "error" (beim nächsten Lauf
# nachgeholt) und der Worker ist frei. Eine schon laufende Anfrage endet spätestens mit ihrem Timeout.
ENTRY_DEADLINE_SECONDS = 600
MAX_WORKERS = 16
_workers = DEFAULT_WORKERS


def set_workers(count: int | None) -> int:
    """Anzahl paralleler Worker für alle Phasen (1 bis MAX_WORKERS)."""
    global _workers
    if count is not None:
        _workers = max(1, min(int(count), MAX_WORKERS))
    return _workers


def workers() -> int:
    return _workers


_END = object()
_current = threading.local()


def current_worker() -> int:
    """Nummer des Workers (1, 2, ...), der gerade in diesem Thread arbeitet; 0 außerhalb von run_parallel."""
    return getattr(_current, "slot", 0)


class WorkerPrefix(logging.Filter):
    """Setzt vor Log-Meldungen aus einem Worker dessen Nummer ("[2] → Discogs: ..."), passend zur Zeile im Balken."""

    def filter(self, record: logging.LogRecord) -> bool:
        slot = current_worker()
        if slot and not getattr(record, "worker_prefixed", False):
            record.msg = f"[{slot}] {record.msg}"
            record.worker_prefixed = True
        return True


def run_parallel(
    phase: Phase,
    items: Iterable[T],
    work: Callable[[T], Any],
    label: Callable[[T], str],
    on_done: Callable[[T, Any], None] | None = None,
    count: int | None = None,
) -> None:
    """
    Führt work(item) für alle Einträge aus, mit `count` Workern (Standard: workers()).

    items wird im Hauptthread durchlaufen (ein Generator darf also Zustand verändern), on_done(item, ergebnis)
    läuft ebenfalls im Hauptthread. Ein Fehler in work() wird geloggt, die anderen Einträge laufen weiter.
    """
    count = workers() if count is None else max(1, count)
    if count == 1:
        for item in items:
            if phase.stopped:
                break
            phase.step(label(item))
            result = _run_one(work, item, label)
            if on_done and result is not _END:
                on_done(item, result)
        return

    iterator = iter(items)
    running: dict[Future, Any] = {}
    slots: dict[Future, int] = {}  # welcher Worker (0 .. count-1) den Eintrag bearbeitet, für die Anzeige
    free = list(range(count))
    phase.start_workers(count)
    pool = ThreadPoolExecutor(max_workers=count, thread_name_prefix="worker")
    try:
        while True:
            while free and not phase.stopped:
                item = next(iterator, _END)
                if item is _END:
                    break
                slot = free.pop(0)
                future = pool.submit(_run_one, work, item, label, slot + 1)
                running[future], slots[future] = item, slot
                phase.step(label(item))
                phase.worker(slots[future], label(item))
            if not running:
                break
            finished, _ = wait(list(running), timeout=0.5, return_when=FIRST_COMPLETED)
            for future in finished:
                item = running.pop(future)
                slot = slots.pop(future)
                free.append(slot)
                free.sort()
                phase.worker(slot, "")
                result = future.result()
                if on_done and result is not _END:
                    on_done(item, result)
    finally:
        phase.stop_workers()
        pool.shutdown(wait=not phase.quit_requested or not running, cancel_futures=True)


def _run_one(work: Callable[[T], Any], item: T, label: Callable[[T], str], slot: int = 0) -> Any:
    _current.slot = slot
    try:
        with cancel.entry_deadline(ENTRY_DEADLINE_SECONDS):
            return work(item)
    except cancel.Cancelled as exc:  # überspringen/beenden, Zeit abgelaufen oder Quelle pausiert: kurz melden
        log.warning("  ✗ %s nicht fertig: %s", label(item), exc)
        return _END
    except Exception as exc:
        log.exception("Fehler bei %s: %s", label(item), exc)
        return _END
    finally:
        _current.slot = 0
