"""
Phase "Alben anreichern": läuft über alle Alben, die auf den Seiten erscheinen,
und speichert die Logs regelmäßig, damit ein Abbruch nichts kostet.
"""

import logging
from typing import Any, Dict, List, Tuple

from ..core.album_log import AlbumLogStore
from ..core.run_control import Phase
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
    changed_since_save = 0
    with Phase("Alben anreichern", total=len(albums), progress_seconds=10) as phase:
        try:
            for album, on_year_page in albums:
                if phase.stopped:
                    break
                phase.step(album["log_key"])
                year = album["releaseYear"]
                entry = store.entry(year, album["log_key"])
                if enricher.enrich(album, entry, on_year_page):
                    store.mark_dirty(year)
                    changed_since_save += 1
                if changed_since_save >= SAVE_EVERY:
                    store.save()
                    changed_since_save = 0
        finally:
            store.save()
    return phase
