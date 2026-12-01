"""
Phase "Alben anreichern": läuft über alle Alben, die auf den Seiten erscheinen,
und speichert die Logs regelmäßig, damit ein Abbruch nichts kostet.

Mehrere Alben laufen gleichzeitig (core.run_control.run_parallel). Jeder Worker arbeitet auf einer Kopie
des Log-Eintrags; übernommen und gespeichert wird nur im Hauptthread.
"""

import copy

import logging
from typing import Any, Dict, List, Tuple

from ..core.album_log import AlbumLogStore
from ..core.run_control import Phase
from ..core.workers import run_parallel
from .album import AlbumEnricher

log = logging.getLogger(__name__)

SAVE_EVERY = 25  # nach so vielen geänderten Alben werden die Logs zwischengespeichert


def enrich_albums(
    albums: List[Tuple[Dict[str, Any], bool]],
    store: AlbumLogStore,
    enricher: AlbumEnricher,
) -> Phase:
    """
    Reichert die Alben der Reihe nach an.

    albums:  Liste aus (Album, steht_auf_jahres_seite)
    Gibt die Phase zurück, damit der Aufrufer sieht, ob abgebrochen wurde.
    """
    changed = {"since_save": 0}

    def items():
        for album, on_year_page in albums:
            yield album, on_year_page, store.entry(album["releaseYear"], album["log_key"])

    def work(item):
        album, on_year_page, entry = item
        work_copy = copy.deepcopy(entry)
        return enricher.enrich(album, work_copy, on_year_page), work_copy

    def done(item, result):
        album, _, entry = item
        was_changed, new_entry = result
        if not was_changed:
            return
        entry.clear()
        entry.update(new_entry)
        store.mark_dirty(album["releaseYear"])
        changed["since_save"] += 1
        if changed["since_save"] >= SAVE_EVERY:
            store.save()
            changed["since_save"] = 0

    with Phase("Alben anreichern", total=len(albums), progress_seconds=10) as phase:
        try:
            run_parallel(phase, items(), work, label=lambda item: item[0]["log_key"], on_done=done)
        finally:
            store.save()
    return phase
