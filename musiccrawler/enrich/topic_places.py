"""
Was einen Ort musikalisch ausmacht, für die Schritte "scene" und "venues" (enrich/topic.py).

    scene(qid, place_type)       bekannteste Bands, Genres/Szenen, Labels und Konzertorte laut Wikidata
    venues(area, center, mb_area)  Konzertorte einer Stadt mit Koordinaten für die Karte, bestehende und
                                   geschlossene, aus OpenStreetMap (Overpass) und den MusicBrainz-Places der Area
"""

import math
import re
from typing import Any, Dict, List, Optional, Tuple

from ..core.geo import distance_km
from ..sources import musicbrainz, overpass, wikidata_places

VENUE_MAX_KM = 40  # weiter entfernte Treffer gehören nicht zur Stadt (falsche Zuordnung)
BOX_KM = 15  # Suchrechteck ohne Stadtrelation: höchstens ±15 km um den Mittelpunkt
VERSION = 2  # entity.json -> venuesVersion; 1 = Wikidata (bis Dez. 2026), Städte mit älterer Version werden neu geholt

# OSM-amenity -> Typ wie bei MusicBrainz-Places
OSM_TYPES = {"music_venue": "Venue", "nightclub": "Club", "concert_hall": "Concert hall", "theatre": "Theatre"}
SCENE_PARTS = ("artists", "genres", "labels", "venues")


def scene(qid: str, place_type: str) -> Dict[str, List[Dict[str, Any]]]:
    """{"artists": [...], "genres": [...], "labels": [...], "venues": [...]} für ein Land oder eine Stadt."""
    suffix = "city" if place_type == "city" else "country"
    result = {}
    for part in SCENE_PARTS:
        name = f"{part}_{suffix}"
        if name in wikidata_places.SCENE_QUERIES:
            result[part] = wikidata_places.scene(qid, name)
    return result


def _norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (name or "").lower().replace("the ", ""))


def search_box(area: Optional[Dict[str, Any]], center: Tuple[Optional[float], Optional[float]]) -> Optional[List[List[float]]]:
    """
    Rechteck für die Overpass-Suche ohne Stadtrelation: die Ausdehnung aus dem Schritt "area", höchstens aber
    ±BOX_KM um den Mittelpunkt (große Rechtecke machen die Abfrage langsam), ohne Ausdehnung genau dieses Quadrat.
    """
    if None in center:
        return (area or {}).get("bounds")
    lat, lon = center
    dlat = BOX_KM / 111.0
    dlon = BOX_KM / (111.0 * max(math.cos(math.radians(lat)), 0.1))
    box = [[lat - dlat, lon - dlon], [lat + dlat, lon + dlon]]
    own = (area or {}).get("bounds")
    if own:
        box = [[max(box[0][0], own[0][0]), max(box[0][1], own[0][1])], [min(box[1][0], own[1][0]), min(box[1][1], own[1][1])]]
        if box[0][0] >= box[1][0] or box[0][1] >= box[1][1]:
            box = [[lat - dlat, lon - dlon], [lat + dlat, lon + dlon]]
    return [[round(v, 4) for v in corner] for corner in box]


def _rank(v: Dict[str, Any]) -> Tuple[int, str]:
    """Bekannte Orte zuerst: mit Wikidata-Eintrag, aus MusicBrainz, echte Konzertorte vor Clubs und Theatern."""
    score = 2 * bool(v["wikidata"]) + 2 * bool(v["musicbrainz"]) + (v["type"] in ("Venue", "Concert hall"))
    return (-score, v["name"].lower())


def venues(area: Optional[Dict[str, Any]], center: Tuple[Optional[float], Optional[float]], mb_area: Optional[str]) -> List[Dict[str, Any]]:
    """
    Konzertorte einer Stadt, bekannteste zuerst:
    {name, nameDe, lat, lon, opened, closed ("?" = Jahr unbekannt), historic, type, osm, wikidata, musicbrainz, website, sources}

    OpenStreetMap (Overpass) über die Stadtrelation aus dem Schritt "area", sonst ein Rechteck um die Stadt;
    die MusicBrainz-Places der Area ergänzen geschlossene Orte und Jahre.
    """
    relation = (area or {}).get("osm", "")
    relation = relation if relation[:1] == "R" else ""
    box = None if relation else search_box(area, center)
    if not relation and not box:
        return []
    merged: Dict[str, Dict[str, Any]] = {}
    by_name: Dict[str, str] = {}
    by_wikidata: Dict[str, str] = {}
    for v in overpass.venues(relation=relation, box=box):
        merged[v["osm"]] = {"name": v["name"], "nameDe": v["nameDe"], "lat": v["lat"], "lon": v["lon"],
                            "opened": v["opened"], "closed": v["closed"] or ("?" if v["closedTag"] else ""),
                            "type": OSM_TYPES.get(v["kind"], ""), "osm": v["osm"], "wikidata": v["wikidata"], "musicbrainz": "",
                            "website": v["website"], "sources": ["openStreetMap"]}
        by_name.setdefault(_norm(v["name"]), v["osm"])
        if v["wikidata"]:
            by_wikidata.setdefault(v["wikidata"], v["osm"])
    for p in musicbrainz.area_places(mb_area) if mb_area else []:
        key = by_wikidata.get(p["wikidata"]) if p["wikidata"] else None
        key = key or by_name.get(_norm(p["name"]))
        mb_closed = p["closed"] or ("?" if p["ended"] else "")
        if key:  # derselbe Ort: MusicBrainz ergänzt Jahre und ob er geschlossen ist
            entry = merged[key]
            closed = entry["closed"] if entry["closed"] not in ("", "?") else (p["closed"] or entry["closed"] or mb_closed)
            entry.update({"musicbrainz": p["id"], "wikidata": entry["wikidata"] or p["wikidata"], "type": entry["type"] or p["type"],
                          "opened": entry["opened"] or p["opened"], "closed": closed})
            entry["sources"].append("musicbrainz")
            continue
        merged[p["id"]] = {"name": p["name"], "nameDe": "", "lat": p["lat"], "lon": p["lon"], "opened": p["opened"],
                           "closed": mb_closed, "type": p["type"], "osm": "", "wikidata": p["wikidata"],
                           "musicbrainz": p["id"], "website": "", "sources": ["musicbrainz"]}
    result = [v for v in merged.values() if None in center or distance_km(center, (v["lat"], v["lon"])) <= VENUE_MAX_KM]
    for v in result:
        v["historic"] = bool(v["closed"])
    return sorted(result, key=_rank)
