"""
Echte Ausdehnung eines Orts für die Karten, Schritt "area" (enrich/topic.py).

    country_area(iso, cache_dir)                  Natural Earth: Umriss und Kerngebiet des Landes
    city_area(qid, name, country_iso, center)     OpenStreetMap (Nominatim): Umriss und Ausdehnung der Stadt,
                                                  über die OSM-Relation aus Wikidata (P402), sonst die Suche nach
                                                  Name und Land (nur mit passender Wikidata-ID); ohne Treffer ein
                                                  Quadrat mit der Fläche aus Wikidata (P2046) um den Mittelpunkt

Ergebnis, gespeichert als entity.json -> "area":

    {"bounds": [[süd, west], [nord, ost]], "outline": GeoJSON-MultiPolygon oder None, "source": "naturalEarth" | "openStreetMap" | "wikidataArea"}

"bounds" ist bei Ländern das Kerngebiet (Deutschland [[47.27, 5.87], [55.06, 15.04]], Frankreich ohne Überseegebiete),
der Umriss dagegen vollständig, damit die Karte alles einfärben kann.
"""

import logging
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from ..core.geo import main_bounds, simplify, square_bounds
from ..sources import natural_earth, nominatim, wikidata

log = logging.getLogger(__name__)

COUNTRY_DETAIL = 300  # Umriss auf ~1/300 der Ausdehnung genau (Deutschland ~ 4 km)
CITY_DETAIL = 200


def country_area(iso: str, cache_dir: Path) -> Optional[Dict[str, Any]]:
    entry = natural_earth.country(iso, cache_dir)
    if not entry:
        return None
    geometry = entry["geometry"]
    return {"bounds": main_bounds(geometry), "outline": simplify(geometry, COUNTRY_DETAIL, digits=2), "source": "naturalEarth"}


def _from_osm(place: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if not place:
        return None
    geometry = place.get("geometry")
    return {"bounds": main_bounds(geometry, margin=0.05) if geometry else place["bounds"],
            "outline": simplify(geometry, CITY_DETAIL, digits=4) if geometry else None, "source": "openStreetMap", "osm": place.get("osm", "")}


def city_area(qid: str, name: str, country_iso: str, center: Tuple[Optional[float], Optional[float]]) -> Optional[Dict[str, Any]]:
    entity = (wikidata.fetch_entities([qid], props="claims").get(qid) or {}) if qid else {}
    relation = wikidata.claim_value(entity, "P402")
    area = _from_osm(nominatim.lookup(relation)) if relation else None
    if not area and name:
        area = _from_osm(nominatim.search(name, country_iso, qid))
    if area:
        return area
    km2 = wikidata.area_km2(entity)
    if km2 and None not in center:
        return {"bounds": square_bounds(center[0], center[1], km2), "outline": None, "source": "wikidataArea"}
    return None
