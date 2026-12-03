#!/usr/bin/env python3
"""
crawl_entities.py - Sammelt Infos zu Künstlern (albumArtist), Labels (publisher),
Genres, Styles, Ländern und Städten (genre, style, country, city).

Dieselbe Phase läuft auch am Ende von generate_site.py. Dieses Skript ist für
gezielte Läufe: einzelne Namen, einzelne Quellen, alles neu abfragen, ...
Während des Laufs: [s] oder [q] beendet die Phase, Strg+C ebenso. Alles bis dahin ist gespeichert.

Beispiele:
    python crawl_entities.py                                   # alle fälligen, neueste Alben zuerst
    python crawl_entities.py --type albumArtist --limit 100
    python crawl_entities.py --name "Germs" --name "Slash" --force
    python crawl_entities.py --step wikipedia --step images --older-than 180
    python crawl_entities.py --dry-run --limit 20              # nur anzeigen, was dran wäre
    python crawl_entities.py --type city --type country        # nur Länder & Städte
    python crawl_entities.py --type style --name "Post-Punk" --force
"""

from musiccrawler.core.platform_guard import ensure_native_arch

ensure_native_arch()

import argparse  # noqa: E402
import logging  # noqa: E402
import sys  # noqa: E402
from pathlib import Path  # noqa: E402

from musiccrawler.core.album_log import AlbumLogStore  # noqa: E402
from musiccrawler.core.config import load_config  # noqa: E402
from musiccrawler.core.entities import ENTITY_TYPES, EntityStore  # noqa: E402
from musiccrawler.core.library import load_library  # noqa: E402
from musiccrawler.core.logging_setup import setup_logging  # noqa: E402
from musiccrawler.core.workers import set_workers  # noqa: E402
from musiccrawler.enrich.entity import STEPS, EntityEnricher, EntitySettings  # noqa: E402
from musiccrawler.enrich.entity_phase import crawl_entities, entity_refs  # noqa: E402
from musiccrawler.enrich.topic import STEPS as TOPIC_STEPS  # noqa: E402
from musiccrawler.enrich.topic import TopicEnricher, TopicSettings  # noqa: E402
from musiccrawler.enrich.topic_ids import TOPIC_TYPES, collect_topics  # noqa: E402
from musiccrawler.enrich.topic_phase import crawl_topics, split_topic_phases  # noqa: E402

