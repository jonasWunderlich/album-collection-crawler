"""
Ablauf des Exports (export_enriched_library.py): library.json + Crawl-Ablagen -> music.db.

    1. Alben lesen, versteckte entfernen, Genres/Städte bereinigen, mit den Crawl-Logs anreichern
    2. popularity und thumbHash ergänzen
    3. Künstler/Labels mit Bildern nach export/entities kopieren
    4. Künstler, Labels, Genres, Styles, Länder, Städte, Weltübersicht, Jahre/Jahrzehnte (mit KI-Texten) auswerten
    5. alles in eine neue music.db schreiben, die alte erst ersetzen, wenn alles geklappt hat

Der Export geht nie ins Netz, außer für neue KI-Texte (Claude API). Aufbau der Datenbank: docs/SQLITE-SCHNITTSTELLE.md.
"""

import json
import logging
from contextlib import nullcontext
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..core import cancel
from ..core.cities import fix_library_cities
from ..core.genres import fix_library_genres
from ..core.run_control import Phase
from ..sources.claude import ClaudeSettings, ClaudeWriter
from .album_artists import build_album_artists
from .database import writer as database_writer
from .database.tables import album_rows, overview_rows, period_text_rows
from .entities import export_entities
from .fields.config import FieldsConfigError, load_fields
from .library import enrich_library, load_crawled_year_data, visible_albums
from .period_texts import TextCache, TextSettings, add_period_texts
from .periods import PeriodSettings, build_periods
from .popularity import add_popularity
from .publishers import build_publishers
from .thumb_hashes import ThumbHashSettings, add_thumb_hashes
from .topic_stats import limits_from_config
from .topics import build_topics
from .world import WorldSettings, build_world

log = logging.getLogger("export")

DEFAULT_DATABASE = "export/music.db"
DEFAULT_ENTITIES_OUT = "export/entities"  # Künstler/Labels mit Bildern, relativ zum Crawler-Ordner
TOPICS = ("genre", "style", "country", "city")


class ExportError(Exception):
    """Der Export kann nicht starten oder die Datenbank nicht schreiben; die alte Datei bleibt."""


@dataclass
class ExportOptions:
    """Was dieser Lauf macht; None heißt: Wert aus config.json -> export."""

    library: Path | None = None
    database: Path | None = None
    fields: Path | None = None
    entities: bool = True
    entities_out: Path | None = None
    entity_texts: str | None = None
    images: bool = True
    album_artists: bool = True
    publishers: bool = True
    topics: bool = True
    world: bool = True
    max_cities: int | None = None
    periods: bool = True
    period_texts: bool = True
    refresh_period_texts: list[str] | None = None
    max_period_texts: int | None = None
    thumb_hash: bool = True
    thumb_hash_workers: int | None = None


@dataclass
class ExportData:
    """Was in die Datenbank geht."""

    albums: list[dict[str, Any]]
    crawl_lookup: dict[str, dict[str, Any]]
    artists: list[dict[str, Any]] = field(default_factory=list)
    publishers: list[dict[str, Any]] = field(default_factory=list)
    topics: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    world: dict[str, Any] = field(default_factory=dict)
    years: list[dict[str, Any]] = field(default_factory=list)
    decades: list[dict[str, Any]] = field(default_factory=list)


def database_file(config: dict[str, Any], options: ExportOptions) -> Path:
    """--database-out, sonst export.database.file, sonst export/music.db."""
    configured = ((config.get("export") or {}).get("database") or {}).get("file")
    return options.database or Path(configured or DEFAULT_DATABASE)


