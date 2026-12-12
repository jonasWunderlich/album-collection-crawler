"""
Album-Texte: Wikipedia-Artikel, Bandcamp-Details, Lyrics und Kritiken.

Läuft innerhalb der Phase "Alben anreichern" nach den Link-Schritten
(enrich/album.py) und nutzt deren Ergebnisse, statt neu zu suchen:

    wikipedia  Artikel in allen gewünschten Sprachen; Sprachen über die Wikidata-ID aus MusicBrainz
    bandcamp   Beschreibung, Credits, Tags, Tracks (inkl. Lyrics) und ID von der bekannten ALBUM_LINK-Seite
    bandcampId nur die Bandcamp-ID (album_id/track_id, für den Embedded Player) für Alben, deren
               Bandcamp-Details schon vor dieser ID gespeichert wurden; lädt die Seite nur, wenn die ID fehlt,
               und ändert sonst nichts an den gespeicherten Texten
    lyrics     pro Track: zuerst Bandcamp, sonst LRCLIB; Tracks aus den Discogs-Rohdaten
    reviews    Texte hinter den Review-Links aus MusicBrainz + Abschnitt "Reception" aus Wikipedia

Die Texte landen in album_texts/... (core/album_texts.py). Im Log-Eintrag steht
unter "texts.<schritt>" nur der Status: found, not_found oder error, mit Datum.
"not_found" wird nach retryAfterDays (config.json, Standard 45) erneut versucht, "error" beim nächsten Lauf.
"""

import logging
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional

from ..core.album_texts import load_texts, save_texts
from ..sources import bandcamp, lrclib, musicbrainz, reviews, wikidata, wikipedia
from .step_status import StepSwitch, error_status, is_due, is_not_found_error, result_status, retry_after_days, status_map

log = logging.getLogger(__name__)

STEPS = ("wikipedia", "bandcamp", "bandcampId", "lyrics", "reviews")

BANDCAMP_ID_KEYS = ("album_id", "track_id")

# Wikipedia-Abschnitte, die als Kritik-Zusammenfassung übernommen werden
RECEPTION_SECTIONS = ("Critical reception", "Reception", "Rezeption", "Kritik", "Critical response")


@dataclass(frozen=True)
class AlbumTextSettings:
    steps: Dict[str, StepSwitch]
    languages: tuple = ("en", "de")
    max_tracks: int = 40

    @classmethod
    def from_config(cls, config: Dict[str, Any], crawlers_enabled: bool = True) -> "AlbumTextSettings":
        cfg = config.get("albumTexts", {})
        return cls(
            steps={
                name: StepSwitch.from_config(cfg.get(name, {}), crawlers_enabled and cfg.get("enabled", True), retry_after_days(config))
                for name in STEPS
            },
            languages=tuple(cfg.get("languages", ("en", "de"))),
            max_tracks=cfg.get("max_tracks", 40),
        )

    @property
    def any_enabled(self) -> bool:
        return any(step.enabled for step in self.steps.values())


def _parse_duration(value: str) -> Optional[int]:
    """'3:21' oder '1:02:03' -> Sekunden."""
    parts = (value or "").strip().split(":")
    if not all(p.isdigit() for p in parts) or len(parts) not in (2, 3):
        return None
    seconds = 0
    for part in parts:
        seconds = seconds * 60 + int(part)
    return seconds or None


def _normalize_title(title: str) -> str:
    return "".join(c for c in title.lower() if c.isalnum())


