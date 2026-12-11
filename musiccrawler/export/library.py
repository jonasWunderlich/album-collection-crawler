"""
library.json für die App: versteckte Alben raus, Cover-Pfad und Links aus den Logs dazu.

    {
        ... (Original-Attribute)
        "urlCover": "cover/1979/germs--gi.webp",
        "urlWikipedia": "https://en.wikipedia.org/wiki/GI_(album)",
        "urlArtist": "https://feedingtuberecords.bandcamp.com",
        "urlAlbum": "https://feedingtuberecords.bandcamp.com/track/germs-gi",
        "urlVideo": "https://youtu.be/...",
        "firstReleaseDate": "1979-10",
        "releaseDate": "1979-10",                         genaueste Angabe, die zum releaseYear passt
        "releaseDateSource": "musicbrainz",              musicbrainz, discogs oder releaseYear
        "urlTexts": "album-texts/1979/g/germs--gi.json"     (nur wenn es Album-Texte gibt)
    }
"""

import json
import logging
import re
from pathlib import Path
from typing import Any, Dict, List

from ..core.naming import generate_cover_url, get_cover_stem

log = logging.getLogger(__name__)


def normalize_string(val: Any) -> str:
    if not val:
        return ""
    if isinstance(val, list):
        val = "; ".join([str(item) for item in val if item])
    return re.sub(r"[^a-z0-9]", "", str(val).lower())


def make_match_key(artist: Any, album: Any) -> str:
    return f"{normalize_string(artist)}___{normalize_string(album)}"


