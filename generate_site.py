#!/usr/bin/env python3
"""
generate_site.py - Sammelt Daten und Cover für library.json und baut optional die statische Webseite.

Ablauf (jede Phase lässt sich während des Laufs mit [s] überspringen, [q] beendet alles):
    1. Seiten planen      welche Alben in welcher Reihenfolge bearbeitet werden
    2. Alben anreichern   Bandcamp, Discogs, MusicBrainz, Wikipedia -> log/<jahr>.json
    3. Cover laden        fehlende Cover suchen
    4. Seiten rendern     HTML nach export/ (nur wenn config.json -> website.enabled oder --website)
    5. Künstler & Labels  MusicBrainz, Discogs, Wikidata, Wikipedia, Last.fm, Bandcamp -> entities/
                          (aus mit --no-entities; gezielte Läufe mit crawl_entities.py)
    6. Genres & Styles    Wikidata, Wikipedia, Last.fm, Discogs -> entities/
    7. Länder & Städte    Wikidata, Wikipedia, Musikszene, Kartenausschnitt, Konzertorte -> entities/
                          (6 und 7 ebenfalls aus mit --no-entities)

Beispiele:
    python generate_site.py
    python generate_site.py --year 2026 --no-crawler
    python generate_site.py --no-covers
    python generate_site.py --no-entities  # ohne Künstler und Labels
    python generate_site.py --website      # HTML-Seiten bauen, auch wenn sie in config.json aus sind
"""

from musiccrawler.core.platform_guard import ensure_native_arch

ensure_native_arch()

import argparse  # noqa: E402
import logging  # noqa: E402
import sys  # noqa: E402
from pathlib import Path  # noqa: E402
from typing import List  # noqa: E402

from musiccrawler.core.album_log import AlbumLogStore  # noqa: E402
from musiccrawler.core.config import load_config  # noqa: E402
from musiccrawler.core.entities import EntityStore  # noqa: E402
from musiccrawler.core.library import load_library  # noqa: E402
from musiccrawler.core.logging_setup import setup_logging  # noqa: E402
from musiccrawler.core.workers import set_workers  # noqa: E402
from musiccrawler.covers.download import download_missing_covers  # noqa: E402
from musiccrawler.covers.finder import find_missing_covers  # noqa: E402
from musiccrawler.enrich.album import AlbumCrawlSettings, AlbumEnricher  # noqa: E402
from musiccrawler.enrich.album_texts import AlbumTextSettings  # noqa: E402
from musiccrawler.enrich.album_phase import enrich_albums  # noqa: E402
from musiccrawler.enrich.entity import EntityEnricher, EntitySettings  # noqa: E402
from musiccrawler.enrich.entity_phase import crawl_entities, entity_refs  # noqa: E402
from musiccrawler.enrich.topic import TopicEnricher, TopicSettings  # noqa: E402
from musiccrawler.enrich.topic_ids import collect_topics  # noqa: E402
from musiccrawler.enrich.topic_phase import crawl_topic_phases  # noqa: E402
from musiccrawler.enrich.step_status import retry_after_days  # noqa: E402
from musiccrawler.website.page import render_page  # noqa: E402
from musiccrawler.website.page_plan import (  # noqa: E402
    PageSpec,
    albums_to_enrich,
    build_menu_links,
    collect_decades,
    collect_years,
    plan_pages,
)

log = logging.getLogger("generate_site")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Generiert statische Musik-Webseiten aus library.json.")
    parser.add_argument("--config", "-c", type=Path, default=Path("config.json"), help="Pfad zur config.json")
    parser.add_argument("--library", "-l", type=Path, default=None, help="Pfad zur library.json")
    parser.add_argument("--export-dir", "-o", type=Path, default=Path("export"), help="Ausgabeordner für HTML")
    parser.add_argument("--year", "-y", type=str, default=None, help="Nur ein bestimmtes Jahr generieren (z.B. 2026)")
    parser.add_argument("--decade", "-d", type=str, default=None, help="Nur eine bestimmte Dekade generieren (z.B. 2020s)")
    parser.add_argument("--specials-only", action="store_true", help="Nur Sonderseiten generieren")
    parser.add_argument("--no-crawler", action="store_true", help="Externe URL-Crawler (Bandcamp/Discogs/MusicBrainz) deaktivieren")
    parser.add_argument("--no-covers", action="store_true", help="Fehlende Cover nicht suchen")
    parser.add_argument("--retry-after", type=int, default=None, metavar="TAGE",
                        help="Erfolglose Suchen erst nach TAGE wiederholen (überschreibt retryAfterDays, 0 = alle sofort)")
    parser.add_argument("--no-entities", action="store_true", help="Künstler und Labels nicht anreichern")
    website = parser.add_mutually_exclusive_group()
    website.add_argument("--website", dest="website", action="store_true", default=None, help="HTML-Seiten bauen (überschreibt config.json)")
    website.add_argument("--no-website", dest="website", action="store_false", help="Keine HTML-Seiten bauen (überschreibt config.json)")
    # Ältere Aufrufe funktionieren weiter: Cover werden inzwischen immer gesucht, gefragt wird nicht mehr.
    parser.add_argument("--download-covers", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--no-input", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--workers", "-w", type=int, default=None, metavar="N",
                        help="So viele Einträge gleichzeitig (Standard: config.json workers, 1 = nacheinander)")
    parser.add_argument("--verbose", "-v", action="store_true", help="Ausführliche Ausgabe")
    return parser.parse_args()


