#!/usr/bin/env python3
"""
export_enriched_library.py - Export für die Quarkus-App.

Standard: eine SQLite-Datenbank (config.json -> export.database.file, z. B. <Quarkus>/src/main/data/music.db) mit
allem, was früher in den JSON-Dateien stand, plus den Album-Details aus export_fields.json (Tracks, Credits, Notizen,
Videos, Links, Wikipedia, Reviews, Bandcamp …). Tabellen: album, artist, label, genre, style, country, city,
periodText (KI-Texte zu Jahren/Jahrzehnten), overview (world), meta, columnInfo. Siehe docs/KONZEPT-SQLITE.md.

Mit --json (oder export.database.json: true, oder ohne Datenbank) zusätzlich wie früher als JSON-Dateien in
config.json -> export.resources_dir:

    library.json         alle nicht versteckten Alben mit urlCover, thumbHash, Links aus den Logs und urlTexts;
                         genre enthält nur die 15 Discogs-Hauptgenres, alles andere wandert nach style;
                         city ohne Kürzel ("Chicago, IL" -> city "Chicago", state "IL")
    releaseYears.json    alle Jahre und Jahrzehnte
    albumArtists.json    alle Künstler mit Links, Texten, Orten, Lebensdaten, Genres, Styles, Tags, Bewertung
    publisher.json       alle Labels mit Links, Texten, Ort, Gründung, Label-Code, Mutter-/Sublabels, Bewertung
    genres.json, styles.json, countries.json, cities.json
                         Beschreibung, Fakten, Musikgeschichte/Szene der Orte, Koordinaten, dazu
                         gewichtete Genres/Styles/Länder/Städte und Bewertungen aus der eigenen Sammlung
    world.json           kompakter Überblick für die Weltansicht: Kennzahlen, Länder mit Gewichtung, Städte
                         zum Einzeichnen (höchstens export.world.max_cities), Genres, Styles, Labels, Künstler
    year.json, decade.json
                         pro Jahr bzw. Jahrzehnt: Kennzahlen, Genres, Styles, Länder, Städte, Labels, Künstler,
                         wichtigste Alben und ein KI-Text zur Musikgeschichte (Claude API, ANTHROPIC_API_KEY)

Nicht in das Quarkus-Projekt, sondern in eigene Ordner (relativ zum Crawler-Ordner) kommen:

    album-texts/...      Wikipedia, Bandcamp, Kritiken pro Album (aus album_texts/)
                         -> config.json -> export.album_texts.out_dir (Standard: export/album-texts)
    period-texts/...     Cache der KI-Texte zu Jahren/Jahrzehnten; vorhandene Texte nur mit --refresh-period-texts neu
                         -> config.json -> export.periods.texts.cache_dir (Standard: export/period-texts)
    thumbhash-cache.json ThumbHashes der Cover, nur neu gerechnet, wenn sich die Cover-Datei ändert
                         -> config.json -> export.thumb_hash.cache_file (Standard: export/thumbhash-cache.json)
    entities/...         Künstler und Labels: index.json pro Attribut + eine Datei pro Eintrag, Bilder
                         -> config.json -> export.entities.out_dir (Standard: export/entities)

Was exportiert wird, steht in config.json -> export und lässt sich hier abschalten.
Dateien werden nur geschrieben, wenn sich ihr Inhalt geändert hat.

Beispiele:
    python export_enriched_library.py
    python export_enriched_library.py --no-entities --no-texts      # nur library.json wie früher
    python export_enriched_library.py --entity-texts summary          # Künstler/Labels nur mit Zusammenfassungen
    python export_enriched_library.py --out /tmp/export-test
    python export_enriched_library.py --json                         # Datenbank + die alten JSON-Dateien
    python export_enriched_library.py --no-database                  # nur die alten JSON-Dateien
"""

import argparse
import json
import logging
import sys
from contextlib import nullcontext
from pathlib import Path