def load_crawled_year_data(folder: Path) -> Dict[str, Dict[str, Any]]:
    """Alle Log-Einträge aus log/<jahr>.json, über einen unscharfen Schlüssel aus Künstler und Titel."""
    lookup: Dict[str, Dict[str, Any]] = {}
    if not folder.exists():
        log.info("Hinweis: Ordner '%s' nicht gefunden. Anreicherung übersprungen.", folder)
        return lookup

    for path in sorted(folder.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            log.error("Fehler beim Lesen von %s: %s", path.name, exc)
            continue
        if not isinstance(data, dict):
            continue
        for raw_key, item in data.items():
            if " - " in raw_key:
                artist, album = raw_key.split(" - ", 1)
                lookup[make_match_key(artist, album)] = item
    return lookup


def enrich_album(album_item: Dict[str, Any], crawl_info: Dict[str, Any]) -> None:
    """Übernimmt Links und Erstveröffentlichung aus dem Log-Eintrag (vorhandene Werte bleiben)."""
    if not crawl_info:
        return

    links = crawl_info.get("links", {})
    mb_info = crawl_info.get("musicbrainz", {})

    url_wikipedia = crawl_info.get("wikipedia")
    if url_wikipedia and not album_item.get("urlWikipedia"):
        album_item["urlWikipedia"] = url_wikipedia

    url_artist = links.get("ARTIST_LINK")
    if url_artist and not album_item.get("urlArtist"):
        album_item["urlArtist"] = url_artist

    url_album = links.get("ALBUM_LINK")
    if url_album and not album_item.get("urlAlbum") and url_album != "not_found":
        album_item["urlAlbum"] = url_album

    link_video = links.get("VIDEO_LINK")
    tag_video = album_item.get("video")
    if tag_video:
        album_item["urlVideo"] = tag_video
    if link_video and not tag_video:
        album_item["urlVideo"] = link_video

    if "first_release_date" in album_item:  # alter Name aus früheren Exporten
        legacy = album_item.pop("first_release_date")
        if legacy and not album_item.get("firstReleaseDate"):
            album_item["firstReleaseDate"] = legacy
    mb_release_date = mb_info.get("first-release-date")
    if mb_release_date and not album_item.get("firstReleaseDate"):
        album_item["firstReleaseDate"] = mb_release_date


def _clean_date(value: Any) -> str:
    """'1979-10-00' -> '1979-10', '1979-00-00' -> '1979', sonst '' wenn kein Datum."""
    parts = str(value or "").strip().split("-")
    if not parts[0].isdigit() or len(parts[0]) != 4 or parts[0] == "0000":
        return ""
    kept = [parts[0]]
    for part in parts[1:3]:
        if not part.isdigit() or int(part) == 0:
            break
        kept.append(part.zfill(2))
    return "-".join(kept)


def _earlier(a: str, b: str) -> bool:
    """Liegt a vor b? Verglichen wird nur, was beide angeben: '1979-03' vor '1979-10-23', '1979-10' nicht vor '1979-10-23'."""
    length = min(len(a), len(b))
    return a[:length] < b[:length]


def release_date(album_item: Dict[str, Any], crawl_info: Dict[str, Any]) -> Dict[str, str]:
    """
    Das genaueste Veröffentlichungsdatum, das zum releaseYear des Albums passt:
    MusicBrainz first-release-date (Erstveröffentlichung) oder Discogs released (diese Pressung).
    Eine Discogs-Wiederveröffentlichung aus einem anderen Jahr zählt also nicht.
    Ohne passendes Datum bleibt das releaseYear.
    Liegt das Ergebnis nach der Erstveröffentlichung (firstReleaseDate), gilt die Erstveröffentlichung.
    """
    year = str(album_item.get("releaseYear") or album_item.get("year") or "").strip()
    candidates = [
        ("musicbrainz", _clean_date(album_item.get("firstReleaseDate") or (crawl_info.get("musicbrainz") or {}).get("first-release-date"))),
        ("discogs", _clean_date(((crawl_info.get("discogs") or {}).get("raw_data") or {}).get("released"))),
    ]
    matching = [(source, date) for source, date in candidates if date and (not year or date[:4] == year)]
    if matching:
        source, date = max(matching, key=lambda c: len(c[1]))  # bei Gleichstand gewinnt MusicBrainz (zuerst)
    elif year.isdigit() and year != "0000":
        source, date = "releaseYear", year
    else:
        source, date = "", ""

    # Das Datum darf nie nach der Erstveröffentlichung liegen: dann gilt firstReleaseDate
    first = candidates[0][1]
    if first and (not date or _earlier(first, date)):
        source, date = "musicbrainz", first
    return {"releaseDate": date, "releaseDateSource": source} if date else {}


def years_and_decades(albums: List[Dict[str, Any]]) -> Dict[str, List[int]]:
    years = set()
    for item in albums:
        try:
            years.add(int(item.get("releaseYear") or item.get("year")))
        except (ValueError, TypeError):
            continue
    return {"releaseYears": sorted(years), "decades": sorted({(year // 10) * 10 for year in years})}


def visible_albums(library: Any) -> List[Dict[str, Any]]:
    """Alle Alben ohne hidden: true."""
    raw = library if isinstance(library, list) else library.get("albums", [])
    return [item for item in raw if item.get("hidden") is not True]


def enrich_library(albums: List[Dict[str, Any]], crawl_lookup: Dict[str, Dict[str, Any]], cover_base_dir: str) -> Dict[str, int]:
    """Ergänzt urlCover und die Links aus den Logs. Gibt Zähler für die Ausgabe zurück."""
    counts = {"covers": 0, "enriched": 0}
    for item in albums:
        artist = item.get("albumArtist") or item.get("artist")
        album_title = item.get("title") or item.get("album")
        release_year = item.get("releaseYear") or item.get("year")

        if not item.get("urlCover"):
            url = generate_cover_url(release_year, artist, album_title, base_dir=cover_base_dir)
            if url:
                item["urlCover"] = url
                counts["covers"] += 1

        crawl_info: Dict[str, Any] = {}
        if artist and album_title:
            match_key = make_match_key(artist, album_title)
            if match_key in crawl_lookup:
                crawl_info = crawl_lookup[match_key]
                enrich_album(item, crawl_info)
                counts["enriched"] += 1
        if not item.get("releaseDate"):
            item.update(release_date(item, crawl_info))
    return counts


def album_key(album_item: Dict[str, Any]) -> str:
    """Eindeutige Adresse eines Albums: '<releaseYear>/<cover-stem>', wie der Cover-Pfad ('1979/germs--gi')."""
    artist = album_item.get("albumArtist") or album_item.get("artist")
    title = album_item.get("title") or album_item.get("album")
    year = str(album_item.get("releaseYear") or album_item.get("year") or "").strip() or "0000"
    return f"{year}/{get_cover_stem(artist, title)}"