def render_all(pages: List[PageSpec], menu_links, config, store: AlbumLogStore, export_dir: Path) -> None:
    """Rendert alle Seiten nach export_dir."""
    export_dir.mkdir(parents=True, exist_ok=True)
    for spec in pages:
        render_page(spec, menu_links, config, store, export_dir)


def main() -> None:
    args = parse_args()
    setup_logging(args.verbose)

    config = load_config(args.config)
    set_workers(args.workers or config.get("workers", 4))
    if args.retry_after is not None:
        config["retryAfterDays"] = args.retry_after
    pages_cfg = config.get("pages", {})

    library_path = args.library or Path(config.get("library_path", "lists/library.json"))
    if not library_path.exists():
        log.error("Bibliotheksdatei %s existiert nicht!", library_path)
        sys.exit(1)
    albums = load_library(library_path)

    # 1. Seiten planen
    years = collect_years(albums)
    menu_links = build_menu_links(pages_cfg, years, collect_decades(years))
    pages = plan_pages(albums, pages_cfg, only_year=args.year, only_decade=args.decade, specials_only=args.specials_only)

    # 2. Alben anreichern
    store = AlbumLogStore()
    crawl = not args.no_crawler
    enricher = AlbumEnricher(AlbumCrawlSettings.from_config(config, crawl), AlbumTextSettings.from_config(config, crawl))
    to_enrich = albums_to_enrich(pages, order=config.get("crawlOrder", "addedDate"))
    phase = enrich_albums(to_enrich, store, enricher)
    if phase.quit_requested:
        log.info("Lauf beendet. Alle bisher gesammelten Daten sind gespeichert.")
        return

    # 3. Cover laden
    missing_covers = find_missing_covers([album for album, _ in to_enrich], config, store)
    if missing_covers:
        log.info("Es fehlen Cover für %d unterschiedliche Alben.", len(missing_covers))
    else:
        log.info("Alle benötigten Album-Cover sind vorhanden.")
    if missing_covers and not args.no_covers:
        cover_phase = download_missing_covers(missing_covers, retry_after_days(config))
        if cover_phase.quit_requested:
            log.info("Lauf beendet. Alle bisher geladenen Cover sind gespeichert.")
            return

    # 4. Seiten rendern
    build_website = args.website if args.website is not None else config.get("website", {}).get("enabled", True)
    if build_website:
        render_all(pages, menu_links, config, store, args.export_dir)
        log.info("Webseiten-Generierung abgeschlossen!")
    else:
        log.info("HTML-Seiten übersprungen (config.json -> website.enabled ist false, mit --website trotzdem bauen).")

    # 5. Künstler & Labels
    entity_settings = EntitySettings.from_config(config, crawl and not args.no_entities)
    if entity_settings.any_enabled:
        refs = entity_refs([album for album, _ in to_enrich], store, entity_settings.types)
        entity_phase = crawl_entities(refs, EntityEnricher(entity_settings, EntityStore()))
        if entity_phase.quit_requested:
            log.info("Lauf beendet.")
            return

    # 6. Genres & Styles, 7. Länder & Städte
    topic_settings = TopicSettings.from_config(config, crawl and not args.no_entities)
    if topic_settings.any_enabled:
        topic_refs = collect_topics([album for album, _ in to_enrich], topic_settings.types)
        if not crawl_topic_phases(topic_refs, TopicEnricher(topic_settings, EntityStore())):
            log.info("Lauf beendet.")
            return
    log.info("Fertig!")


if __name__ == "__main__":
    main()