from musiccrawler.core import cancel
from musiccrawler.core.config import load_config
from musiccrawler.core.cities import fix_library_cities
from musiccrawler.core.genres import fix_library_genres
from musiccrawler.core.logging_setup import setup_logging
from musiccrawler.core.run_control import Phase
from musiccrawler.export.album_artists import build_album_artists
from musiccrawler.export.popularity import add_popularity
from musiccrawler.export.publishers import build_publishers
from musiccrawler.export.topics import build_topics
from musiccrawler.export.topic_stats import limits_from_config
from musiccrawler.export.world import WorldSettings, build_world
from musiccrawler.export.periods import PeriodSettings, build_periods
from musiccrawler.export.period_texts import TextCache, TextSettings, add_period_texts
from musiccrawler.sources.claude import ClaudeSettings, ClaudeWriter
from musiccrawler.export.album_texts import export_album_texts
from musiccrawler.export.entities import TEXT_MODES, export_entities
from musiccrawler.export.files import write_json
from musiccrawler.export.database import writer as database_writer
from musiccrawler.export.database.tables import album_rows, overview_rows, period_text_rows
from musiccrawler.export.fields.config import FieldsConfigError, load_fields
from musiccrawler.export.thumb_hashes import ThumbHashSettings, add_thumb_hashes
from musiccrawler.export.library import enrich_library, load_crawled_year_data, visible_albums, years_and_decades

log = logging.getLogger("export")

