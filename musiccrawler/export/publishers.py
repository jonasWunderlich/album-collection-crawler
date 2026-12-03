"""
publisher.json für die App: ein Eintrag pro Label aus dem Feld publisher der library.json.

Wie albumArtists.json (export/album_artists.py): was die Phase "Künstler & Labels" in
entities/publisher/ gesammelt hat, plus das, was library.json über die Alben des Labels weiß:

    {
      "name": "Slash",
      "discogsId": 10418,                  Discogs-Label-ID, sonst null
      "type": "Original Production",       MusicBrainz: Original Production, Reissue Production, Imprint, Distributor, ...
      "disambiguation": "",
      "description": {"en": "American record label"},
      "labelCode": "LC 0123",
      "country": "US",
      "area": "Los Angeles",
      "city": {"name": "Los Angeles", "key": "Los Angeles, US", "lat": 34.05, "lon": -118.24},
                                           häufigste Stadt seiner Alben (library.json), key wie in cities.json; sonst null
      "founded": "1978", "dissolved": "2000",
      "parentLabel": "Warner Bros. Records",   Discogs
      "sublabels": ["Ruby Records"],           Discogs
      "genres": [...], "styles": [...],   genres: nur die 15 Discogs-Hauptgenres, der Rest unter styles;
                                          MusicBrainz-Genres nur, wenn sie in der Sammlung vorkommen, sonst unter tags
      "tags": [...],                     Tags von MusicBrainz
      "aliases": [...],
      "website": "http://...",
      "bandcamp": "",
      "links": [{"portal": "discogs", "url": "..."}, ...],
      "about": [{"portal": "wikipedia", "lang": "en", "text": "...", ...}, ...],
      "image": "entities/publisher/s/sl/slash/images/discogs-1.webp",
      "imageUrl": "https://...",
      "firstYear": "1979", "lastYear": "1985",   Spanne der eigenen Alben auf dem Label
      "myRating": 8.2, "myRatedAlbums": 10,
      "communityRating": 7.4, "communityVotes": 980
    }

Labels ohne gesammelte Daten stehen trotzdem drin (Name, Jahre, Bewertung, Genres/Styles der Alben).
"""

import re
from typing import Any, Dict, List, Optional

from ..core.entities import EntityStore
from ..core.genre_pool import GenrePool
from .topic_places import CityPoints, collection_cities, home_city
from .album_artists import _as_id, _discogs_name, _links, _match_key, _split, _unique, _website, community_ratings, genres_styles_tags

ENTITY_TYPE = "publisher"


def _publishers(item: Dict[str, Any]) -> List[str]:
    return _split(item.get("publisher"))


def discogs_label_id(name: str, data: Dict[str, Any], entries: List[Dict[str, Any]]) -> Optional[int]:
    """Discogs-ID des Labels: entity.json (ids.discogs), Discogs-Links (/label/<id>), sonst die Labels in den Discogs-Daten der Alben."""
    for value in (data.get("ids") or {}).get("discogs") or []:
        if _as_id(value):
            return _as_id(value)
    for link in _links(data):
        match = re.search(r"discogs\.com/(?:[a-z]{2}/)?label/(\d+)", link["url"])
        if match:
            return int(match.group(1))
    wanted = _discogs_name(name)
    for entry in entries:
        logged = (entry or {}).get("discogs")
        raw = (logged.get("raw_data") or {}) if isinstance(logged, dict) else {}
        for label in raw.get("labels") or []:
            if isinstance(label, dict) and _discogs_name(label.get("name", "")) == wanted and _as_id(label.get("id")):
                return _as_id(label.get("id"))
    return None


def _label_code(value: Any) -> str:
    """MusicBrainz speichert nur die Zahl: 123 -> 'LC 00123'"""
    if value in (None, ""):
        return ""
    return f"LC {int(value):05d}" if str(value).isdigit() else str(value)


def _my_rating(albums: List[Dict[str, Any]]) -> List[int]:
    ratings = []
    for item in albums:
        try:
            ratings.append(int(str(item.get("rating")).strip()))
        except (TypeError, ValueError):
            continue
    return [r for r in ratings if r > 0]


def build_publisher(
    name: str,
    data: Dict[str, Any],
    albums: List[Dict[str, Any]],
    image_base: str = "",
    entries: Optional[List[Dict[str, Any]]] = None,
    cities: Optional[CityPoints] = None,
    pool: Optional[GenrePool] = None,
) -> Dict[str, Any]:
    """Ein Eintrag der publisher.json aus entity.json (darf leer sein), den Alben des Labels und deren Log-Einträgen."""
    entries = entries or []
    mb = data.get("musicbrainz") or {}
    wd = data.get("wikidata") or {}
    discogs = data.get("discogs") or []
    span = mb.get("life_span") or {}
    years = sorted(str(item.get("releaseYear")) for item in albums if str(item.get("releaseYear") or "").isdigit())

    ratings = _my_rating(albums)
    community = community_ratings(entries, data)
    community_votes = sum(c["votes"] for c in community.values())
    community_avg = sum(c["average"] * c["votes"] for c in community.values()) / community_votes if community_votes else None

    image = next((img for img in data.get("images", []) if img.get("file")), None)
    return {
        "name": name,
        "discogsId": discogs_label_id(name, data, entries),
        "type": mb.get("type", ""),
        "disambiguation": mb.get("disambiguation", ""),
        "description": wd.get("description", {}),
        "labelCode": _label_code(mb.get("label_code")),
        "country": mb.get("country", ""),
        "area": mb.get("area", ""),
        "city": home_city(albums, cities) if cities else None,
        "founded": span.get("begin") or wd.get("inception") or "",
        "dissolved": span.get("end") or wd.get("dissolved") or "",
        "parentLabel": next((d["parent_label"] for d in discogs if d.get("parent_label")), ""),
        "sublabels": _unique(s for d in discogs for s in d.get("sublabels", [])),
        **genres_styles_tags(albums, mb.get("genres", []), mb.get("tags", []), pool),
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
        "firstYear": years[0] if years else "",
        "lastYear": years[-1] if years else "",
        "myRating": round(sum(ratings) / len(ratings), 1) if ratings else None,
        "myRatedAlbums": len(ratings),
        "communityRating": round(community_avg * 2, 1) if community_avg is not None else None,  # 0-5 -> 0-10
        "communityVotes": community_votes,
    }


def build_publishers(
    albums: List[Dict[str, Any]],
    store: Optional[EntityStore] = None,
    image_prefix: str = "",
    crawl_lookup: Optional[Dict[str, Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """Alle Labels der Alben, alphabetisch. Parameter wie export/album_artists.build_album_artists."""
    crawl_lookup = crawl_lookup or {}
    store = store or EntityStore()
    by_label: Dict[str, List[Dict[str, Any]]] = {}
    for item in albums:
        for name in _publishers(item):
            by_label.setdefault(name, []).append(item)

    cities = collection_cities(albums, store)
    pool = GenrePool.from_albums(albums)  # nur Genres/Styles der Sammlung dürfen verlinkt sein
    index = store.index(ENTITY_TYPE)
    result = []
    for name in sorted(by_label, key=str.lower):
        data = store.load(ENTITY_TYPE, name) if name in index else {}
        image_base = f"{image_prefix}/{ENTITY_TYPE}/{index[name]['path']}" if image_prefix and name in index else ""
        entries = [crawl_lookup.get(_match_key(item), {}) for item in by_label[name]]
        result.append(build_publisher(name, data, by_label[name], image_base, entries, cities, pool))
    return result
