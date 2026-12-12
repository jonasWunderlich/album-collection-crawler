"""
Bandcamp.

- find_links(): sucht Album- und Künstler-/Label-Seite über die öffentliche Suche
- fetch_cover(): lädt das Cover in hoher Auflösung von einer Albumseite
- fetch_album_details(): Beschreibung, Credits, Tags, Tracks und ID einer Albumseite
- fetch_item_ids(): nur die Bandcamp-ID (album_id bzw. track_id) einer Album- oder Track-Seite
- fetch_band_details(): Bio, Ort und Bild einer Künstler- oder Label-Seite
"""

import html as html_lib
import json
import logging
import re
import urllib.parse
from typing import Dict, Optional

from .http import fetch, fetch_bytes_or_none

log = logging.getLogger(__name__)

SEARCH_API = "https://bandcamp.com/api/bcsearch_public_api/1/autocomplete_elastic"


def _empty_links() -> Dict[str, str]:
    return {"ARTIST_LINK": "", "ALBUM_LINK": "", "VIDEO_LINK": ""}


def _search(artist: str, album: str) -> Dict[str, str]:
    payload = json.dumps(
        {"search_text": f"{artist} {album}", "search_filter": "a", "full_page": False, "fan_id": None}
    ).encode("utf-8")
    headers = {"Content-Type": "application/json", "User-Agent": "Mozilla/5.0"}

    links = _empty_links()
    try:
        results = fetch(SEARCH_API, data=payload, headers=headers, method="POST", timeout=10).json()
        results = results.get("auto", {}).get("results", [])
    except Exception as exc:
        log.warning("Bandcamp-Suche fehlgeschlagen für %s - %s: %s", artist, album, exc)
        return links

    if not results:
        return links

    first = results[0]
    album_url = first.get("item_url_path", "").split("?")[0]
    if album_url.startswith("http"):
        links["ALBUM_LINK"] = album_url
        # Die Künstler-Seite ist die Subdomain der Albumseite (oft die Label-Seite)
        links["ARTIST_LINK"] = f"https://{urllib.parse.urlparse(album_url).netloc}"
    else:
        artist_url = first.get("item_url_root", "").split("?")[0]
        if artist_url.startswith("http"):
            links["ARTIST_LINK"] = artist_url
    return links


def find_links(artist: str, album: str) -> Dict[str, str]:
    """
    Sucht Bandcamp-Links für ein Album.
    Bei mehreren Künstlern ("A, B") wird ohne Treffer noch mit dem ersten Künstler gesucht.
    """
    links = _search(artist, album)
    if not links["ALBUM_LINK"] and not links["ARTIST_LINK"] and "," in artist:
        first_artist = artist.split(",")[0].strip()
        log.info("  → Kein Treffer für '%s'. Versuche Fallback: '%s'", artist, first_artist)
        links = _search(first_artist, album)
    return links


def fetch_cover(album_link: str) -> Optional[bytes]:
    """Lädt das Cover (1200x1200) von einer Bandcamp-Albumseite."""
    if not album_link or not album_link.startswith("http"):
        return None

    page = fetch_bytes_or_none(album_link)
    if not page:
        return None
    html = page.decode("utf-8", errors="ignore")

    match = re.search(r'<a class="popupImage" href="([^"]+)"', html) or re.search(
        r'<meta property="og:image" content="([^"]+)"', html
    )
    if not match:
        return None

    image_url = re.sub(r"_\d+\.jpg$", "_10.jpg", match.group(1))  # _10 = höchste Auflösung
    cover = fetch_bytes_or_none(image_url)
    return cover if cover and len(cover) > 5000 else None


def _ld_json(html: str) -> Dict:
    """Liest die strukturierten Daten (schema.org MusicAlbum/MusicRecording) einer Bandcamp-Seite."""
    match = re.search(r'<script type="application/ld\+json"[^>]*>(.*?)</script>', html, re.DOTALL)
    if not match:
        return {}
    try:
        return json.loads(match.group(1))
    except ValueError:
        return {}


def _iso_duration_to_seconds(value: str) -> Optional[int]:
    """'P00H03M21S' -> 201"""
    match = re.match(r"P(?:(\d+)H)?(?:(\d+)M)?(?:(\d+(?:\.\d+)?)S)?", value or "")
    if not match or not any(match.groups()):
        return None
    hours, minutes, seconds = (float(g or 0) for g in match.groups())
    return int(hours * 3600 + minutes * 60 + seconds)


def _track(item: Dict) -> Dict:
    recording = item.get("item", item)
    lyrics = ((recording.get("recordingOf") or {}).get("lyrics") or {}).get("text", "")
    return {
        "position": item.get("position"),
        "title": recording.get("name", ""),
        "duration": _iso_duration_to_seconds(recording.get("duration", "")),
        "lyrics": lyrics.strip(),
    }


