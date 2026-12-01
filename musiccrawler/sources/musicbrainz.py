"""
MusicBrainz (https://musicbrainz.org/doc/MusicBrainz_API).

Sucht die Release-Group eines Albums, bevorzugt über Barcodes aus den
Discogs-Daten, sonst über Künstler- und Albumname.
"""

import logging
import urllib.error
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


# ── Künstler und Labels ───────────────────────────────────────────────────

ENTITY_INCLUDES = {
    "artist": "url-rels+genres+tags+aliases+annotation+ratings",
    "label": "url-rels+genres+tags+aliases+annotation",
}


def fetch_entity(kind: str, mbid: str) -> Dict[str, Any]:
    """Lädt einen Künstler (kind='artist') oder ein Label (kind='label') mit Links, Genres, Aliasen."""
    return _get(f"{API}/{kind}/{mbid}?fmt=json&inc={ENTITY_INCLUDES[kind]}")


def lookup_by_url(resource: str, kind: str) -> Optional[str]:
    """
    MBID des Künstlers/Labels, der mit einer fremden URL verknüpft ist,
    z. B. 'https://www.discogs.com/artist/257157' -> MBID der Germs.
    """
    query = urllib.parse.urlencode({"resource": resource, "inc": f"{kind}-rels", "fmt": "json"})
    try:
        data = _get(f"{API}/url?{query}")
    except urllib.error.HTTPError as err:
        if err.code == 404:
            return None
        raise
    ids = {rel[kind]["id"] for rel in data.get("relations", []) if (rel.get(kind) or {}).get("id")}
    return ids.pop() if len(ids) == 1 else None


def search_exact(kind: str, name: str) -> Optional[str]:
    """
    MBID über den Namen, aber nur, wenn genau ein Treffer exakt so heißt.
    Bei mehreren gleichnamigen Bands lieber nichts als die falsche.
    """
    safe = name.replace('"', '\\"')
    query = urllib.parse.quote(f'{kind}:"{safe}"')
    results = _get(f"{API}/{kind}/?query={query}&limit=10&fmt=json").get(f"{kind}s", [])
    wanted = name.strip().lower()
    exact = [r["id"] for r in results if r.get("score", 0) >= 90 and r.get("name", "").strip().lower() == wanted]
    return exact[0] if len(exact) == 1 else None


def credited_artists(release_group: Dict[str, Any]) -> List[Dict[str, str]]:
    """[{'name': 'Germs', 'id': '<mbid>'}] aus dem artist-credit einer Release-Group."""
    credits = []
    for credit in (release_group or {}).get("artist-credit", []):
        artist = credit.get("artist") or {}
        if artist.get("id"):
            credits.append({"name": credit.get("name") or artist.get("name", ""), "id": artist["id"], "artist_name": artist.get("name", "")})
    return credits


def fetch_release_group_credits(group_id: str) -> List[Dict[str, str]]:
    """Die beteiligten Künstler einer Release-Group (für ältere Log-Einträge ohne artist-credit)."""
    return credited_artists(_get(f"{API}/release-group/{group_id}?fmt=json&inc=artist-credits"))


def url_relations(data: Dict[str, Any]) -> List[Dict[str, str]]:
    """Alle URL-Relationen als [{'type': 'official homepage', 'url': '...'}]."""
    links = []
    for rel in (data or {}).get("relations", []):
        url = (rel.get("url") or {}).get("resource", "")
        if url and not rel.get("ended"):
            links.append({"type": rel.get("type", ""), "url": url})
    return links


# ── Genres ────────────────────────────────────────────────────────────────


def all_genres(page_size: int = 100) -> List[Dict[str, str]]:
    """Alle Genres, die MusicBrainz kennt (rund 2.000): [{'id': mbid, 'name': 'post-punk'}]"""
    genres: List[Dict[str, str]] = []
    offset = 0
    while True:
        data = _get(f"{API}/genre/all?fmt=json&limit={page_size}&offset={offset}")
        page = data.get("genres", [])
        genres += [{"id": g["id"], "name": g.get("name", "")} for g in page if g.get("id")]
        offset += len(page)
        if not page or offset >= int(data.get("genre-count") or 0):
            return genres


# ── Orte ──────────────────────────────────────────────────────────────────

VENUE_TYPES = {"Venue", "Indoor arena", "Stadium", "Club", "Amphitheatre"}


def area_places(area_id: str, page_size: int = 100, max_pages: int = 5) -> List[Dict[str, Any]]:
    """
    Konzertorte einer MusicBrainz-Area (Browse, inkl. geschlossener), nur mit Koordinaten:
    [{'id', 'name', 'type', 'lat', 'lon', 'opened', 'closed', 'ended', 'wikidata'}]
    """
    places: List[Dict[str, Any]] = []
    offset = 0
    for _ in range(max_pages):
        data = _get(f"{API}/place?area={area_id}&inc=url-rels&fmt=json&limit={page_size}&offset={offset}")
        page = data.get("places", [])
        for place in page:
            coords = place.get("coordinates") or {}
            if place.get("type") not in VENUE_TYPES or coords.get("latitude") in (None, ""):
                continue
            span = place.get("life-span") or {}
            wikidata = next((r["url"] for r in url_relations(place) if "wikidata.org" in r.get("url", "")), "")
            places.append({
                "id": place["id"],
                "name": place.get("name", ""),
                "type": place.get("type", ""),
                "lat": round(float(coords["latitude"]), 5),
                "lon": round(float(coords["longitude"]), 5),
                "opened": (span.get("begin") or "")[:4],
                "closed": (span.get("end") or "")[:4],
                "ended": bool(span.get("ended")),
                "wikidata": wikidata.rstrip("/").rsplit("/", 1)[-1] if wikidata else "",
            })
        offset += len(page)
        if not page or offset >= int(data.get("place-count") or 0):
            break
    return places
