"""
Orte für Karten im Frontend: Städte mit Koordinaten und Gewichtung, Konzertorte, Szene, Kartenausschnitte.

    country.cities   alle Städte des Landes: {"name", "key" (= cities.json key, für den Link), "country", "lat", "lon", "albums", "share"}
    country.bounds   Kartenausschnitt [[süd, west], [nord, ost]]: das Kerngebiet des Landes (Natural Earth),
                     ohne Daten dazu der Ausschnitt um die Städte
    country.outline  Umriss als GeoJSON-MultiPolygon ([länge, breite]) zum Einfärben, oder null
    city.venues      Konzertorte mit lat/lon, opened/closed, historic (geschlossen), type, osm (z. B. "N123"),
                     aus OpenStreetMap und MusicBrainz, bekannteste zuerst, höchstens MAX_VENUES
    city.bounds      Ausdehnung der Stadt (OpenStreetMap, sonst Fläche aus Wikidata) plus Konzertorte,
                     ohne Daten dazu ±0,02° um Stadt und Konzertorte
    city.outline     Umriss der Stadt (OpenStreetMap) oder null
    city             bei Künstlern (albumArtists.json) und Labels (publisher.json): häufigste Stadt ihrer Alben, mit Koordinaten
    boundsSource     woher bounds kommt: "naturalEarth", "openStreetMap", "wikidataArea" oder "collection"

Die Ausdehnung sammelt der Schritt "area" (enrich/topic_area.py).
"""

from collections import Counter
from typing import Any, Dict, List, Optional

from ..core.entities import EntityStore
from ..core.genre_pool import GenrePool
from ..core.geo import bounds, union
from ..enrich.topic_ids import album_topics, city_parts
from .topic_stats import TOP

VENUE_FIELDS = ("name", "nameDe", "lat", "lon", "opened", "closed", "historic", "type", "osm", "wikidata", "musicbrainz")
MAX_VENUES = 150  # pro Stadt in cities.json (bekannteste zuerst); alle stehen in entities/city/.../entity.json


class CityPoints:
    """Name, Schlüssel und Koordinaten aller Städte der Sammlung, für Städte-Listen und Karten."""

    def __init__(self, keys, city_names: Dict[str, str], store: EntityStore):
        index = store.index("city")
        self._points: Dict[str, Dict[str, Any]] = {}
        for key in keys:
            wd = (store.load("city", key) if key in index else {}).get("wikidata") or {}
            self._points[key] = {"name": city_names.get(key, key), "key": key, "country": city_parts(key)[1],
                                 "lat": wd.get("lat"), "lon": wd.get("lon")}

    @staticmethod
    def _unknown(key: str) -> Dict[str, Any]:
        name, country = city_parts(key)
        return {"name": name, "key": key, "country": country, "lat": None, "lon": None}

    def point(self, key: str) -> Dict[str, Any]:
        return dict(self._points.get(key) or self._unknown(key))

    def weighted(self, counter: Counter, total: int, limit: Optional[int] = TOP) -> List[Dict[str, Any]]:
        """Städte mit Gewichtung: [{"name", "key", "country", "lat", "lon", "albums", "share"}]; limit 0 oder None: alle."""
        if not total:
            return []
        return [{**(self._points.get(key) or self._unknown(key)), "albums": n, "share": round(n / total, 3)}
                for key, n in counter.most_common(limit or None)]


def collection_cities(albums: List[Dict[str, Any]], store: EntityStore) -> CityPoints:
    """Koordinaten aller Städte der Alben, für home_city()."""
    keys = {key for item in albums for key, _ in album_topics(item)["city"]}
    return CityPoints(keys, {k: city_parts(k)[0] for k in keys}, store)


def home_city(albums: List[Dict[str, Any]], cities: CityPoints) -> Optional[Dict[str, Any]]:
    """Häufigste Stadt der Alben eines Künstlers oder Labels: {"name", "key", "lat", "lon"} oder None."""
    counter = Counter(key for item in albums for key, _ in album_topics(item)["city"])
    return cities.point(counter.most_common(1)[0][0]) if counter else None


def _area(data: Dict[str, Any]) -> Dict[str, Any]:
    area = data.get("area") or {}
    return area if area.get("bounds") else {}


def country_map(cities: List[Dict[str, Any]], data: Dict[str, Any]) -> Dict[str, Any]:
    """{"bounds", "outline", "boundsSource"} für die Länderkarte."""
    area = _area(data)
    if area:
        return {"bounds": area["bounds"], "outline": area.get("outline"), "boundsSource": area["source"]}
    return {"bounds": bounds((c["lat"], c["lon"]) for c in cities), "outline": None, "boundsSource": "collection"}


def venues(data: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Konzertorte für die Stadtkarte; historic = geschlossen ("closed" "?" = Jahr unbekannt)."""
    found = [v for v in data.get("venues", []) if v.get("lat") is not None]
    return [{f: v.get(f, "") for f in VENUE_FIELDS} for v in found[:MAX_VENUES]]


def city_map(lat: Optional[float], lon: Optional[float], city_venues: List[Dict[str, Any]], data: Dict[str, Any]) -> Dict[str, Any]:
    """{"bounds", "outline", "boundsSource"} für die Stadtkarte; Konzertorte am Stadtrand bleiben im Ausschnitt."""
    area = _area(data)
    if area:
        return {"bounds": union(area["bounds"], bounds((v["lat"], v["lon"]) for v in city_venues)),
                "outline": area.get("outline"), "boundsSource": area["source"]}
    return {"bounds": bounds([(lat, lon)] + [(v["lat"], v["lon"]) for v in city_venues], pad=0.02), "outline": None, "boundsSource": "collection"}


def scene(data: Dict[str, Any], pool: Optional[GenrePool] = None) -> Dict[str, List[Dict[str, Any]]]:
    """
    Bekannteste Bands, Genres, Labels und Konzertorte des Orts laut Wikidata.

    Genres/Szenen bekommen "type" ("genre"/"style") und "key" (Name in genres.json/styles.json), wenn es sie in
    der Sammlung gibt (pool, core/genre_pool.py); sonst sind beide leer und der Eintrag ist reiner Text.
    """
    result: Dict[str, List[Dict[str, Any]]] = {}
    for part, entries in (data.get("scene") or {}).items():
        items = []
        for e in entries:
            item = {"name": e["label"].get("en") or e["label"].get("de"), "nameDe": e["label"].get("de", ""), "wikidata": e["id"]}
            if part == "genres":
                found = next((m for m in (pool.match(n) for n in (e["label"].get("en"), e["label"].get("de")) if n and pool) if m), None)
                item.update({"type": found[0], "key": found[1]} if found else {"type": "", "key": ""})
            items.append(item)
        result[part] = items
    return result
