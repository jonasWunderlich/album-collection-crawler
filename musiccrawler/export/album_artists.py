"""
albumArtists.json für die App: ein Eintrag pro Künstler aus albumArtist, flach und vollständig.

Fasst zusammen, was die Phase "Künstler & Labels" in entities/albumArtist/ gesammelt hat,
plus das, was library.json selbst über die Alben des Künstlers weiß (Bewertung, Styles):

    {
      "name": "Germs",
      "discogsId": 257157,                 Discogs-Künstler-ID, sonst null
      "type": "Group",                     MusicBrainz: Person, Group, Orchestra, Choir, ...
      "realname": "",                      Discogs, nur bei Personen
      "members": ["Darby Crash", ...],     Discogs (bei Gruppen)
      "memberOf": [],                      Discogs (bei Personen: ihre Bands)
      "country": "US",
      "area": "Los Angeles",               Region/Stadt laut MusicBrainz
      "foundedIn": "Los Angeles",          Gründungs- bzw. Geburtsort
      "city": {"name": "Los Angeles", "key": "Los Angeles, US", "lat": 34.05, "lon": -118.24},
                                           häufigste Stadt seiner Alben (library.json), key wie in cities.json;
                                           lat/lon null, solange die Stadt nicht gecrawlt ist; ohne Stadt null
      "founded": "1977", "dissolved": "1980",   bei Gruppen
      "born": "", "died": "",              bei Personen
      "genres": [...],                     nur die 15 Discogs-Hauptgenres
      "styles": [...],                     Styles der Alben, dazu MusicBrainz-Genres, die als Style in der Sammlung vorkommen
                                           (Schreibweise der Sammlung, core/genre_pool.py)
      "tags": [...],                       Last.fm/MusicBrainz-Tags, dazu MusicBrainz-Genres, die nicht in der Sammlung sind
      "aliases": [...],
      "website": "http://...",
      "bandcamp": "https://germs.bandcamp.com/",
      "links": [{"portal": "discogs", "url": "..."}, ...],
      "about": [{"portal": "wikipedia", "lang": "en", "text": "..."}, ...],
      "image": "entities/albumArtist/g/ge/germs/images/wikipedia-1.webp",
      "myRating": 8.5,                     Durchschnitt der eigenen Album-Bewertungen (1-10)
      "myRatedAlbums": 2,
      "communityRating": 7.6,              Durchschnitt der Community-Bewertungen, auf 1-10 umgerechnet,
      "communityVotes": 412,               gewichtet nach Stimmen; Quellen: Discogs und MusicBrainz der Alben,
                                           MusicBrainz-Bewertung des Künstlers
      "albums": 3
    }

Künstler ohne gesammelte Daten stehen trotzdem drin (Name, Bewertung, Genres/Styles der Alben).
"""

import logging
import re
import urllib.parse
from typing import Any, Dict, Iterable, List, Optional

from ..core.entities import EntityStore
from ..core.genre_pool import GenrePool
from ..core.genres import sort_genres
from .library import make_match_key
from .topic_places import CityPoints, collection_cities, home_city

log = logging.getLogger(__name__)

ENTITY_TYPE = "albumArtist"

# Portalname aus der Domain, wo der zweitletzte Teil nicht passt
PORTALS = {
    "last.fm": "lastfm",
    "lastfm.de": "lastfm",
    "youtu.be": "youtube",
    "music.apple.com": "applemusic",
    "itunes.apple.com": "applemusic",
    "open.spotify.com": "spotify",
    "x.com": "twitter",
}


# Portale, deren Links nie als "website" gelten, auch wenn eine Quelle sie so nennt
KNOWN_PORTALS = {"bandcamp", "facebook", "instagram", "twitter", "youtube", "soundcloud", "myspace", "spotify", "lastfm", "discogs", "wikipedia"}


def _host(url: str) -> Optional[str]:
    """Hostname einer URL, None wenn sie sich nicht parsen lässt (z. B. '[' im Host)."""
    try:
        return urllib.parse.urlsplit(url).netloc.lower().split(":")[0]
    except ValueError:
        return None


def is_valid_url(url: str) -> bool:
    """http(s)-URL mit Host, die urllib parsen kann."""
    return url.startswith("http") and bool(_host(url))


