"""
Album-Anreicherung.

Ergänzt den Log-Eintrag eines Albums (log/<jahr>.json) um Daten aus externen
Quellen. Jeder Schritt ist eine eigene Methode mit derselben Form:

    1. prüfen, ob der Schritt laufen muss (abhängig von config.json -> urlCrawler)
    2. abfragen und das Ergebnis in den Eintrag schreiben
    3. True zurückgeben, wenn sich der Eintrag geändert hat

Jede Suche wird unter "status.<quelle>" vermerkt ({"status": "found"/"not_found", "checked": Datum}).
Was nichts gefunden hat, wird erst nach retryAfterDays (config.json, Standard 45) erneut gesucht,
mit "full" sofort. Ältere Einträge ohne Datum bekommen beim ersten Lauf das heutige Datum.

Schritte in dieser Reihenfolge:
    bandcamp     -> links.ALBUM_LINK / links.ARTIST_LINK
    video        -> links.VIDEO_LINK (aus der library, ohne Abfrage)
    discogs      -> discogs (über discogs_release_id)
    musicbrainz  -> musicbrainz + wikipedia (nur für Alben, die auf einer Jahres-Seite stehen)
    texts        -> Wikipedia-Artikel, Bandcamp-Details, Lyrics, Kritiken (enrich/album_texts.py)
"""

import logging
import threading
from dataclasses import dataclass
from typing import Any, Dict, Optional, Set

from ..sources import bandcamp, discogs, musicbrainz, wikidata
from .album_texts import AlbumTextEnricher, AlbumTextSettings
from .step_status import DEFAULT_RETRY_AFTER_DAYS, not_found_recently, result_status, retry_after_days, status_map, step_record, today

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class SourceSwitch:
    """
    Schalter einer Quelle aus config.json -> urlCrawler.<quelle>.

    enabled:       Quelle überhaupt abfragen
    missing_only:  bei Discogs: Alben ohne Daten abfragen (sonst nur mit full)
    full:          alle Alben erneut abfragen, auch innerhalb von retryAfterDays
    """

    enabled: bool
    missing_only: bool
    full: bool

    @classmethod
    def from_config(cls, cfg: Dict[str, Any], crawlers_enabled: bool) -> "SourceSwitch":
        return cls(
            enabled=crawlers_enabled and cfg.get("enabled", True),
            missing_only=cfg.get("missing_only", False),
            full=cfg.get("full", False),
        )


@dataclass(frozen=True)
class AlbumCrawlSettings:
    bandcamp: SourceSwitch
    discogs: SourceSwitch
    musicbrainz: SourceSwitch
    retry_after_days: int = DEFAULT_RETRY_AFTER_DAYS

    @classmethod
    def from_config(cls, config: Dict[str, Any], crawlers_enabled: bool = True) -> "AlbumCrawlSettings":
        url_crawler = config.get("urlCrawler", {})
        return cls(
            bandcamp=SourceSwitch.from_config(url_crawler.get("bandcamp", {}), crawlers_enabled),
            discogs=SourceSwitch.from_config(url_crawler.get("discogs", {}), crawlers_enabled),
            musicbrainz=SourceSwitch.from_config(url_crawler.get("musicbrainz", {}), crawlers_enabled),
            retry_after_days=retry_after_days(config),
        )


