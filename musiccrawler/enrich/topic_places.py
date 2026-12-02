"""
Was einen Ort musikalisch ausmacht, für die Schritte "scene" und "venues" (enrich/topic.py).

    scene(qid, place_type)       bekannteste Bands, Genres/Szenen, Labels und Konzertorte laut Wikidata
    venues(qid, area, center)    Konzertorte einer Stadt mit Koordinaten für die Karte, bestehende und
                                 geschlossene, aus Wikidata und den MusicBrainz-Places der Area, zusammengeführt
"""

import re
from typing import Any, Dict, List, Optional, Tuple

from ..core.geo import distance_km
from ..sources import musicbrainz, wikidata_places

VENUE_MAX_KM = 40  # weiter entfernte Treffer gehören nicht zur Stadt (falsche Zuordnung)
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


def venues(qid: str, area: Optional[str], center: Tuple[Optional[float], Optional[float]]) -> List[Dict[str, Any]]:
    """
    Konzertorte einer Stadt, bekannteste zuerst:
    {name, nameDe, lat, lon, opened, closed ("?" = Jahr unbekannt), historic, type, wikidata, musicbrainz, sitelinks, sources}
    """
    merged: Dict[str, Dict[str, Any]] = {}
    by_name: Dict[str, str] = {}
    for v in wikidata_places.venues(qid, center, VENUE_MAX_KM):
        merged[v["id"]] = {"name": v["label"].get("en") or v["label"].get("de"), "nameDe": v["label"].get("de", ""),
                           "lat": v["lat"], "lon": v["lon"], "opened": v["opened"], "closed": v["closed"],
                           "type": "", "wikidata": v["id"], "musicbrainz": "", "sitelinks": v["sitelinks"], "sources": ["wikidata"]}
        by_name[_norm(merged[v["id"]]["name"])] = v["id"]
    for p in musicbrainz.area_places(area) if area else []:
        key = p["wikidata"] if p["wikidata"] in merged else by_name.get(_norm(p["name"]))
        if key:  # derselbe Ort: MusicBrainz ergänzt Typ und Jahre
            entry = merged[key]
            entry.update({"musicbrainz": p["id"], "type": p["type"], "opened": entry["opened"] or p["opened"],
                          "closed": entry["closed"] or p["closed"] or ("?" if p["ended"] else "")})
            entry["sources"].append("musicbrainz")
            continue
        merged[p["id"]] = {"name": p["name"], "nameDe": "", "lat": p["lat"], "lon": p["lon"], "opened": p["opened"],
                           "closed": p["closed"] or ("?" if p["ended"] else ""), "type": p["type"], "wikidata": p["wikidata"],
                           "musicbrainz": p["id"], "sitelinks": 0, "sources": ["musicbrainz"]}
    result = [v for v in merged.values() if None in center or distance_km(center, (v["lat"], v["lon"])) <= VENUE_MAX_KM]
    for v in result:
        v["historic"] = bool(v["closed"])
    return sorted(result, key=lambda v: (-v["sitelinks"], v["name"].lower()))
