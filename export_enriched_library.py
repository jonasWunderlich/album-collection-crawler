#!/usr/bin/env python3
"""
export_enriched_library.py - Export für die Quarkus-App: eine SQLite-Datenbank music.db.

Ziel: --database-out, sonst config.json -> export.database.file (z. B. <Quarkus>/src/main/data/music.db).
Inhalt: alle Alben mit den Details aus export_fields.json (Tracks, Credits, Notizen, Videos, Links, Wikipedia,
Reviews, Bandcamp …), Künstler, Labels, Genres, Styles, Länder, Städte, Weltübersicht und KI-Texte zu Jahren und
Jahrzehnten. Aufbau: docs/SQLITE-SCHNITTSTELLE.md, Ablauf: musiccrawler/export/run.py.

Außerhalb der Datenbank, relativ zum Crawler-Ordner:

    export/period-texts/...       Cache der KI-Texte; vorhandene Texte nur mit --refresh-period-texts neu
                                  -> config.json -> export.periods.texts.cache_dir
    export/thumbhash-cache.json   ThumbHashes der Cover, nur neu gerechnet, wenn sich die Cover-Datei ändert
                                  -> config.json -> export.thumb_hash.cache_file
    export/entities/...           Künstler und Labels mit Bildern -> config.json -> export.entities.out_dir

Beispiele:
    python export_enriched_library.py
    python export_enriched_library.py --database-out /tmp/music.db
    python export_enriched_library.py --no-period-texts            # keine neuen KI-Texte, nur der Cache
"""

import argparse
import logging
import sys
from pathlib import Path

from musiccrawler.core.config import load_config
from musiccrawler.core.logging_setup import setup_logging
from musiccrawler.export.entities import TEXT_MODES
from musiccrawler.export.run import ExportError, ExportOptions, run_export


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Exportiert die gesammelten Daten als music.db für die Quarkus-App.")
    parser.add_argument("--config", "-c", type=Path, default=Path("config.json"), help="Pfad zur config.json")
    parser.add_argument("--library", "-l", type=Path, default=None, help="Pfad zur library.json")
    parser.add_argument("--database-out", type=Path, default=None, help="Datei der Datenbank (statt export.database.file)")
    parser.add_argument("--fields", type=Path, default=None, help="Feld-Konfiguration der Album-Details (statt export.database.fields_file)")
    parser.add_argument("--no-entities", action="store_true", help="Künstler und Labels nicht nach export/entities kopieren")
    parser.add_argument("--entities-out", type=Path, default=None, help="Zielordner der Künstler/Labels (statt export.entities.out_dir)")
    parser.add_argument("--entity-texts", choices=TEXT_MODES, default=None, help="Texte der Künstler/Labels: full, summary oder none")
    parser.add_argument("--no-images", action="store_true", help="Keine Künstler-/Label-Bilder kopieren")
    parser.add_argument("--no-album-artists", action="store_true", help="Tabelle artist leer lassen")
    parser.add_argument("--no-publishers", action="store_true", help="Tabelle label leer lassen")
    parser.add_argument("--no-topics", action="store_true", help="Tabellen genre, style, country, city leer lassen")
    parser.add_argument("--no-world", action="store_true", help="Keine Weltübersicht (Tabelle overview)")
    parser.add_argument("--max-cities", type=int, default=None, help="Höchstens so viele Städte in der Weltübersicht (0 = alle, statt export.world.max_cities)")
    parser.add_argument("--no-periods", action="store_true", help="Keine Jahre/Jahrzehnte (Tabelle periodText)")
    parser.add_argument("--no-period-texts", action="store_true", help="Keine neuen KI-Texte erzeugen, nur den Cache nutzen")
    parser.add_argument("--refresh-period-texts", nargs="*", metavar="ZEITRAUM", default=None,
                        help="Vorhandene KI-Texte neu schreiben (kostet Geld): ohne Angabe alle, sonst z. B. 1979 1980s")
    parser.add_argument("--max-period-texts", type=int, default=None, help="Höchstens so viele neue KI-Texte (statt export.periods.texts.max_per_run)")
    parser.add_argument("--no-thumb-hash", action="store_true", help="Kein thumbHash (unscharfe Cover-Vorschau)")
    parser.add_argument("--thumb-hash-workers", type=int, default=None, help="Prozesse für neue ThumbHashes (0 = alle Kerne, statt export.thumb_hash.workers)")
    parser.add_argument("--verbose", "-v", action="store_true", help="Ausführliche Ausgabe")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    setup_logging(args.verbose)
    options = ExportOptions(
        library=args.library,
        database=args.database_out,
        fields=args.fields,
        entities=not args.no_entities,
        entities_out=args.entities_out,
        entity_texts=args.entity_texts,
        images=not args.no_images,
        album_artists=not args.no_album_artists,
        publishers=not args.no_publishers,
        topics=not args.no_topics,
        world=not args.no_world,
        max_cities=args.max_cities,
        periods=not args.no_periods,
        period_texts=not args.no_period_texts,
        refresh_period_texts=args.refresh_period_texts,
        max_period_texts=args.max_period_texts,
        thumb_hash=not args.no_thumb_hash,
        thumb_hash_workers=args.thumb_hash_workers,
    )
    try:
        run_export(load_config(args.config), options)
    except ExportError as exc:
        logging.getLogger("export").error("%s", exc)
        sys.exit(1)
    logging.getLogger("export").info("Fertig!")


if __name__ == "__main__":
    main()