def portal_name(url: str) -> str:
    """'https://en.wikipedia.org/wiki/Germs' -> 'wikipedia', 'https://germs.bandcamp.com' -> 'bandcamp'

    Kaputte URLs ergeben "" statt einer Exception.
    """
    host = _host(url) or ""
    host = host[4:] if host.startswith("www.") else host
    for domain, name in PORTALS.items():
        if host == domain or host.endswith("." + domain):
            return name
    parts = host.split(".")
    return parts[-2] if len(parts) >= 2 else host


def _unique(values: Iterable[str]) -> List[str]:
    seen, result = set(), []
    for value in values:
        value = (value or "").strip()
        if value and value.lower() not in seen:
            seen.add(value.lower())
            result.append(value)
    return result


def _split(value: Any) -> List[str]:
    if isinstance(value, list):
        return [str(v).strip() for v in value if v]
    return [v.strip() for v in str(value or "").split(",") if v.strip()]


def genres_styles_tags(
    albums: List[Dict[str, Any]], source_genres: Iterable[str], tags: Iterable[str], pool: Optional[GenrePool] = None
) -> Dict[str, List[str]]:
    """
    genres, styles und tags eines Künstlers oder Labels. Genres sind nur die 15 Discogs-Hauptgenres.

    Aus den Alben (umsortiert wie in core/genres.py) kommt alles. Genres der Quelle (MusicBrainz) zählen nur,
    wenn es sie in der Sammlung gibt (pool, sonst die übergebenen Alben), und dann in deren Schreibweise
    ("post punk" -> "Post-Punk"). Der Rest ist reiner Text und steht hinten bei den Tags.
    """
    pool = pool if pool is not None else GenrePool.from_albums(albums)
    genres: List[str] = []
    styles: List[str] = []
    for item in albums:
        album_genres, album_styles = sort_genres(item.get("genre"), item.get("style"))
        genres += album_genres
        styles += album_styles
    source_genres_found, source_styles, unverified = pool.sort(source_genres)
    return {
        "genres": _unique(genres + source_genres_found),
        "styles": _unique(styles + source_styles),
        "tags": _unique(list(tags) + unverified),
    }


def _artists(item: Dict[str, Any]) -> List[str]:
    value = item.get("albumArtist") or item.get("artist")
    return _split(value) if isinstance(value, list) else ([str(value).strip()] if value else [])


def _match_key(item: Dict[str, Any]) -> str:
    return make_match_key(item.get("albumArtist") or item.get("artist"), item.get("title") or item.get("album"))


def _links(data: Dict[str, Any]) -> List[Dict[str, str]]:
    """Alle Links: eigene Seiten der Quellen zuerst, dann die gesammelten Links."""
    ids = data.get("ids", {})
    urls: List[str] = []
    if ids.get("musicbrainz"):
        urls.append(f"https://musicbrainz.org/artist/{ids['musicbrainz']}")
    urls += [d.get("url", "") for d in data.get("discogs", [])]
    if ids.get("wikidata"):
        urls.append(f"https://www.wikidata.org/wiki/{ids['wikidata']}")
    urls += list((data.get("wikidata") or {}).get("wikipedia", {}).values())
    urls.append(ids.get("lastfm", ""))
    urls.append(ids.get("bandcamp", ""))
    urls += [link.get("url", "") for link in data.get("links", [])]
    homepages = {link.get("url") for link in data.get("links", []) if link.get("type") in ("official homepage", "website")}
    result = []
    for url in _unique(urls):
        if not url.startswith("http"):
            continue
        if not is_valid_url(url):
            log.warning("Ungültige URL übersprungen: %r", url)
            continue
        portal = portal_name(url)
        result.append({"portal": "website" if url in homepages and portal not in KNOWN_PORTALS else portal, "url": url})
    return result


def _as_id(value: Any) -> Optional[int]:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def _discogs_name(name: str) -> str:
    """Discogs hängt bei Namensgleichheit eine Nummer an: 'Germs (2)' -> 'germs'"""
    return re.sub(r"\s*\(\d+\)$", "", name or "").strip().lower()


