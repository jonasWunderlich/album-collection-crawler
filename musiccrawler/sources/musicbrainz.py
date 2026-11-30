"""
MusicBrainz (https://musicbrainz.org/doc/MusicBrainz_API).

Sucht die Release-Group eines Albums, bevorzugt über Barcodes aus den
Discogs-Daten, sonst über Künstler- und Albumname.
"""

import logging
import urllib.parse
from typing import Any, Dict, List, Optional

from .http import RetryPolicy, fetch_json

log = logging.getLogger(__name__)

API = "https://musicbrainz.org/ws/2"

# Was bei der Detailabfrage einer Release-Group mitgeladen wird
RELEASE_GROUP_INCLUDES = "url-rels+ratings+genres+annotation+artist-credits"

RETRY = RetryPolicy(
    attempts=4,
    retry_status=lambda status: status in (429, 502, 503),
    status_wait=lambda status, attempt: 2**attempt + 1,  # 2s, 3s, 5s
    error_wait=2,
)


def _get(url: str) -> Dict[str, Any]:
    return fetch_json(url, retry=RETRY) or {}


def fetch_release_group(group_id: str) -> Dict[str, Any]:
    """Lädt die Details einer Release-Group inkl. URL-Relationen, Ratings und Genres."""
    return _get(f"{API}/release-group/{group_id}?fmt=json&inc={RELEASE_GROUP_INCLUDES}")


def _search_by_barcode(barcode: str) -> Optional[Dict[str, Any]]:
    query = urllib.parse.quote(f'barcode:"{barcode}"')
    releases = _get(f"{API}/release/?query={query}&limit=3&fmt=json").get("releases", [])
    for release in releases:
        group_id = (release.get("release-group") or {}).get("id")
        if group_id:
            log.info(" -> MusicBrainz: Treffer via Barcode %s (%s)", barcode, release.get("title", ""))
            result = fetch_release_group(group_id)
            if result:
                return result
    return None


def _search_by_name(artist: str, album: str) -> Dict[str, Any]:
    safe_artist = artist.replace('"', '\\"')
    safe_album = album.replace('"', '\\"')
    query = urllib.parse.quote(f'artist:"{safe_artist}" AND releasegroup:"{safe_album}"')
    groups = _get(f"{API}/release-group/?query={query}&limit=1&fmt=json").get("release-groups", [])
    if groups and groups[0].get("id"):
        return fetch_release_group(groups[0]["id"])
    return {}


def find_release_group(artist: str, album: str, barcodes: Optional[List[str]] = None) -> Dict[str, Any]:
    """
    Findet die Release-Group eines Albums.

    1. über jeden Barcode (genauester Weg)
    2. sonst über Künstler und Albumtitel
    Gibt {} zurück, wenn nichts gefunden wurde.
    """
    for raw_barcode in barcodes or []:
        barcode = str(raw_barcode).strip().replace(" ", "").replace("-", "")
        if not barcode:
            continue
        try:
            result = _search_by_barcode(barcode)
            if result:
                return result
        except Exception as exc:
            log.warning("MusicBrainz-Suche per Barcode %s fehlgeschlagen für %s - %s: %s", barcode, artist, album, exc)

    try:
        return _search_by_name(artist, album)
    except Exception as exc:
        log.warning("MusicBrainz-Suche fehlgeschlagen für %s - %s: %s", artist, album, exc)
        return {}


def search_release_ids(artist: str, album: str, limit: int = 3) -> List[str]:
    """MBIDs passender Releases (für die Cover-Suche im Cover Art Archive)."""
    query = urllib.parse.quote(f'artist:"{artist}" AND release:"{album}"')
    try:
        releases = fetch_json(f"{API}/release/?query={query}&limit={limit}&fmt=json").get("releases", [])
    except Exception as exc:
        log.debug("MusicBrainz-Release-Suche fehlgeschlagen: %s", exc)
        return []
    return [r["id"] for r in releases if r.get("id")]


def wikidata_url(release_group: Dict[str, Any]) -> str:
    """Die Wikidata-URL aus den URL-Relationen einer Release-Group ('' wenn keine)."""
    for rel in (release_group or {}).get("relations", []):
        if rel.get("type") == "wikidata":
            url = rel.get("url", {}).get("resource", "")
            if "wikidata.org" in url:
                return url
    return ""
