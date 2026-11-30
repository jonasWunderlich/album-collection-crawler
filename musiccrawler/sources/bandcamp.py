"""
Bandcamp.

- find_links(): sucht Album- und Künstler-/Label-Seite über die öffentliche Suche
- fetch_cover(): lädt das Cover in hoher Auflösung von einer Albumseite
"""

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
