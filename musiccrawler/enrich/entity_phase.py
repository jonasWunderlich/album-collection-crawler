"""
Phase "Künstler & Labels": läuft über alle Künstler und Labels der Alben,
neueste zuerst, und speichert jede Entität sofort in ihre eigene Datei.
Der Index wird regelmäßig geschrieben, ein Abbruch kostet also nichts.
"""

import logging
from typing import Any, Dict, Iterable, List, Optional

from ..core.album_log import AlbumLogStore
from ..core.run_control import Phase
from ..core.workers import run_parallel
from .entity import EntityEnricher
from .entity_ids import EntityRef, collect_entities

log = logging.getLogger(__name__)

SAVE_INDEX_EVERY = 25  # nach so vielen geschriebenen Entitäten wird die index.json gespeichert


def entity_refs(
    albums: Iterable[Dict[str, Any]],
    log_store: AlbumLogStore,
    types: Iterable[str],
    names: Optional[Iterable[str]] = None,
) -> List[EntityRef]:
    """Künstler und Labels der Alben in deren Reihenfolge, mit den IDs aus den Album-Logs."""
    pairs = ((album, log_store.year(album["releaseYear"]).get(album["log_key"], {})) for album in albums)
    return collect_entities(pairs, types, names)


def crawl_entities(refs: List[EntityRef], enricher: EntityEnricher) -> Phase:
    """Reichert die Entitäten der Reihe nach an. Gibt die Phase zurück (abgebrochen?)."""
    written = {"count": 0}

    def done(ref, changed):
        if changed:
            written["count"] += 1
            if written["count"] % SAVE_INDEX_EVERY == 0:
                enricher.store.save_index()

    with Phase("Künstler & Labels", total=len(refs), progress_seconds=10) as phase:
        try:
            run_parallel(phase, refs, enricher.enrich, label=lambda ref: ref.name, on_done=done)
        finally:
            enricher.store.save_index()
    log.info("%d Künstler/Labels aktualisiert.", written["count"])
    return phase