class AlbumTextEnricher:
    """Führt die Text-Schritte für ein Album aus."""

    def __init__(self, settings: AlbumTextSettings):
        self.settings = settings
        self._steps: Dict[str, Callable[[Dict, Dict, Dict], bool]] = {
            "wikipedia": self._wikipedia,
            "bandcamp": self._bandcamp,
            "bandcampId": self._bandcamp_id,
            "lyrics": self._lyrics,
            "reviews": self._reviews,
        }

    # ── Ablauf ────────────────────────────────────────────────────────────

    def _needed(self, name: str, entry: Dict[str, Any]) -> bool:
        texts = entry.get("texts")
        return is_due(self.settings.steps[name], texts.get(name) if isinstance(texts, dict) else None)

    def enrich(self, album: Dict[str, Any], entry: Dict[str, Any]) -> bool:
        """Führt alle fälligen Schritte aus. True, wenn sich der Log-Eintrag geändert hat."""
        due = [name for name in STEPS if self._needed(name, entry)]
        if not due:
            return False

        texts = load_texts(album)
        status: Dict[str, Any] = {}
        for name in due:
            try:
                found = self._steps[name](album, entry, texts)
            except Exception as exc:
                if is_not_found_error(exc):
                    log.debug("  – %s für %s nicht gefunden: %s", name, album["log_key"], exc)
                    status[name] = result_status(False)
                    continue
                log.warning("  ✗ %s für %s fehlgeschlagen: %s", name, album["log_key"], exc)
                status[name] = error_status(exc)
                continue
            if found is not None:  # None = keine Grundlage (z. B. noch kein Bandcamp-Link), später erneut
                status[name] = result_status(found)

        if not status:
            return False
        if any(s["status"] != "error" for s in status.values()):
            save_texts(album, texts)
        status_map(entry, "texts").update(status)
        return True

    # ── Wikipedia ─────────────────────────────────────────────────────────

    def _wikipedia(self, album, entry, texts) -> Optional[bool]:
        urls: Dict[str, str] = {}
        wikidata_url = musicbrainz.wikidata_url(entry.get("musicbrainz") or {})
        if wikidata_url:
            urls = wikidata.wikipedia_urls(wikidata_url, self.settings.languages)
        known = wikipedia.parse_url(entry.get("wikipedia") or "")
        if known and known[0] not in urls:
            urls[known[0]] = entry["wikipedia"]
        if not urls:
            return None if "musicbrainz" not in entry else False

        articles = []
        for url in urls.values():
            lang_title = wikipedia.parse_url(url)
            article = wikipedia.fetch_article(*lang_title) if lang_title else None
            if article:
                articles.append(article)
        log.info("  → Wikipedia: %d Artikel für %s", len(articles), album["log_key"])
        texts["wikipedia"] = articles
        return bool(articles)

    # ── Bandcamp ──────────────────────────────────────────────────────────

    def _bandcamp(self, album, entry, texts) -> Optional[bool]:
        link = (entry.get("links", {}).get("ALBUM_LINK") or "").strip()
        if not link.startswith("http"):
            return None
        details = bandcamp.fetch_album_details(link)
        if not details:
            return False
        log.info("  → Bandcamp-Details für %s", album["log_key"])
        texts["bandcamp"] = details
        return bool(details.get("about") or details.get("credits") or details.get("tracks"))

    def _bandcamp_id(self, album, entry, texts) -> Optional[bool]:
        link = (entry.get("links", {}).get("ALBUM_LINK") or "").strip()
        if not link.startswith("http"):
            return None
        details = texts.get("bandcamp") if isinstance(texts.get("bandcamp"), dict) else {}
        if any(details.get(k) for k in BANDCAMP_ID_KEYS):
            return True  # schon beim Schritt "bandcamp" mitgelesen, keine zweite Abfrage
        ids = bandcamp.fetch_item_ids(link)
        if not ids:
            return False
        log.info("  → Bandcamp-ID für %s: %s", album["log_key"], ids)
        texts["bandcamp"] = {**details, **ids}
        return True

    # ── Lyrics ────────────────────────────────────────────────────────────

    def _tracklist(self, entry, texts) -> List[Dict[str, Any]]:
        """Tracks aus den Discogs-Rohdaten, sonst von Bandcamp."""
        raw = (entry.get("discogs") or {}).get("raw_data") or {}
        tracks = []
        for track in raw.get("tracklist", []):
            for item in track.get("sub_tracks", [track]) if track.get("type_") == "index" else [track]:
                if item.get("type_", "track") == "track" and item.get("title"):
                    tracks.append(
                        {
                            "position": item.get("position", ""),
                            "title": item["title"],
                            "duration": _parse_duration(item.get("duration", "")),
                            "artists": [a.get("name", "") for a in item.get("artists", [])],
                        }
                    )
        if tracks:
            return tracks
        return [
            {"position": str(t.get("position") or ""), "title": t["title"], "duration": t.get("duration"), "artists": []}
            for t in (texts.get("bandcamp") or {}).get("tracks", [])
            if t.get("title")
        ]

    def _lyrics(self, album, entry, texts) -> Optional[bool]:
        tracks = self._tracklist(entry, texts)[: self.settings.max_tracks]
        if not tracks:
            return False
        bandcamp_lyrics = {
            _normalize_title(t["title"]): t["lyrics"] for t in (texts.get("bandcamp") or {}).get("tracks", []) if t.get("lyrics")
        }
        album_artist = album["albumArtist"][0] if album["albumArtist"] else album["artist"]

        result = []
        for track in tracks:
            lyrics = None
            if _normalize_title(track["title"]) in bandcamp_lyrics:
                lyrics = {"plain": bandcamp_lyrics[_normalize_title(track["title"])], "synced": "", "instrumental": False, "source": "Bandcamp", "url": ""}
            else:
                artist = ", ".join(filter(None, track["artists"])) or album_artist
                lyrics = lrclib.fetch_lyrics(artist, track["title"], album["title"], track["duration"])
            result.append({"position": track["position"], "title": track["title"], "duration": track["duration"], **(lyrics or {})})

        found = sum(1 for t in result if t.get("plain") or t.get("instrumental"))
        log.info("  → Lyrics: %d/%d Tracks für %s", found, len(result), album["log_key"])
        links = [
            rel["url"]["resource"]
            for rel in (entry.get("musicbrainz") or {}).get("relations", [])
            if rel.get("type") == "lyrics" and (rel.get("url") or {}).get("resource")
        ]
        texts["lyrics"] = {"tracks": result, "links": links}
        return found > 0

    # ── Kritiken ──────────────────────────────────────────────────────────

    def _reviews(self, album, entry, texts) -> Optional[bool]:
        collected = []
        for url in reviews.review_links(entry.get("musicbrainz") or {}):
            try:
                review = reviews.fetch_review(url)
            except Exception as exc:
                log.info("  ✗ Kritik %s nicht lesbar: %s", url, exc)
                continue
            if review:
                collected.append(review)

        for article in texts.get("wikipedia") or []:
            sections = wikipedia.split_sections(article.get("text", ""))
            for name in RECEPTION_SECTIONS:
                if sections.get(name):
                    collected.append(
                        {"source": f"{article['lang']}.wikipedia.org", "url": article["url"], "title": name, "author": "", "date": "",
                         "rating": "", "rating_max": "", "text": sections[name], "license": article.get("license", "")}
                    )
                    break

        log.info("  → Kritiken: %d für %s", len(collected), album["log_key"])
        texts["reviews"] = collected
        return bool(collected)
