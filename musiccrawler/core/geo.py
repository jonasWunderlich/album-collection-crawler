"""Kleine Geo-Helfer für Karten: Entfernungen und Kartenausschnitte."""

import math
from typing import Iterable, List, Optional, Tuple

Point = Tuple[Optional[float], Optional[float]]


def distance_km(a: Tuple[float, float], b: Tuple[float, float]) -> float:
    """Entfernung zweier Punkte (Breite, Länge) in km."""
    lat1, lon1, lat2, lon2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(h))


def bounds(points: Iterable[Point], pad: float = 0.0) -> Optional[List[List[float]]]:
    """Kartenausschnitt [[süd, west], [nord, ost]] um alle Punkte mit Koordinaten (Leaflet: fitBounds)."""
    points = [(lat, lon) for lat, lon in points if lat is not None and lon is not None]
    if not points:
        return None
    lats, lons = [p[0] for p in points], [p[1] for p in points]
    return [[round(min(lats) - pad, 4), round(min(lons) - pad, 4)], [round(max(lats) + pad, 4), round(max(lons) + pad, 4)]]
