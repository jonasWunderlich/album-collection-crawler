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
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from typing import Any, Callable, Dict, Iterable, Optional, TypeVar

from .run_control import Phase

log = logging.getLogger(__name__)

T = TypeVar("T")

DEFAULT_WORKERS = 4
MAX_WORKERS = 16
_workers = DEFAULT_WORKERS


def set_workers(count: Optional[int]) -> int:
    """Anzahl paralleler Worker für alle Phasen (1 bis MAX_WORKERS)."""
    global _workers
    if count is not None:
        _workers = max(1, min(int(count), MAX_WORKERS))
    return _workers


def workers() -> int:
    return _workers


_END = object()


def run_parallel(
    phase: Phase,
    items: Iterable[T],
    work: Callable[[T], Any],
    label: Callable[[T], str],
    on_done: Optional[Callable[[T, Any], None]] = None,
    count: Optional[int] = None,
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
    running: Dict[Future, Any] = {}
    pool = ThreadPoolExecutor(max_workers=count, thread_name_prefix="worker")
    try:
        while True:
            while len(running) < count and not phase.stopped:
                item = next(iterator, _END)
                if item is _END:
                    break
                running[pool.submit(_run_one, work, item, label)] = item
                phase.step(label(item), _running_label(running, label))
            if not running:
                break
            finished, _ = wait(list(running), timeout=0.5, return_when=FIRST_COMPLETED)
            for future in finished:
                item = running.pop(future)
                result = future.result()
                if on_done and result is not _END:
                    on_done(item, result)
            if finished and running:
                phase.show(_running_label(running, label))
    finally:
        pool.shutdown(wait=not phase.quit_requested or not running, cancel_futures=True)


def _run_one(work: Callable[[T], Any], item: T, label: Callable[[T], str]) -> Any:
    try:
        return work(item)
    except Exception as exc:
        log.exception("Fehler bei %s: %s", label(item), exc)
        return _END


def _running_label(running: Dict[Future, Any], label: Callable[[Any], str]) -> str:
    names = [label(item) for item in running.values()]
    return names[0] if len(names) == 1 else f"{names[0]} (+{len(names) - 1})"