def parse_item_ids(html: str) -> Dict[str, int]:
    """
    Bandcamp-ID einer Album- oder Track-Seite, z. B. für den Embedded Player:
    {"album_id": 2497221679} bzw. {"track_id": 123} bei einer Track-Seite; {} wenn keine ID zu finden ist.

    Quelle: <meta name="bc-page-properties"> (item_type "a"/"t", item_id),
    sonst die Player-URL in og:video (".../EmbeddedPlayer/v=2/album=2497221679/...").
    """
    props = _first(r'<meta\s+name="bc-page-properties"\s+content="([^"]*)"', html)
    if props:
        try:
            data = json.loads(html_lib.unescape(props))
        except ValueError:
            data = {}
        key = {"a": "album_id", "t": "track_id"}.get(str(data.get("item_type", "")))
        item_id = data.get("item_id")
        if key and str(item_id).isdigit():
            return {key: int(item_id)}

    video = _first(r'<meta\s+property="og:video(?::secure_url)?"\s+content="([^"]*)"', html)
    match = re.search(r"/(album|track)=(\d+)", video)
    if match:
        return {f"{match.group(1)}_id": int(match.group(2))}
    return {}


def parse_album_page(html: str, url: str = "") -> Dict:
    """
    Zieht Beschreibung, Credits, Tags, Erscheinungsdatum und Tracks (inkl. Lyrics,
    falls auf Bandcamp hinterlegt) aus einer Bandcamp-Album- oder Track-Seite.
    """
    data = _ld_json(html)
    if not data:
        return {}

    tracks_data = (data.get("track") or {}).get("itemListElement") or []
    if data.get("@type") == "MusicRecording":  # Einzel-Track-Seite
        tracks_data = [{"position": 1, "item": data}]

    publisher = data.get("publisher") or {}
    return {
        "url": url or data.get("@id", ""),
        "title": data.get("name", ""),
        "artist": (data.get("byArtist") or {}).get("name", ""),
        "publisher": publisher.get("name", "") if isinstance(publisher, dict) else "",
        "about": (data.get("description") or "").strip(),
        "credits": (data.get("creditText") or "").strip(),
        "tags": data.get("keywords") or [],
        "release_date": data.get("datePublished", ""),
        "image": data.get("image", "") if isinstance(data.get("image"), str) else "",
        "tracks": [_track(t) for t in tracks_data],
        **parse_item_ids(html),
    }


def fetch_album_details(album_link: str) -> Optional[Dict]:
    """
    Lädt eine Bandcamp-Albumseite und gibt parse_album_page() zurück.
    None, wenn die Seite nicht geladen werden konnte oder keine Daten enthält.
    """
    if not album_link or not album_link.startswith("http"):
        return None
    page = fetch(album_link, timeout=15).body.decode("utf-8", errors="ignore")
    return parse_album_page(page, album_link) or None


def fetch_item_ids(album_link: str) -> Optional[Dict[str, int]]:
    """Lädt eine Bandcamp-Album- oder Track-Seite und gibt parse_item_ids() zurück (None ohne gültigen Link)."""
    if not album_link or not album_link.startswith("http"):
        return None
    page = fetch(album_link, timeout=15).body.decode("utf-8", errors="ignore")
    return parse_item_ids(page)


# ── Künstler- und Label-Seiten ────────────────────────────────────────────


def _first(pattern: str, page: str) -> str:
    match = re.search(pattern, page, re.DOTALL)
    return match.group(1) if match else ""


def _text(fragment: str) -> str:
    fragment = re.sub(r'<span class="peekaboo-link".*$', "", fragment, flags=re.DOTALL)  # "... more"-Link am Ende
    fragment = re.sub(r"<br\s*/?>", "\n", fragment)
    return html_lib.unescape(re.sub(r"<[^>]+>", "", fragment)).strip()


def parse_band_page(page: str, url: str = "") -> Dict:
    """
    Liest die Seitenleiste einer Bandcamp-Künstler- oder Label-Seite:
    {url, name, location, bio, image}
    """
    image = _first(r'<a class="popupImage" href="([^"]+)"', _first(r'<div class="artists-bio-pic">(.*?)</div>', page))
    image = image or _first(r'<img class="band-photo" src="([^"]+)"', page)
    return {
        "url": url,
        "name": _text(_first(r'<p id="band-name-location"[^>]*>\s*<span class="title">(.*?)</span>', page)),
        "location": _text(_first(r'<span class="location[^"]*">(.*?)</span>', page)),
        "bio": _text(_first(r'<p id="bio-text"[^>]*>(.*?)</p>', page)),
        "image": image,
    }


def fetch_band_details(band_url: str) -> Optional[Dict]:
    """Lädt eine Bandcamp-Künstler- oder Label-Seite. None, wenn sie nicht erreichbar ist."""
    try:
        page = fetch(band_url, headers={"User-Agent": "Mozilla/5.0"}, timeout=12).body.decode("utf-8", errors="ignore")
    except Exception as exc:
        log.info("Bandcamp-Seite %s nicht lesbar: %s", band_url, exc)
        return None
    return parse_band_page(page, band_url)