def run_export(config: dict[str, Any], options: ExportOptions) -> Path:
    """Der ganze Export. Gibt die geschriebene Datenbank zurück; ExportError, wenn nichts geschrieben wurde."""
    cfg = config.get("export", {})
    db_file = database_file(config, options)
    if not db_file.parent.exists():
        raise ExportError(f"Zielordner {db_file.parent} existiert nicht (config.json -> export.database.file oder --database-out).")
    field_specs = _field_specs(cfg, options)

    library_path = options.library or Path(config.get("library_path", "library.json"))
    log.info("Lese Hauptdatei '%s'...", library_path)
    library = json.loads(library_path.read_text(encoding="utf-8"))
    albums = visible_albums(library)
    hidden_count = len(library if isinstance(library, list) else library.get("albums", [])) - len(albums)

    crawl_lookup = _prepare_albums(albums, cfg, options)
    log.info("-> %d versteckte Alben (hidden: true) komplett entfernt.", hidden_count)
    data = ExportData(albums, crawl_lookup)

    image_prefix = _export_entities(albums, cfg, options)
    if cfg.get("album_artists", {}).get("enabled", True) and options.album_artists:
        data.artists = build_album_artists(albums, image_prefix=image_prefix, crawl_lookup=crawl_lookup)
        missing = [a["name"] for a in data.artists if not a.get("discogsId")]
        if missing:
            log.info("-> %d von %d Künstlern ohne discogsId, z. B.: %s", len(missing), len(data.artists), ", ".join(missing[:10]))
    if cfg.get("publishers", {}).get("enabled", True) and options.publishers:
        data.publishers = build_publishers(albums, image_prefix=image_prefix, crawl_lookup=crawl_lookup)

    topics_cfg = cfg.get("topics", {})
    if topics_cfg.get("enabled", True) and options.topics:
        data.topics = build_topics(albums, image_prefix=image_prefix, types=TOPICS, limits=limits_from_config(topics_cfg.get("limits")))
    world_cfg = cfg.get("world", {})
    if world_cfg.get("enabled", True) and options.world:
        data.world = _build_world(albums, data.topics, world_cfg, options)

    periods_cfg = cfg.get("periods", {})
    if periods_cfg.get("enabled", True) and options.periods:
        data.years, data.decades = build_period_overviews(albums, periods_cfg, options)

    write_database(db_file, data, field_specs)
    return db_file


def _field_specs(cfg: dict[str, Any], options: ExportOptions) -> list:
    fields_file = options.fields or Path(cfg.get("database", {}).get("fields_file", "export_fields.json"))
    try:
        specs = load_fields(fields_file)
    except FieldsConfigError as exc:
        raise ExportError(str(exc)) from exc
    if not specs:
        log.info("Hinweis: %s nicht gefunden, Alben ohne zusätzliche Details.", fields_file)
    return specs


def _prepare_albums(albums: list[dict[str, Any]], cfg: dict[str, Any], options: ExportOptions) -> dict[str, dict[str, Any]]:
    """Bereinigt und ergänzt die Alben (Genres, Städte, Crawl-Daten, popularity, thumbHash); gibt die Crawl-Daten zurück."""
    moved = fix_library_genres(albums)
    log.info("-> Genre/Style bei %d Alben umsortiert (Genres nur die 15 Discogs-Hauptgenres).", moved)
    fixed = fix_library_cities(albums)
    log.info("-> Stadt bei %d Alben bereinigt (\"Chicago, IL\" -> city \"Chicago\", state \"IL\").", fixed)

    crawl_lookup = load_crawled_year_data(Path("log"))
    counts = enrich_library(albums, crawl_lookup, cfg.get("cover_base_dir", "cover"))
    log.info("-> Für %d Alben wurde die 'urlCover' generiert.", counts["covers"])
    log.info("-> %d Alben wurden mit Crawl-Daten angereichert.", counts["enriched"])
    rated = add_popularity(albums, crawl_lookup)
    log.info("-> %d Alben mit popularity (0-100), %d ohne Daten (null).", rated, len(albums) - rated)

    thumb_settings = ThumbHashSettings.from_config(cfg.get("thumb_hash"))
    if options.thumb_hash_workers is not None:
        thumb_settings.workers = options.thumb_hash_workers
    if thumb_settings.enabled and options.thumb_hash:
        result = add_thumb_hashes(albums, thumb_settings)
        log.info("-> %d Alben mit thumbHash (%d neu berechnet, %d aus dem Cache), %d ohne lokales Cover, %d Fehler.",
                 result["albums"], result["computed"], result["cached"], result["missing"], result["failed"])
        if result["skipped"]:
            log.info("   %d Cover übersprungen; sie werden beim nächsten Export berechnet.", result["skipped"])
        cancel.reset()  # die folgenden Schritte sollen nicht als abgebrochen gelten
    return crawl_lookup


