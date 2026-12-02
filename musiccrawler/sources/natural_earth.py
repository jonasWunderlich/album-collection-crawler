"""
Natural Earth (https://www.naturalearthdata.com, gemeinfrei): Ländergrenzen im Maßstab 1:50 Mio.

Die Datei (rund 3 MB GeoJSON) wird einmal geladen und unter <entities>/_cache/ abgelegt; danach
kommen alle Länder ohne weitere Anfrage aus dem Cache. Schlüssel ist der ISO-3166-Code ("DE", "GB").

    country(iso, cache_dir)   {"name", "wikidata", "geometry"} oder None
"""

import json
import logging
import threading
import time
from pathlib import Path
from typing import Any, Dict, Optional

from .http import RetryPolicy, fetch

log = logging.getLogger(__name__)

URL = "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_50m_admin_0_countries.geojson"
CACHE_FILE = "natural_earth_countries.geojson"
CACHE_DAYS = 365  # Grenzen ändern sich selten

RETRY = RetryPolicy(attempts=3, retry_status=lambda status: status in (500, 502, 503, 504), status_wait=lambda status, attempt: 10 * (attempt + 1), error_wait=10)

_lock = threading.Lock()
_countries: Dict[str, Dict[str, Dict[str, Any]]] = {}  # cache_dir -> ISO -> Eintrag


def _iso(props: Dict[str, Any]) -> str:
    """ISO_A2_EH statt ISO_A2: Frankreich und Norwegen haben dort "-99"."""
    for key in ("ISO_A2_EH", "ISO_A2"):
        value = props.get(key) or ""
        if len(value) == 2 and value.isalpha():
            return value.upper()
    return ""


def _load_file(cache_dir: Path) -> Dict[str, Any]:
    path = cache_dir / CACHE_FILE
    if path.exists() and time.time() - path.stat().st_mtime < CACHE_DAYS * 86400:
        return json.loads(path.read_text(encoding="utf-8"))
    log.info("  → Natural Earth: lade Ländergrenzen (einmalig, ca. 3 MB) ...")
    body = fetch(URL, timeout=60, retry=RETRY).body
    data = json.loads(body.decode("utf-8"))
    cache_dir.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body)
    return data


def _index(data: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    """ISO -> Eintrag. Gibt es mehrere Teile mit demselben Code (Australien und seine Außengebiete), zählt das Hauptgebiet."""
    result: Dict[str, Dict[str, Any]] = {}
    for feature in data.get("features", []):
        props = feature.get("properties") or {}
        iso = _iso(props)
        if not iso or not feature.get("geometry"):
            continue
        main = props.get("ADMIN") == props.get("SOVEREIGNT") or props.get("HOMEPART") == 1
        if iso in result and not main:
            continue
        result[iso] = {"name": props.get("NAME_EN") or props.get("NAME") or "", "wikidata": props.get("WIKIDATAID") or "", "geometry": feature["geometry"]}
    return result


def countries(cache_dir: Path) -> Dict[str, Dict[str, Any]]:
    """Alle Länder, ISO -> {"name", "wikidata", "geometry"}; lädt die Datei höchstens einmal, auch mit mehreren Workern."""
    key = str(cache_dir)
    with _lock:
        if key not in _countries:
            _countries[key] = _index(_load_file(cache_dir))
        return _countries[key]


def country(iso: str, cache_dir: Path) -> Optional[Dict[str, Any]]:
    return countries(cache_dir).get((iso or "").upper()) if iso else None