class AlbumEnricher:
    """Reichert Album-Log-Einträge Schritt für Schritt an."""

    def __init__(self, settings: AlbumCrawlSettings, text_settings: Optional[AlbumTextSettings] = None):
        self.settings = settings
        self.texts = AlbumTextEnricher(text_settings) if text_settings and text_settings.any_enabled else None
        self._bandcamp_searched: Set[str] = set()  # pro Lauf nur einmal pro Album suchen
        self._local = threading.local()  # pro Worker-Thread: Zustand des gerade laufenden Albums

    @property
    def _stamped(self) -> bool:
        """Ob beim aktuellen Album ein fehlendes Suchdatum nachgetragen wurde."""
        return getattr(self._local, "stamped", False)

    @_stamped.setter
    def _stamped(self, value: bool) -> None:
        self._local.stamped = value

    def enrich(self, album: Dict[str, Any], entry: Dict[str, Any], on_year_page: bool) -> bool:
        """
        Führt alle Schritte für ein Album aus.

        album:         normalisiertes Album aus der library (core.library)
        entry:         sein Log-Eintrag, wird direkt verändert
        on_year_page:  ob das Album auf einer Jahres-Seite steht (nur dann wird MusicBrainz gesucht)
        Gibt True zurück, wenn neue Daten abgefragt wurden und der Eintrag gespeichert werden sollte.
        """
        self._stamped = False
        changed = self._bandcamp(album, entry)
        self._video(album, entry)
        changed = self._discogs(album, entry) or changed
        changed = self._musicbrainz(album, entry, on_year_page) or changed
        if self.texts:
            changed = self.texts.enrich(album, entry) or changed
        return changed or self._stamped

    # ── Wann zuletzt gesucht ──────────────────────────────────────────────

    def _retry_due(self, entry: Dict[str, Any], source: str, full: bool) -> bool:
        """
        Soll eine Suche, die früher nichts gefunden hat, wiederholt werden?
        Ohne Datum (Einträge von vor dieser Regel) zählt der heutige Tag: erst in retryAfterDays wieder.
        """
        if full:
            return True
        statuses = status_map(entry)
        status = step_record(statuses.get(source))
        if not status or not status.get("checked"):
            statuses[source] = {"status": "not_found", "checked": today()}
            self._stamped = True  # Datum speichern, sonst gälte beim nächsten Lauf wieder "heute"
            return False
        return not not_found_recently(status, self.settings.retry_after_days)

    @staticmethod
    def _record(entry: Dict[str, Any], source: str, found: bool) -> None:
        status_map(entry)[source] = result_status(found)

    # ── Bandcamp ──────────────────────────────────────────────────────────

    def _bandcamp(self, album: Dict[str, Any], entry: Dict[str, Any]) -> bool:
        switch = self.settings.bandcamp
        key = album["log_key"]
        if not switch.enabled or key in self._bandcamp_searched:
            return False

        album_link = (entry.get("links", {}).get("ALBUM_LINK") or "").strip()
        if album_link.startswith("http"):
            needed = switch.full
        elif album_link.startswith("not_found"):
            needed = self._retry_due(entry, "bandcamp", switch.full)
        else:
            needed = True
        if not needed:
            return False

        self._bandcamp_searched.add(key)
        log.info("Suche Bandcamp-Links für: %s", key)
        found = bandcamp.find_links(album["artist"], album["title"])

        links = entry.get("links", {})
        links["ALBUM_LINK"] = found.get("ALBUM_LINK") or "not_found"
        if found.get("ARTIST_LINK"):
            links["ARTIST_LINK"] = found["ARTIST_LINK"]
        entry["links"] = links
        self._record(entry, "bandcamp", bool(found.get("ALBUM_LINK")))
        return True

    # ── Video ─────────────────────────────────────────────────────────────

    @staticmethod
    def _video(album: Dict[str, Any], entry: Dict[str, Any]) -> None:
        """Übernimmt den Video-Link aus der library (er hat Vorrang vor dem Log)."""
        if album["video"]:
            links = entry.get("links", {})
            links["VIDEO_LINK"] = album["video"]
            entry["links"] = links

    # ── Discogs ───────────────────────────────────────────────────────────

    def _discogs(self, album: Dict[str, Any], entry: Dict[str, Any]) -> bool:
        switch = self.settings.discogs
        if not switch.enabled:
            return False

        has_data = isinstance(entry.get("discogs"), dict) and not entry["discogs"].get("not_found", False)
        if switch.full:
            needed = True
        elif not switch.missing_only or has_data:
            needed = False
        else:
            needed = "discogs" not in entry or self._retry_due(entry, "discogs", False)
        if not needed:
            return False

        release_id = album["discogs_release_id"]
        if not release_id:
            log.info("Keine Discogs Release ID für %s gefunden. Bitte manuell hinzufügen.", album["log_key"])
            return False

        log.info("Suche Discogs-Daten für ID %s: %s", release_id, album["log_key"])
        entry["discogs"] = discogs.fetch_release(release_id) or {"not_found": True}
        self._record(entry, "discogs", not entry["discogs"].get("not_found"))
        return True

    # ── MusicBrainz + Wikipedia ───────────────────────────────────────────

    def _musicbrainz(self, album: Dict[str, Any], entry: Dict[str, Any], on_year_page: bool) -> bool:
        switch = self.settings.musicbrainz
        if not switch.enabled:
            return False

        existing = entry.get("musicbrainz")
        if not on_year_page:
            needed = False
        elif switch.full or "musicbrainz" not in entry:
            needed = True
        elif not isinstance(existing, dict) or existing.get("not_found"):
            needed = self._retry_due(entry, "musicbrainz", False)
        else:
            needed = False

        if needed:
            log.info("Suche MusicBrainz-Daten für: %s", album["log_key"])
            discogs_entry = entry.get("discogs")
            barcodes = discogs_entry.get("barcodes", []) if isinstance(discogs_entry, dict) else []
            release_group = musicbrainz.find_release_group(album["artist"], album["title"], barcodes=barcodes)
            entry["musicbrainz"] = release_group or {"not_found": True}
            entry["wikipedia"] = wikidata.wikipedia_url(musicbrainz.wikidata_url(entry["musicbrainz"]))
            self._record(entry, "musicbrainz", bool(release_group))
            return True

        if "wikipedia" not in entry:
            mb_data = entry.get("musicbrainz", {})
            entry["wikipedia"] = wikidata.wikipedia_url(musicbrainz.wikidata_url(mb_data))
            return True

        return False