# Album-Texte und Künstler/Labels liegen außerhalb des Quarkus-Projekts, relativ zum Crawler-Ordner
DEFAULT_TEXTS_OUT = "export/album-texts"
DEFAULT_ENTITIES_OUT = "export/entities"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Exportiert library.json und gesammelte Daten für die Quarkus-App.")
    parser.add_argument("--config", "-c", type=Path, default=Path("config.json"), help="Pfad zur config.json")
    parser.add_argument("--library", "-l", type=Path, default=None, help="Pfad zur library.json")
    parser.add_argument("--out", "-o", type=Path, default=None, help="Zielordner (statt export.resources_dir)")
    parser.add_argument("--no-texts", action="store_true", help="Keine Album-Texte exportieren")
    parser.add_argument("--texts-out", type=Path, default=None, help="Zielordner der Album-Texte (statt export.album_texts.out_dir)")
    parser.add_argument("--no-entities", action="store_true", help="Keine Künstler und Labels exportieren")
    parser.add_argument("--entities-out", type=Path, default=None, help="Zielordner der Künstler/Labels (statt export.entities.out_dir)")
    parser.add_argument("--entity-texts", choices=TEXT_MODES, default=None, help="Texte der Künstler/Labels: full, summary oder none")
    parser.add_argument("--no-album-artists", action="store_true", help="Keine albumArtists.json schreiben")
    parser.add_argument("--no-publishers", action="store_true", help="Keine publisher.json schreiben")
    parser.add_argument("--no-topics", action="store_true", help="Keine genres.json, styles.json, countries.json, cities.json schreiben")
    parser.add_argument("--no-world", action="store_true", help="Keine world.json schreiben")
    parser.add_argument("--max-cities", type=int, default=None, help="Höchstens so viele Städte in world.json (0 = alle, statt export.world.max_cities)")
    parser.add_argument("--no-periods", action="store_true", help="Keine year.json und decade.json schreiben")
    parser.add_argument("--no-period-texts", action="store_true", help="Keine neuen KI-Texte erzeugen, nur den Cache nutzen")
    parser.add_argument("--refresh-period-texts", nargs="*", metavar="ZEITRAUM", default=None,
                        help="Vorhandene KI-Texte neu schreiben (kostet Geld): ohne Angabe alle, sonst z. B. 1979 1980s")
    parser.add_argument("--max-period-texts", type=int, default=None, help="Höchstens so viele neue KI-Texte (statt export.periods.texts.max_per_run)")
    parser.add_argument("--no-thumb-hash", action="store_true", help="Kein thumbHash (unscharfe Cover-Vorschau) in library.json")
    parser.add_argument("--thumb-hash-workers", type=int, default=None, help="Prozesse für neue ThumbHashes (0 = alle Kerne, statt export.thumb_hash.workers)")
    parser.add_argument("--no-images", action="store_true", help="Keine Künstler-/Label-Bilder kopieren")
    parser.add_argument("--no-database", action="store_true", help="Keine SQLite-Datenbank, nur die JSON-Dateien wie früher")
    parser.add_argument("--database-out", type=Path, default=None, help="Datei der Datenbank (statt export.database.file)")
    parser.add_argument("--fields", type=Path, default=None, help="Feld-Konfiguration der Album-Details (statt export.database.fields_file)")
    parser.add_argument("--json", action="store_true", help="Zusätzlich die JSON-Dateien wie früher schreiben")
    parser.add_argument("--verbose", "-v", action="store_true", help="Ausführliche Ausgabe")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    setup_logging(args.verbose)
    config = load_config(args.config)
    cfg = config.get("export", {})

    out_dir = args.out or Path(cfg.get("resources_dir", "export/app"))
    db_cfg = cfg.get("database", {})
    use_database = db_cfg.get("enabled", True) and not args.no_database
    write_files = not use_database or args.json or bool(db_cfg.get("json", False))
    db_file = database_file(args, db_cfg, out_dir)
    check_dir = out_dir if write_files else db_file.parent
    if not check_dir.parent.exists():
        log.error("Zielordner %s existiert nicht (config.json -> export.resources_dir / export.database.file oder --out).", check_dir.parent)
        sys.exit(1)
    field_specs = []
    if use_database:
        fields_file = args.fields or Path(db_cfg.get("fields_file", "export_fields.json"))
        try:
            field_specs = load_fields(fields_file)
        except FieldsConfigError as exc:
            log.error("%s", exc)
            sys.exit(1)
        if not field_specs:
            log.info("Hinweis: %s nicht gefunden, Alben ohne zusätzliche Details.", fields_file)
    library_path = args.library or Path(config.get("library_path", "library.json"))

    log.info("Lese Hauptdatei '%s'...", library_path)
    library = json.loads(library_path.read_text(encoding="utf-8"))
    albums = visible_albums(library)
    hidden_count = len(library if isinstance(library, list) else library.get("albums", [])) - len(albums)

    moved = fix_library_genres(albums)
    log.info("-> Genre/Style bei %d Alben umsortiert (Genres nur die 15 Discogs-Hauptgenres).", moved)
    fixed = fix_library_cities(albums)
    log.info("-> Stadt bei %d Alben bereinigt (\"Chicago, IL\" -> city \"Chicago\", state \"IL\").", fixed)

    crawl_lookup = load_crawled_year_data(Path("log"))
    counts = enrich_library(albums, crawl_lookup, cfg.get("cover_base_dir", "cover"))
    log.info("-> %d versteckte Alben (hidden: true) komplett entfernt.", hidden_count)
    log.info("-> Für %d Alben wurde die 'urlCover' generiert.", counts["covers"])
    log.info("-> %d Alben wurden mit Crawl-Daten angereichert.", counts["enriched"])
    rated = add_popularity(albums, crawl_lookup)
    log.info("-> %d Alben mit popularity (0-100), %d ohne Daten (null).", rated, len(albums) - rated)

    thumb_settings = ThumbHashSettings.from_config(cfg.get("thumb_hash"))
    if args.thumb_hash_workers is not None:
        thumb_settings.workers = args.thumb_hash_workers
    if thumb_settings.enabled and not args.no_thumb_hash:
        result = add_thumb_hashes(albums, thumb_settings)
        log.info("-> %d Alben mit thumbHash (%d neu berechnet, %d aus dem Cache), %d ohne lokales Cover, %d Fehler.",
                 result["albums"], result["computed"], result["cached"], result["missing"], result["failed"])
        if result["skipped"]:
            log.info("   %d Cover übersprungen; sie werden beim nächsten Export berechnet.", result["skipped"])
        cancel.reset()  # die folgenden Schritte sollen nicht als abgebrochen gelten

    texts_cfg = cfg.get("album_texts", {})
    if texts_cfg.get("enabled", True) and not args.no_texts:
        texts_out = args.texts_out or Path(texts_cfg.get("out_dir") or DEFAULT_TEXTS_OUT)
        url_prefix = texts_cfg.get("url_prefix", texts_cfg.get("dir", "album-texts"))
        result = export_album_texts(albums, texts_out, url_prefix)
        log.info("-> %d Alben mit Texten (%d Dateien neu oder geändert) in %s/", result["albums"], result["copied"], texts_out)

    entities_cfg = cfg.get("entities", {})
    entities_exported = entities_cfg.get("enabled", True) and not args.no_entities
    images_exported = entities_exported and entities_cfg.get("images", True) and not args.no_images
    entities_prefix = entities_cfg.get("url_prefix", entities_cfg.get("dir", "entities"))
    if entities_exported:
        entities_out = args.entities_out or Path(entities_cfg.get("out_dir") or DEFAULT_ENTITIES_OUT)
        result = export_entities(
            albums,
            entities_out,
            entities_prefix,
            types=entities_cfg.get("types", ("albumArtist", "publisher")),
            text_mode=args.entity_texts or entities_cfg.get("texts", "full"),
            images=images_exported,
        )
        log.info("-> %d Künstler/Labels (%d Dateien und %d Bilder neu oder geändert) in %s/", result["entities"], result["written"], result["images"], entities_out)

    if write_files:
        output_data = albums if isinstance(library, list) else {"albums": albums}
        library_file = out_dir / cfg.get("library_file", "library.json")
        log.info("Speichere bereinigtes JSON (%d Alben) in '%s'...", len(albums), library_file)
        write_json(library_file, output_data)

    artists, publishers, world, years, decades = [], [], {}, [], []
    artists_cfg = cfg.get("album_artists", {})
    if artists_cfg.get("enabled", True) and not args.no_album_artists:
        artists = build_album_artists(albums, image_prefix=entities_prefix if images_exported else "", crawl_lookup=crawl_lookup)
        if write_files:
            artists_file = out_dir / artists_cfg.get("file", "albumArtists.json")
            log.info("Speichere %d Künstler in '%s'...", len(artists), artists_file)
            write_json(artists_file, artists)
        missing = [a["name"] for a in artists if not a.get("discogsId")]
        if missing:
            log.info("-> %d von %d Künstlern ohne discogsId, z. B.: %s", len(missing), len(artists), ", ".join(missing[:10]))

    publishers_cfg = cfg.get("publishers", {})
    if publishers_cfg.get("enabled", True) and not args.no_publishers:
        publishers = build_publishers(albums, image_prefix=entities_prefix if images_exported else "", crawl_lookup=crawl_lookup)
        if write_files:
            publishers_file = out_dir / publishers_cfg.get("file", "publisher.json")
            log.info("Speichere %d Labels in '%s'...", len(publishers), publishers_file)
            write_json(publishers_file, publishers)

    topics_cfg = cfg.get("topics", {})
    topics = {}
    if topics_cfg.get("enabled", True) and not args.no_topics:
        files = {"genre": "genres.json", "style": "styles.json", "country": "countries.json", "city": "cities.json", **topics_cfg.get("files", {})}
        topics = build_topics(albums, image_prefix=entities_prefix if images_exported else "", types=files,
                              limits=limits_from_config(topics_cfg.get("limits")))
        for topic_type, entries in topics.items():
            if write_files:
                log.info("Speichere %d Einträge in '%s'...", len(entries), out_dir / files[topic_type])
                write_json(out_dir / files[topic_type], entries)

    world_cfg = cfg.get("world", {})
    topics_exported = dict(topics)  # world braucht Länder/Städte, auch wenn die Themen selbst aus sind
    if world_cfg.get("enabled", True) and not args.no_world:
        if not {"country", "city"} <= topics.keys():
            topics = {**build_topics(albums, types=("country", "city")), **topics}
        settings = WorldSettings.from_config(world_cfg)
        if args.max_cities is not None:
            settings.max_cities = args.max_cities
        world = build_world(albums, topics, settings)
        if write_files:
            world_file = out_dir / world_cfg.get("file", "world.json")
            log.info("Speichere Weltansicht (%d Länder, %d von %d Städten) in '%s'...",
                     len(world["countries"]), len(world["cities"]), world["totals"]["cities"], world_file)
            write_json(world_file, world, indent=None)

    periods_cfg = cfg.get("periods", {})
    if periods_cfg.get("enabled", True) and not args.no_periods:
        years, decades = export_periods(albums, out_dir, periods_cfg, args, write_files)

    if write_files:
        years_file = out_dir / cfg.get("years_file", "releaseYears.json")
        log.info("Speichere Jahre & Jahrzehnte in '%s'...", years_file)
        write_json(years_file, years_and_decades(albums))

    if use_database:
        export_database(db_file, albums, crawl_lookup, field_specs, artists, publishers, topics_exported, world, years, decades)
    log.info("Fertig!")


