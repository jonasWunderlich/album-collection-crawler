#!/usr/bin/env python3
"""
generate_site.py - Baut die statische Musik-Webseite aus library.json.

Ablauf (jede Phase lässt sich während des Laufs mit [s] überspringen, [q] beendet alles):
    1. Seiten planen      welche Seiten mit welchen Alben gebaut werden
    2. Alben anreichern   Bandcamp, Discogs, MusicBrainz, Wikipedia -> log/<jahr>.json
    3. Seiten rendern     HTML nach export/
    4. Cover laden        optional, danach werden die Seiten neu gerendert

Beispiele:
    python generate_site.py
    python generate_site.py --year 2026 --no-crawler
    python generate_site.py --download-covers --no-input
"""

from musiccrawler.core.platform_guard import ensure_native_arch

ensure_native_arch()

import argparse  # noqa: E402
import logging  # noqa: E402
import sys  # noqa: E402
from pathlib import Path  # noqa: E402
from typing import Any, Dict, List  # noqa: E402

from musiccrawler.core.album_log import AlbumLogStore  # noqa: E402
from musiccrawler.core.config import load_config  # noqa: E402
from musiccrawler.core.library import load_library  # noqa: E402
from musiccrawler.core.logging_setup import setup_logging  # noqa: E402
from musiccrawler.covers.download import download_missing_covers  # noqa: E402
from musiccrawler.enrich.album import AlbumCrawlSettings, AlbumEnricher  # noqa: E402
from musiccrawler.enrich.album_phase import enrich_albums  # noqa: E402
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
    parser.add_argument("--download-covers", action="store_true", help="Fehlende Cover automatisch herunterladen")
    parser.add_argument("--no-input", action="store_true", help="Keine interaktiven Fragen stellen")
    parser.add_argument("--verbose", "-v", action="store_true", help="Ausführliche Ausgabe")
    return parser.parse_args()


def render_all(pages: List[PageSpec], menu_links, config, store: AlbumLogStore, export_dir: Path) -> List[Dict[str, Any]]:
    """Rendert alle Seiten und gibt die Alben ohne Cover zurück (jedes Album nur einmal)."""
    missing: Dict[str, Dict[str, Any]] = {}
    for spec in pages:
        for album in render_page(spec, menu_links, config, store, export_dir):
            missing.setdefault(album["log_key"].lower().strip(), album)
    return list(missing.values())


def should_download_covers(args: argparse.Namespace) -> bool:
    if args.download_covers:
        return True
    if args.no_input or not sys.stdin.isatty():
        return False
    try:
        answer = input("Möchtest du versuchen, die fehlenden Cover jetzt herunterzuladen? (j/N): ")
    except EOFError:
        return False
    return answer.strip().lower() in ["j", "ja", "y", "yes"]


def main() -> None:
    args = parse_args()
    setup_logging(args.verbose)

    config = load_config(args.config)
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
    enricher = AlbumEnricher(AlbumCrawlSettings.from_config(config, crawlers_enabled=not args.no_crawler))
    phase = enrich_albums(albums_to_enrich(pages), store, enricher)
    if phase.quit_requested:
        log.info("Lauf beendet. Alle bisher gesammelten Daten sind gespeichert.")
        return

    # 3. Seiten rendern
    args.export_dir.mkdir(parents=True, exist_ok=True)
    missing_covers = render_all(pages, menu_links, config, store, args.export_dir)

    log.info("=" * 50)
    log.info("Webseiten-Generierung abgeschlossen!")
    if not missing_covers:
        log.info("Alle benötigten Album-Cover sind vorhanden.")
        return

    # 4. Cover laden und Seiten neu rendern
    log.info("Es fehlen Cover für %d unterschiedliche Alben.", len(missing_covers))
    if should_download_covers(args):
        log.info("Starte Download fehlender Cover...")
        cover_phase = download_missing_covers(missing_covers)
        log.info("Aktualisiere HTML-Dateien mit den neuen Covern...")
        render_all(pages, menu_links, config, store, args.export_dir)
        if cover_phase.quit_requested:
            log.info("Lauf beendet. Alle bisher geladenen Cover sind gespeichert.")
        log.info("Fertig!")


if __name__ == "__main__":
    main()