def _export_entities(albums: list[dict[str, Any]], cfg: dict[str, Any], options: ExportOptions) -> str:
    """Künstler/Labels mit Bildern nach export/entities; gibt den Bild-Präfix für die Datenbank zurück ("" ohne Bilder)."""
    entities_cfg = cfg.get("entities", {})
    exported = entities_cfg.get("enabled", True) and options.entities
    images = exported and entities_cfg.get("images", True) and options.images
    prefix = entities_cfg.get("url_prefix", entities_cfg.get("dir", "entities"))
    if exported:
        out = options.entities_out or Path(entities_cfg.get("out_dir") or DEFAULT_ENTITIES_OUT)
        result = export_entities(
            albums,
            out,
            prefix,
            types=entities_cfg.get("types", ("albumArtist", "publisher")),
            text_mode=options.entity_texts or entities_cfg.get("texts", "full"),
            images=images,
        )
        log.info("-> %d Künstler/Labels (%d Dateien und %d Bilder neu oder geändert) in %s/", result["entities"], result["written"], result["images"], out)
    return prefix if images else ""


def _build_world(albums, topics, world_cfg: dict[str, Any], options: ExportOptions) -> dict[str, Any]:
    """Weltübersicht; braucht Länder und Städte, auch wenn die Themen selbst aus sind."""
    if not {"country", "city"} <= topics.keys():
        topics = {**build_topics(albums, types=("country", "city")), **topics}
    settings = WorldSettings.from_config(world_cfg)
    if options.max_cities is not None:
        settings.max_cities = options.max_cities
    world = build_world(albums, topics, settings)
    log.info("-> Weltansicht: %d Länder, %d von %d Städten.", len(world["countries"]), len(world["cities"]), world["totals"]["cities"])
    return world


def build_period_overviews(albums, periods_cfg: dict[str, Any], options: ExportOptions):
    """Jahre und Jahrzehnte mit KI-Texten aus dem Cache bzw. neu über die Claude API. Gibt (years, decades) zurück."""
    years, decades, items = build_periods(albums, PeriodSettings.from_config(periods_cfg), PeriodSettings.decade_from_config(periods_cfg))
    texts_cfg = periods_cfg.get("texts", {})
    text_settings = TextSettings.from_config(texts_cfg)
    if not text_settings.enabled:
        return years, decades
    writer = None
    if options.period_texts:
        claude_settings = ClaudeSettings(**{k: texts_cfg[k] for k in ClaudeSettings.__dataclass_fields__ if k in texts_cfg})
        writer = ClaudeWriter(claude_settings)
        if not writer.available():
            log.info("-> Kein API-Key in %s: KI-Texte nur aus dem Cache.", claude_settings.api_key_env)
            writer = None
    limit = options.max_period_texts if options.max_period_texts is not None else int(text_settings.max_per_run or 0)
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
                                          refresh=options.refresh_period_texts)
            except Exception as exc:  # die Übersichten sollen auch ohne Texte geschrieben werden
                log.warning("-> KI-Texte %s übersprungen: %s", kind, exc)
                continue
            log.info("-> KI-Texte %s: %d neu, %d aus dem Cache, %d fehlen.",
                     kind, counts["generated"], counts["cached"], counts["missing"])
            if counts["outdated"]:
                log.info("   %d davon mit geänderter Datenlage; neu schreiben nur mit --refresh-period-texts.",
                         counts["outdated"])
    cancel.reset()  # die folgenden Schritte sollen nicht als abgebrochen gelten
    return years, decades


def write_database(db_file: Path, data: ExportData, field_specs: list) -> None:
    """Schreibt alle Tabellen in eine neue Datei und ersetzt die alte erst, wenn alles geklappt hat."""
    log.info("Baue Datenbank '%s' (Album-Details: %d von %d Attributen an)...",
             db_file, sum(1 for s in field_specs if s.enabled), len(field_specs))
    tables = {
        "album": album_rows(data.albums, data.crawl_lookup, field_specs),
        "artist": data.artists,
        "label": data.publishers,
        **{topic: data.topics.get(topic, []) for topic in TOPICS},
        "periodText": period_text_rows(data.years, data.decades),
        "overview": overview_rows(data.world),
    }
    try:
        counts = database_writer.build(db_file, tables, extra_columns={"album": {s.name: s.kind for s in field_specs}},
                                       expected_counts={"album": len(data.albums)})
    except Exception as exc:
        raise ExportError(f"Datenbank nicht geschrieben, die alte Datei bleibt: {exc}") from exc
    size = db_file.stat().st_size / 1024 / 1024
    log.info("-> %s (%.1f MB): %s", db_file.name, size, ", ".join(f"{name} {count}" for name, count in counts.items()))