def database_file(args: argparse.Namespace, db_cfg: dict, out_dir: Path) -> Path:
    """--database-out, sonst export.database.file; mit --out landet die Datei dort, sonst neben dem resources-Ordner in data/."""
    if args.database_out:
        return args.database_out
    configured = db_cfg.get("file")
    if args.out:
        return args.out / Path(configured or "music.db").name
    return Path(configured) if configured else out_dir.parent / "data" / "music.db"


def export_database(db_file: Path, albums, crawl_lookup, field_specs, artists, publishers, topics, world, years, decades) -> None:
    """Schreibt alle Tabellen in eine neue Datei und ersetzt die alte erst, wenn alles geklappt hat."""
    log.info("Baue Datenbank '%s' (Album-Details: %d von %d Attributen an)...",
             db_file, sum(1 for s in field_specs if s.enabled), len(field_specs))
    data = {
        "album": album_rows(albums, crawl_lookup, field_specs),
        "artist": artists,
        "label": publishers,
        "genre": topics.get("genre", []),
        "style": topics.get("style", []),
        "country": topics.get("country", []),
        "city": topics.get("city", []),
        "periodText": period_text_rows(years, decades),
        "overview": overview_rows(world),
    }
    try:
        counts = database_writer.build(db_file, data, extra_columns={"album": {s.name: s.kind for s in field_specs}},
                                       expected_counts={"album": len(albums)})
    except Exception as exc:
        log.error("Datenbank nicht geschrieben, die alte Datei bleibt: %s", exc)
        sys.exit(1)
    size = db_file.stat().st_size / 1024 / 1024
    log.info("-> %s (%.1f MB): %s", db_file.name, size, ", ".join(f"{name} {count}" for name, count in counts.items()))


