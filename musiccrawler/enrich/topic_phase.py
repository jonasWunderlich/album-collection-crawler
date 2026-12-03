"""
Phasen "Genres & Styles" und "Länder & Städte": laufen getrennt, jede mit mehreren Workern
über ihre Themen der Alben. Jede lässt sich einzeln mit [s] überspringen. Der Index wird
regelmäßig gespeichert, ein Abbruch kostet also nichts.
"""

import logging
from typing import Iterator, List, Tuple

from ..core.run_control import Phase
from ..core.workers import run_parallel
from .topic import TopicEnricher
from .topic_ids import TopicRef

log = logging.getLogger(__name__)

SAVE_INDEX_EVERY = 25

# (Name der Phase, Typen darin) in der Reihenfolge, in der sie laufen
TOPIC_PHASES: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    ("Genres & Styles", ("genre", "style")),
    ("Länder & Städte", ("country", "city")),
)


def split_topic_phases(refs: List[TopicRef]) -> Iterator[Tuple[str, List[TopicRef]]]:
    """Teilt die Themen auf die Phasen auf; Phasen ohne Themen fallen weg."""
    for name, types in TOPIC_PHASES:
        phase_refs = [ref for ref in refs if ref.type in types]
        if phase_refs:
            yield name, phase_refs


def crawl_topics(refs: List[TopicRef], enricher: TopicEnricher, name: str = "Genres, Styles, Länder & Städte") -> Phase:
    """Eine Phase: reichert die übergebenen Themen an."""
    written = {"count": 0}

    def done(ref, changed):
        if changed:
            written["count"] += 1
            if written["count"] % SAVE_INDEX_EVERY == 0:
                enricher.store.save_index()

    with Phase(name, total=len(refs), progress_seconds=10) as phase:
        try:
            run_parallel(phase, refs, enricher.enrich, label=lambda ref: f"{ref.type}: {ref.name}", on_done=done)
        finally:
            enricher.store.save_index()
    log.info("%s: %d aktualisiert.", name, written["count"])
    return phase


def crawl_topic_phases(refs: List[TopicRef], enricher: TopicEnricher) -> bool:
    """Alle Themen-Phasen nacheinander. False, wenn der Lauf mit [q] beendet wurde."""
    for name, phase_refs in split_topic_phases(refs):
        if crawl_topics(phase_refs, enricher, name).quit_requested:
            return False
    return True