log = logging.getLogger("crawl_entities")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Sammelt Infos zu Künstlern und Labels aus library.json.")
    parser.add_argument("--config", "-c", type=Path, default=Path("config.json"), help="Pfad zur config.json")
    parser.add_argument("--library", "-l", type=Path, default=None, help="Pfad zur library.json")
    parser.add_argument("--type", "-t", action="append", choices=ENTITY_TYPES + TOPIC_TYPES, help="Nur dieses Attribut (mehrfach möglich)")
    parser.add_argument("--name", "-n", action="append", help="Nur dieser Name, exakt wie in library.json (mehrfach möglich)")
    parser.add_argument("--step", "-s", action="append", choices=sorted(set(STEPS) | set(TOPIC_STEPS)), help="Nur dieser Schritt (mehrfach möglich)")
    parser.add_argument("--force", action="store_true", help="Alles neu abfragen, auch was schon gefunden wurde")
    parser.add_argument("--older-than", type=int, default=0, metavar="TAGE", help="Gefundenes neu abfragen, wenn älter als TAGE")
    parser.add_argument("--retry-after", type=int, default=None, metavar="TAGE", help="Überschreibt retryAfterDays für diesen Lauf")
    parser.add_argument("--retry-not-found", action="store_true", help="'Nicht gefunden' sofort erneut versuchen")
    parser.add_argument("--no-images", action="store_true", help="Keine Bilder herunterladen")
    parser.add_argument("--limit", type=int, default=0, help="Höchstens so viele Künstler/Labels bearbeiten")
    parser.add_argument("--dry-run", action="store_true", help="Nur anzeigen, welche Schritte fällig wären")
    parser.add_argument("--workers", "-w", type=int, default=None, metavar="N",
                        help="So viele Einträge gleichzeitig (Standard: config.json workers, 1 = nacheinander)")
    parser.add_argument("--verbose", "-v", action="store_true", help="Ausführliche Ausgabe")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    setup_logging(args.verbose)
    config = load_config(args.config)
    set_workers(args.workers or config.get("workers", 4))
    if args.retry_after is not None:
        config["retryAfterDays"] = args.retry_after

    library_path = args.library or Path(config.get("library_path", "lists/library.json"))
    if not library_path.exists():
        log.error("Bibliotheksdatei %s existiert nicht!", library_path)
        sys.exit(1)
    albums = sorted(load_library(library_path), key=lambda a: a["addedDate"], reverse=True)

    store = EntityStore()
    entity_types = [t for t in (args.type or ENTITY_TYPES + TOPIC_TYPES) if t in ENTITY_TYPES]
    topic_types = [t for t in (args.type or ENTITY_TYPES + TOPIC_TYPES) if t in TOPIC_TYPES]

    # 1. Künstler & Labels
    steps = [s for s in (args.step or STEPS) if s in STEPS and not (args.no_images and s == "images")]
    settings = EntitySettings.from_config(config).adjusted(
        only_steps=steps, full=args.force, refresh_after_days=args.older_than, retry_not_found=args.retry_not_found
    )
    entity_types = [t for t in entity_types if t in settings.types or args.type]
    if steps and entity_types:
        refs = entity_refs(albums, AlbumLogStore(), entity_types, args.name)
        enricher = EntityEnricher(settings, store)
        if not run_phase("Künstler/Labels", refs, enricher, store, args, lambda ref: crawl_entities(ref, enricher)):
            return

    # 2. Genres & Styles, 3. Länder & Städte (getrennte Phasen, einzeln mit [s] überspringbar)
    topic_steps = [s for s in (args.step or TOPIC_STEPS) if s in TOPIC_STEPS and not (args.no_images and s == "images")]
    topic_settings = TopicSettings.from_config(config).adjusted(
        only_steps=topic_steps, full=args.force, refresh_after_days=args.older_than, retry_not_found=args.retry_not_found
    )
    topic_types = [t for t in topic_types if t in topic_settings.types or args.type]
    if topic_steps and topic_types and topic_settings.any_enabled:
        enricher = TopicEnricher(topic_settings, store)
        for name, refs in split_topic_phases(collect_topics(albums, topic_types, args.name)):
            if not run_phase(name, refs, enricher, store, args, lambda phase_refs, name=name: crawl_topics(phase_refs, enricher, name)):
                return
    log.info("Fertig!")


def run_phase(label, refs, enricher, store, args, crawl) -> bool:
    """Zeigt fällige Schritte (--dry-run) oder crawlt. False, wenn der Lauf beendet werden soll."""
    if args.name:
        missing = set(args.name) - {ref.name for ref in refs} - {raw for ref in refs for raw in getattr(ref, "raw", [])}
        for name in sorted(missing):
            log.debug("'%s' ist kein %s in library.json.", name, label)
    if args.dry_run:
        due = [(ref, enricher.due_steps(ref, store.load(ref.type, ref.name))) for ref in refs]
        due = [(ref, steps) for ref, steps in due if steps]
        log.info("%s: %d von %d haben fällige Schritte.", label, len(due), len(refs))
        for ref, ref_steps in due[: args.limit or 50]:
            log.info("  %-11s %-40s %3d Alben  -> %s", ref.type, ref.name[:40], len(ref.albums), ", ".join(ref_steps))
        return True
    if args.limit:
        refs = [ref for ref in refs if enricher.due_steps(ref, store.load(ref.type, ref.name))][: args.limit]
    phase = crawl(refs)
    return not phase.quit_requested


if __name__ == "__main__":
    main()
