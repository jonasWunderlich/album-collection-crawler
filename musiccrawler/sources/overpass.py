"""
Overpass API (OpenStreetMap, https://wiki.openstreetmap.org/wiki/Overpass_API): Konzertorte einer Stadt mit Koordinaten.

Nutzungsregeln (https://dev.overpass-api.de/overpass-doc/en/preface/commons.html): eine Abfrage nach der anderen,
höchstens ~10.000 Abfragen und 1 GB pro Tag, eindeutiger User-Agent. Bei 429 ("zu viele Abfragen") pausiert der Host
für alle Worker (rate_limit.py), nach drei Timeouts/Serverfehlern in Folge wird er 30 min nicht gefragt (breaker.py).
Jede Stadt kostet eine Abfrage und wird wie alle Schritte erst nach refreshAfterDays wieder gefragt.

    venues(relation=..., box=...)   über die OSM-Relation der Stadt (aus dem Schritt "area"), sonst ein Rechteck

Gesucht wird nach amenity=music_venue, nightclub, concert_hall, Theatern mit Musikprogramm (theatre:genre) und
denselben Tags mit Lebenszyklus-Präfix (disused:, was:, abandoned:) für geschlossene Orte.

Ergebnis: [{"osm": "N123", "name", "nameDe", "lat", "lon", "kind": "nightclub", "closedTag": bool,
            "opened": "1982", "closed": "1997", "wikidata": "Q..", "website": ""}]
"""

import logging
import urllib.parse
from typing import Any, Dict, List, Optional

from .http import RetryPolicy, fetch_json

log = logging.getLogger(__name__)

API = "https://overpass-api.de/api/interpreter"

SERVER_TIMEOUT = 60  # [timeout:..] in der Abfrage: so lange darf der Server rechnen
CLIENT_TIMEOUT = SERVER_TIMEOUT + 20  # danach geben wir auf, damit der Lauf nie hängt
MAX_ELEMENTS = 400  # pro Stadt; Berlin hat ~300 Treffer

RETRY = RetryPolicy(
    attempts=2,  # einmal erneut, dann "error" und beim nächsten Lauf nachholen
    retry_status=lambda status: status in (502, 504),  # Overpass meldet Überlast mit 504
    status_wait=lambda status, attempt: 20,
    error_wait=20,
)

AMENITIES = ("music_venue", "nightclub", "concert_hall")
THEATRE_GENRES = "music|opera|concert|musical|cabaret|variety"
LIFECYCLE = ("disused", "was", "abandoned")

# Anfang der Overpass-Area-IDs für Relationen
AREA_OFFSET = 3_600_000_000


def _filters(scope: str) -> str:
    amenities = "|".join(AMENITIES)
    lines = [
        f'nwr["amenity"~"^({amenities})$"]["name"]{scope};',
        f'nwr["amenity"="theatre"]["theatre:genre"~"{THEATRE_GENRES}"]["name"]{scope};',
    ]
    for prefix in LIFECYCLE:
        lines.append(f'nwr["{prefix}:amenity"~"^({amenities})$"]{scope};')
    return "\n  ".join(lines)


def build_query(relation: str = "", box: Optional[List[List[float]]] = None) -> str:
    """Abfrage über die Stadtrelation ("R62422") oder ein Rechteck [[süd, west], [nord, ost]]."""
    rel = str(relation or "").lstrip("Rr")
    if rel.isdigit():
        head, scope = f"area(id:{AREA_OFFSET + int(rel)})->.city;\n", "(area.city)"
    elif box:
        (south, west), (north, east) = box
        head, scope = "", f"({south},{west},{north},{east})"
    else:
        raise ValueError("relation oder box nötig")
    return f"[out:json][timeout:{SERVER_TIMEOUT}];\n{head}(\n  {_filters(scope)}\n);\nout center tags {MAX_ELEMENTS};"


def _year(value: str) -> str:
    year = (value or "").strip()[:4]
    return year if year.isdigit() else ""


def _element(element: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    tags = element.get("tags") or {}
    point = element if "lat" in element else element.get("center") or {}
    if point.get("lat") is None or point.get("lon") is None:
        return None
    kind, closed_tag = tags.get("amenity", ""), False
    if kind not in AMENITIES + ("theatre",):
        prefix = next((p for p in LIFECYCLE if tags.get(f"{p}:amenity") in AMENITIES), "")
        if not prefix:
            return None
        kind, closed_tag = tags[f"{prefix}:amenity"], True
    name = tags.get("name") or tags.get("name:en") or tags.get("old_name") or tags.get("was:name") or tags.get("disused:name") or ""
    if not name:
        return None
    wikidata = tags.get("wikidata") or tags.get("was:wikidata") or ""
    return {
        "osm": f"{element.get('type', ' ')[0].upper()}{element.get('id', '')}",
        "name": name,
        "nameDe": tags.get("name:de", "") if tags.get("name:de") != name else "",
        "lat": round(float(point["lat"]), 5),
        "lon": round(float(point["lon"]), 5),
        "kind": kind,
        "closedTag": closed_tag,
        "opened": _year(tags.get("start_date", "")),
        "closed": _year(tags.get("end_date", "")),
        "wikidata": wikidata if wikidata.startswith("Q") else "",
        "website": tags.get("website") or tags.get("contact:website") or "",
    }


def venues(relation: str = "", box: Optional[List[List[float]]] = None) -> List[Dict[str, Any]]:
    query = build_query(relation, box)
    data = fetch_json(API, data=urllib.parse.urlencode({"data": query}).encode(), method="POST",
                      timeout=CLIENT_TIMEOUT, retry=RETRY) or {}
    if data.get("remark") and "runtime error" in data["remark"]:
        # Server hat abgebrochen (Zeit/Speicher): Ergebnis unvollständig, als Fehler werten und später nachholen
        raise RuntimeError(f"Overpass: {data['remark'][:150]}")
    seen, result = set(), []
    for element in data.get("elements", []):
        entry = _element(element)
        if entry and entry["osm"] not in seen:
            seen.add(entry["osm"])
            result.append(entry)
    return result
