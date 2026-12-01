"""
Phase "Genres, Styles & Orte": läuft mit mehreren Workern über alle Themen der Alben
und speichert den Index regelmäßig, ein Abbruch kostet also nichts.
"""

import logging
from typing import List

from ..core.run_control import Phase
from ..core.workers import run_parallel
from .topic import TopicEnricher
from .topic_ids import TopicRef

log = logging.getLogger(__name__)

SAVE_INDEX_EVERY = 25


def crawl_topics(refs: List[TopicRef], enricher: TopicEnricher) -> Phase:
    """Phase "Genres & Orte": reichert die Themen der Reihe nach an."""
    written = {"count": 0}

    def done(ref, changed):
        if changed:
            written["count"] += 1
            if written["count"] % SAVE_INDEX_EVERY == 0:
                enricher.store.save_index()

    with Phase("Genres, Styles & Orte", total=len(refs), progress_seconds=10) as phase:
        try:
            run_parallel(phase, refs, enricher.enrich, label=lambda ref: f"{ref.type}: {ref.name}", on_done=done)
        finally:
            enricher.store.save_index()
    log.info("%d Genres, Styles, Länder und Städte aktualisiert.", written["count"])
    return phase
