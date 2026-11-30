"""
Album-Anreicherung.

Ergänzt den Log-Eintrag eines Albums (log/<jahr>.json) um Daten aus externen
Quellen. Jeder Schritt ist eine eigene Methode mit derselben Form:

    1. prüfen, ob der Schritt laufen muss (abhängig von config.json -> urlCrawler)
    2. abfragen und das Ergebnis in den Eintrag schreiben
    3. True zurückgeben, wenn sich der Eintrag geändert hat

Schritte in dieser Reihenfolge:
    bandcamp     -> links.ALBUM_LINK / links.ARTIST_LINK
    video        -> links.VIDEO_LINK (aus der library, ohne Abfrage)
    discogs      -> discogs (über discogs_release_id)
    musicbrainz  -> musicbrainz + wikipedia (nur für Alben, die auf einer Jahres-Seite stehen)
    texts        -> Wikipedia-Artikel, Bandcamp-Details, Lyrics, Kritiken (enrich/album_texts.py)
"""

import logging
from dataclasses import dataclass
from typing import Any, Dict, Optional, Set

from ..sources import bandcamp, discogs, musicbrainz, wikidata
from .album_texts import AlbumTextEnricher, AlbumTextSettings

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class SourceSwitch:
    """
    Schalter einer Quelle aus config.json -> urlCrawler.<quelle>.

    enabled:       Quelle überhaupt abfragen
    missing_only:  auch Alben erneut abfragen, bei denen früher nichts gefunden wurde
    full:          alle Alben erneut abfragen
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

    @classmethod
    def from_config(cls, config: Dict[str, Any], crawlers_enabled: bool = True) -> "AlbumCrawlSettings":
        url_crawler = config.get("urlCrawler", {})
        return cls(
            bandcamp=SourceSwitch.from_config(url_crawler.get("bandcamp", {}), crawlers_enabled),
            discogs=SourceSwitch.from_config(url_crawler.get("discogs", {}), crawlers_enabled),
            musicbrainz=SourceSwitch.from_config(url_crawler.get("musicbrainz", {}), crawlers_enabled),
        )


class AlbumEnricher:
    """Reichert Album-Log-Einträge Schritt für Schritt an."""

    def __init__(self, settings: AlbumCrawlSettings, text_settings: Optional[AlbumTextSettings] = None):
        self.settings = settings
        self.texts = AlbumTextEnricher(text_settings) if text_settings and text_settings.any_enabled else None
        self._bandcamp_searched: Set[str] = set()  # pro Lauf nur einmal pro Album suchen

    def enrich(self, album: Dict[str, Any], entry: Dict[str, Any], on_year_page: bool) -> bool:
        """
        Führt alle Schritte für ein Album aus.

        album:         normalisiertes Album aus der library (core.library)
        entry:         sein Log-Eintrag, wird direkt verändert
        on_year_page:  ob das Album auf einer Jahres-Seite steht (nur dann wird MusicBrainz gesucht)
        Gibt True zurück, wenn neue Daten abgefragt wurden und der Eintrag gespeichert werden sollte.
        """
        changed = self._bandcamp(album, entry)
        self._video(album, entry)
        changed = self._discogs(album, entry) or changed
        changed = self._musicbrainz(album, entry, on_year_page) or changed
        if self.texts:
            changed = self.texts.enrich(album, entry) or changed
        return changed

    # ── Bandcamp ──────────────────────────────────────────────────────────

    def _bandcamp(self, album: Dict[str, Any], entry: Dict[str, Any]) -> bool:
        switch = self.settings.bandcamp
        key = album["log_key"]
        if not switch.enabled or key in self._bandcamp_searched:
            return False

        album_link = (entry.get("links", {}).get("ALBUM_LINK") or "").strip()
        has_link = album_link.startswith("http")
        not_found_before = album_link.startswith("not_found")

        if switch.full:
            needed = True
        elif switch.missing_only:
            needed = not has_link or not_found_before
        else:
            needed = not has_link and not not_found_before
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

        has_data = "discogs" in entry and not entry["discogs"].get("not_found", False)
        if not (switch.full or (switch.missing_only and not has_data)):
            return False

        release_id = album["discogs_release_id"]
        if not release_id:
            log.info("Keine Discogs Release ID für %s gefunden. Bitte manuell hinzufügen.", album["log_key"])
            return False

        log.info("Suche Discogs-Daten für ID %s: %s", release_id, album["log_key"])
        entry["discogs"] = discogs.fetch_release(release_id) or {"not_found": True}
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
        else:
            needed = switch.missing_only and (not existing or existing.get("not_found"))

        if needed:
            log.info("Suche MusicBrainz-Daten für: %s", album["log_key"])
            discogs_entry = entry.get("discogs")
            barcodes = discogs_entry.get("barcodes", []) if isinstance(discogs_entry, dict) else []
            release_group = musicbrainz.find_release_group(album["artist"], album["title"], barcodes=barcodes)
            entry["musicbrainz"] = release_group or {"not_found": True}
            entry["wikipedia"] = wikidata.wikipedia_url(musicbrainz.wikidata_url(entry["musicbrainz"]))
            return True

        if "wikipedia" not in entry:
            mb_data = entry.get("musicbrainz", {})
            entry["wikipedia"] = wikidata.wikipedia_url(musicbrainz.wikidata_url(mb_data))
            return True

        return False