def _library_discogs_id(name: str, albums: List[Dict[str, Any]]) -> Optional[int]:
    """discogs_artist_id aus library.json; bei mehreren albumArtists nur, wenn es gleich viele IDs gibt."""
    for item in albums:
        artists = _artists(item)
        ids = _split(item.get("discogs_artist_id"))
        if name in artists and len(ids) == len(artists) and _as_id(ids[artists.index(name)]):
            return _as_id(ids[artists.index(name)])
    return None


def discogs_id(name: str, data: Dict[str, Any], entries: List[Dict[str, Any]], albums: Optional[List[Dict[str, Any]]] = None) -> Optional[int]:
    """
    Discogs-ID des Künstlers, in dieser Reihenfolge:
    library.json (discogs_artist_id), entity.json (ids.discogs), jeder Discogs-Link des Künstlers (/artist/<id>),
    sonst die Discogs-Daten seiner Alben (Künstler mit gleichem Namen).
    """
    found = _library_discogs_id(name, albums or [])
    if found:
        return found
    for value in (data.get("ids") or {}).get("discogs") or []:
        if _as_id(value):
            return _as_id(value)
    for link in _links(data):
        match = re.search(r"discogs\.com/(?:[a-z]{2}/)?artist/(\d+)", link["url"])
        if match:
            return int(match.group(1))
    wanted = _discogs_name(name)
    for entry in entries:
        logged = (entry or {}).get("discogs")
        raw = (logged.get("raw_data") or {}) if isinstance(logged, dict) else {}
        for artist in raw.get("artists") or []:
            if isinstance(artist, dict) and _discogs_name(artist.get("name", "")) == wanted and _as_id(artist.get("id")):
                return _as_id(artist.get("id"))
    return None


def _website(data: Dict[str, Any]) -> str:
    for link in data.get("links", []):
        if link.get("type") == "official homepage":
            return link["url"]
    return (data.get("wikidata") or {}).get("website", "")


def _life_span(mb: Dict[str, Any], wd: Dict[str, Any], is_person: bool) -> Dict[str, str]:
    span = mb.get("life_span") or {}
    begin = span.get("begin") or (wd.get("born") if is_person else wd.get("inception")) or ""
    end = span.get("end") or (wd.get("died") if is_person else wd.get("dissolved")) or ""
    if is_person:
        return {"founded": "", "dissolved": "", "born": begin, "died": end}
    return {"founded": begin, "dissolved": end, "born": "", "died": ""}


def _source_rating(pairs: List[tuple]) -> Optional[Dict[str, Any]]:
    """[(durchschnitt, stimmen), ...] -> nach Stimmen gewichteter Durchschnitt (Maßstab 0-5)."""
    pairs = [(float(avg), int(votes)) for avg, votes in pairs if avg and votes]
    votes = sum(v for _, v in pairs)
    if not votes:
        return None
    return {"average": round(sum(a * v for a, v in pairs) / votes, 2), "votes": votes, "albums": len(pairs)}


