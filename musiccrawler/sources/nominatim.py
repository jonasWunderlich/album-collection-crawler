"""
Nominatim (OpenStreetMap, https://nominatim.org/release-docs/latest/api/Overview/): Umriss und Ausdehnung von Städten.

Nutzungsregeln: höchstens 1 Anfrage pro Sekunde, eindeutiger User-Agent, keine Massenabfragen.
Das Limit steht in rate_limit.py (gilt für alle Worker zusammen); jede Stadt kostet höchstens zwei Anfragen
und wird wie alle Schritte erst nach refreshAfterDays wieder gefragt.

    lookup(osm_relation)              über die OSM-Relation aus Wikidata (P402), am genauesten
    search(name, country_iso, qid)    Suche nach Name und Land; nur ein Treffer mit derselben Wikidata-ID zählt

Beide liefern {"bounds": [[süd, west], [nord, ost]], "geometry": GeoJSON oder None, "osm": "R62422"} oder None.
"""

import logging
import urllib.parse
from typing import Any, Dict, List, Optional

from .http import RetryPolicy, fetch_json

log = logging.getLogger(__name__)

API = "https://nominatim.openstreetmap.org"

# Server-seitige Vereinfachung des Umrisses in Grad (~100 m); hält die Antworten klein
POLYGON_THRESHOLD = 0.001

RETRY = RetryPolicy(
    attempts=3,
    retry_status=lambda status: status in (500, 502, 503, 504),
    status_wait=lambda status, attempt: 5 * 3**attempt,
    error_wait=lambda attempt: 5 * 3**attempt,
)

PLACE_TYPES = {"city", "town", "village", "municipality", "administrative", "borough", "suburb", "hamlet"}


def _params(**extra: Any) -> str:
    return urllib.parse.urlencode({"format": "jsonv2", "polygon_geojson": 1, "polygon_threshold": POLYGON_THRESHOLD, "extratags": 1, **extra})


def _place(result: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    box = result.get("boundingbox") or []  # [süd, nord, west, ost] als Text
    if len(box) != 4:
        return None
    south, north, west, east = (float(v) for v in box)
    geometry = result.get("geojson") if (result.get("geojson") or {}).get("type") in ("Polygon", "MultiPolygon") else None
    osm = f"{(result.get('osm_type') or ' ')[0].upper()}{result.get('osm_id', '')}"
    return {"bounds": [[round(south, 4), round(west, 4)], [round(north, 4), round(east, 4)]], "geometry": geometry, "osm": osm}


def lookup(osm_relation: str) -> Optional[Dict[str, Any]]:
    relation = str(osm_relation or "").lstrip("Rr")
    if not relation.isdigit():
        return None
    results: List[Dict[str, Any]] = fetch_json(f"{API}/lookup?{_params(osm_ids='R' + relation)}", timeout=20, retry=RETRY) or []
    return _place(results[0]) if results else None


def search(name: str, country_iso: str = "", qid: str = "") -> Optional[Dict[str, Any]]:
    """Nur ein Treffer mit derselben Wikidata-ID; ohne qid der erste Ort (Stadt, Gemeinde, ...)."""
    extra = {"q": name, "limit": 5}
    if country_iso:
        extra["countrycodes"] = country_iso.lower()
    results: List[Dict[str, Any]] = fetch_json(f"{API}/search?{_params(**extra)}", timeout=20, retry=RETRY) or []
    for result in results:
        if qid:
            if (result.get("extratags") or {}).get("wikidata") == qid:
                return _place(result)
        elif result.get("category") in ("boundary", "place") and result.get("type") in PLACE_TYPES:
            return _place(result)
    return None