def export_periods(albums, out_dir: Path, periods_cfg: dict, args: argparse.Namespace, write_files: bool = True):
    """year.json und decade.json, mit KI-Texten aus dem Cache bzw. neu über die Claude API. Gibt (years, decades) zurück."""
    years, decades, items = build_periods(albums, PeriodSettings.from_config(periods_cfg), PeriodSettings.decade_from_config(periods_cfg))
    texts_cfg = periods_cfg.get("texts", {})
    text_settings = TextSettings.from_config(texts_cfg)
    if text_settings.enabled:
        writer = None
        if not args.no_period_texts:
            claude_settings = ClaudeSettings(**{k: texts_cfg[k] for k in ClaudeSettings.__dataclass_fields__ if k in texts_cfg})
            writer = ClaudeWriter(claude_settings)
            if not writer.available():
                log.info("-> Kein API-Key in %s: KI-Texte nur aus dem Cache.", claude_settings.api_key_env)
                writer = None
        limit = args.max_period_texts if args.max_period_texts is not None else int(text_settings.max_per_run or 0)
        budget = [limit if limit > 0 else -1]
        cache = TextCache(Path(text_settings.cache_dir))
        min_albums = int(text_settings.min_albums or 0)
        total = sum(1 for entries in (decades, years) for e in entries if e["totals"]["albums"] >= min_albums)
        # wie die Crawler-Phasen: Fortschritt, s überspringt die Texte (Cache-Texte bleiben), q beendet sie
        phase = Phase("KI-Texte Jahre & Jahrzehnte", total=total) if writer else nullcontext(None)
        with phase as running:
            for kind, entries in (("decade", decades), ("year", years)):
                try:
                    counts = add_period_texts(kind, entries, items[kind], writer, text_settings, cache, budget, running,
                                              refresh=args.refresh_period_texts)
                except Exception as exc:  # die Übersichten sollen auch ohne Texte geschrieben werden
                    log.warning("-> KI-Texte %s übersprungen: %s", kind, exc)
                    continue
                log.info("-> KI-Texte %s: %d neu, %d aus dem Cache, %d fehlen.",
                         kind, counts["generated"], counts["cached"], counts["missing"])
                if counts["outdated"]:
                    log.info("   %d davon mit geänderter Datenlage; neu schreiben nur mit --refresh-period-texts.",
                             counts["outdated"])
        cancel.reset()  # die folgenden Schritte sollen nicht als abgebrochen gelten
    if write_files:
        for name, default, entries in (("year_file", "year.json", years), ("decade_file", "decade.json", decades)):
            path = out_dir / periods_cfg.get(name, default)
            log.info("Speichere %d Einträge in '%s'...", len(entries), path)
            write_json(path, entries, indent=None)
    return years, decades


if __name__ == "__main__":
    main()