def community_ratings(entries: List[Dict[str, Any]], data: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    """Community-Bewertungen aus den Album-Logs (Discogs, MusicBrainz) und vom Künstler selbst (MusicBrainz), Maßstab 0-5."""
    discogs = [(((e.get("discogs") or {}).get("raw_data") or {}).get("community") or {}).get("rating") or {} for e in entries]
    musicbrainz = [(e.get("musicbrainz") or {}).get("rating") or {} for e in entries]
    result = {
        "discogs": _source_rating([(r.get("average"), r.get("count")) for r in discogs]),
        "musicbrainz": _source_rating([(r.get("value"), r.get("votes-count")) for r in musicbrainz]),
    }
    artist = (data.get("musicbrainz") or {}).get("rating")
    if isinstance(artist, dict):  # ältere entity.json haben nur den Wert
        artist = _source_rating([(artist.get("value"), artist.get("votes-count"))])
    elif artist:
        artist = {"average": float(artist), "votes": 1, "albums": 0}
    if artist:
        artist.pop("albums", None)  # Bewertung des Künstlers, nicht seiner Alben
    result["musicbrainzArtist"] = artist
    return {k: v for k, v in result.items() if v}


def build_artist(
    name: str,
    data: Dict[str, Any],
    albums: List[Dict[str, Any]],
    image_base: str = "",
    entries: Optional[List[Dict[str, Any]]] = None,
    cities: Optional[CityPoints] = None,
    pool: Optional[GenrePool] = None,
) -> Dict[str, Any]:
    """
    Ein Eintrag der albumArtists.json aus entity.json (darf leer sein), den Alben des Künstlers
    und deren Log-Einträgen (für die Community-Bewertungen).
    """
    mb = data.get("musicbrainz") or {}
    wd = data.get("wikidata") or {}
    discogs = data.get("discogs") or []
    lastfm = data.get("lastfm") or {}
    artist_type = mb.get("type", "")
    is_person = artist_type == "Person" or (not artist_type and any(d.get("realname") for d in discogs))

    ratings = []
    for item in albums:
        try:
            ratings.append(int(str(item.get("rating")).strip()))
        except (TypeError, ValueError):
            continue
    ratings = [r for r in ratings if r > 0]

    community = community_ratings(entries or [], data)
    community_votes = sum(c["votes"] for c in community.values())
    community_avg = sum(c["average"] * c["votes"] for c in community.values()) / community_votes if community_votes else None

    image = next((img for img in data.get("images", []) if img.get("file")), None)
    return {
        "name": name,
        "discogsId": discogs_id(name, data, entries or [], albums),
        "type": artist_type,
        "disambiguation": mb.get("disambiguation", ""),
        "description": wd.get("description", {}),
        "realname": next((d["realname"] for d in discogs if d.get("realname")), ""),
        "members": _unique(m.get("name", "") for d in discogs for m in d.get("members", [])),
        "memberOf": _unique(g for d in discogs for g in d.get("groups", [])),
        "country": mb.get("country", ""),
        "area": mb.get("area", ""),
        "foundedIn": mb.get("begin_area", ""),
        "city": home_city(albums, cities) if cities else None,
        **_life_span(mb, wd, is_person),
        **genres_styles_tags(albums, mb.get("genres", []), mb.get("tags", []) + lastfm.get("tags", []), pool),
        "aliases": _unique(mb.get("aliases", []) + [a for d in discogs for a in d.get("aliases", []) + d.get("namevariations", [])]),
        "website": _website(data),
        "bandcamp": data.get("ids", {}).get("bandcamp", ""),
        "links": _links(data),
        "about": [
            {"portal": t["source"], "lang": t.get("lang", ""), "title": t.get("title", ""), "url": t.get("url", ""), "text": t["text"], "license": t.get("license", "")}
            for t in data.get("texts", [])
            if t.get("text")
        ],
        "image": f"{image_base}/{image['file']}" if image and image_base else "",
        "imageUrl": image["url"] if image else "",
        "myRating": round(sum(ratings) / len(ratings), 1) if ratings else None,
        "myRatedAlbums": len(ratings),
        "communityRating": round(community_avg * 2, 1) if community_avg is not None else None,  # 0-5 -> 0-10
        "communityVotes": community_votes,
        "albums": len(albums),
    }


def build_album_artists(
    albums: List[Dict[str, Any]],
    store: Optional[EntityStore] = None,
    image_prefix: str = "",
    crawl_lookup: Optional[Dict[str, Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """
    Alle Künstler der Alben, alphabetisch.

    image_prefix:  Pfad, unter dem die exportierten Bilder liegen (z. B. "entities"); leer = nur imageUrl
    crawl_lookup:  Log-Einträge der Alben (export/library.load_crawled_year_data) für die Community-Bewertungen
    """
    crawl_lookup = crawl_lookup or {}
    store = store or EntityStore()
    by_artist: Dict[str, List[Dict[str, Any]]] = {}
    for item in albums:
        for name in _artists(item):
            by_artist.setdefault(name, []).append(item)

    cities = collection_cities(albums, store)
    pool = GenrePool.from_albums(albums)  # nur Genres/Styles der Sammlung dürfen verlinkt sein
    index = store.index(ENTITY_TYPE)
    result = []
    for name in sorted(by_artist, key=str.lower):
        data = store.load(ENTITY_TYPE, name) if name in index else {}
        image_base = f"{image_prefix}/{ENTITY_TYPE}/{index[name]['path']}" if image_prefix and name in index else ""
        entries = [crawl_lookup.get(_match_key(item), {}) for item in by_artist[name]]
        result.append(build_artist(name, data, by_artist[name], image_base, entries, cities, pool))
    return result
