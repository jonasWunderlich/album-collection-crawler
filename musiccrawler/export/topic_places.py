"""
Orte für Karten im Frontend: Städte mit Koordinaten und Gewichtung, Konzertorte, Szene, Kartenausschnitte.

    country.cities   alle Städte des Landes: {"name", "key" (= cities.json key, für den Link), "lat", "lon", "albums", "share"}
    country.bounds   Kartenausschnitt um diese Städte, [[süd, west], [nord, ost]]
    city.venues      Konzertorte mit lat/lon, opened/closed, historic (geschlossen), aus Wikidata und MusicBrainz
    city.bounds      Ausschnitt um Stadt und Konzertorte
"""

from collections import Counter
from typing import Any, Dict, List, Optional

from ..core.entities import EntityStore
from ..core.geo import bounds
from .topic_stats import TOP

VENUE_FIELDS = ("name", "nameDe", "lat", "lon", "opened", "closed", "historic", "type", "wikidata", "musicbrainz")


class CityPoints:
    """Name, Schlüssel und Koordinaten aller Städte der Sammlung, für Städte-Listen und Karten."""

    def __init__(self, keys, city_names: Dict[str, str], store: EntityStore):
        index = store.index("city")
        self._points: Dict[str, Dict[str, Any]] = {}
        for key in keys:
            wd = (store.load("city", key) if key in index else {}).get("wikidata") or {}
            self._points[key] = {"name": city_names.get(key, key), "key": key, "lat": wd.get("lat"), "lon": wd.get("lon")}

    def weighted(self, counter: Counter, total: int, limit: Optional[int] = TOP) -> List[Dict[str, Any]]:
        """Städte mit Gewichtung: [{"name", "key", "lat", "lon", "albums", "share"}]"""
        if not total:
            return []
        return [{**self._points.get(key, {"name": key, "key": key, "lat": None, "lon": None}), "albums": n, "share": round(n / total, 3)}
                for key, n in counter.most_common(limit)]


def country_map(cities: List[Dict[str, Any]]) -> Optional[List[List[float]]]:
    return bounds((c["lat"], c["lon"]) for c in cities)


def venues(data: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Konzertorte für die Stadtkarte; historic = geschlossen ("closed" "?" = Jahr unbekannt)."""
    return [{f: v.get(f, "") for f in VENUE_FIELDS} for v in data.get("venues", []) if v.get("lat") is not None]


def city_map(lat: Optional[float], lon: Optional[float], city_venues: List[Dict[str, Any]]) -> Optional[List[List[float]]]:
    return bounds([(lat, lon)] + [(v["lat"], v["lon"]) for v in city_venues], pad=0.02)


def scene(data: Dict[str, Any]) -> Dict[str, List[Dict[str, Any]]]:
    """Bekannteste Bands, Genres, Labels und Konzertorte des Orts laut Wikidata."""
    return {part: [{"name": e["label"].get("en") or e["label"].get("de"), "nameDe": e["label"].get("de", ""), "wikidata": e["id"]} for e in entries]
            for part, entries in (data.get("scene") or {}).items()}
