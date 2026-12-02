"""Kleine Geo-Helfer für Karten: Entfernungen, Kartenausschnitte und vereinfachte Umrisse."""

import math
from typing import Any, Dict, Iterable, List, Optional, Tuple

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


# ── Umrisse (GeoJSON) ─────────────────────────────────────────────────────
#
# GeoJSON speichert Punkte als [länge, breite]; bounds() und die Kartenausschnitte als [breite, länge].

Ring = List[List[float]]


def polygons(geometry: Optional[Dict[str, Any]]) -> List[List[Ring]]:
    """Alle Polygone eines Polygon/MultiPolygon, jedes als Liste von Ringen (erster = Außenrand)."""
    if not geometry:
        return []
    if geometry.get("type") == "Polygon":
        return [geometry["coordinates"]]
    if geometry.get("type") == "MultiPolygon":
        return list(geometry["coordinates"])
    return []


def ring_area(ring: Ring) -> float:
    """Fläche eines Rings in Quadratgrad (nur zum Vergleichen)."""
    return abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(ring, ring[1:]))) / 2


def _box(ring: Ring) -> List[float]:
    """[süd, west, nord, ost]"""
    lons, lats = [p[0] for p in ring], [p[1] for p in ring]
    return [min(lats), min(lons), max(lats), max(lons)]


def _near(a: List[float], b: List[float], margin: float) -> bool:
    return a[0] <= b[2] + margin and a[2] >= b[0] - margin and a[1] <= b[3] + margin and a[3] >= b[1] - margin


def main_bounds(geometry: Optional[Dict[str, Any]], margin: float = 3.0) -> Optional[List[List[float]]]:
    """
    Kartenausschnitt [[süd, west], [nord, ost]] um das Kerngebiet: das größte Polygon und alles, was
    höchstens `margin` Grad davon entfernt liegt (Inseln, Exklaven). Weit entfernte Teile wie Französisch-Guayana,
    Alaska oder die Kanaren zählen nicht, sonst zeigt die Karte vor allem Meer.
    """
    parts = sorted((p[0] for p in polygons(geometry) if p and len(p[0]) >= 3), key=ring_area, reverse=True)
    if not parts:
        return None
    box, rest = _box(parts[0]), [_box(p) for p in parts[1:]]
    changed = True
    while changed:
        changed = False
        for other in list(rest):
            if _near(other, box, margin):
                box = [min(box[0], other[0]), min(box[1], other[1]), max(box[2], other[2]), max(box[3], other[3])]
                rest.remove(other)
                changed = True
    return [[round(box[0], 4), round(box[1], 4)], [round(box[2], 4), round(box[3], 4)]]


def _douglas_peucker(points: Ring, tolerance: float) -> Ring:
    """Lässt Punkte weg, die weniger als `tolerance` von der Linie ihrer Nachbarn abweichen (ohne Rekursion)."""
    if len(points) < 3:
        return points
    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]
    while stack:
        first, last = stack.pop()
        (ax, ay), (bx, by) = points[first], points[last]
        dx, dy = bx - ax, by - ay
        length = math.hypot(dx, dy)
        best, index = 0.0, 0
        for i in range(first + 1, last):
            px, py = points[i]
            d = abs(dy * (px - ax) - dx * (py - ay)) / length if length else math.hypot(px - ax, py - ay)
            if d > best:
                best, index = d, i
        if best > tolerance:
            keep[index] = True
            stack += [(first, index), (index, last)]
    return [p for p, k in zip(points, keep) if k]


def simplify(geometry: Optional[Dict[str, Any]], detail: int = 300, digits: int = 3) -> Optional[Dict[str, Any]]:
    """
    Vereinfachter Umriss als GeoJSON-MultiPolygon, klein genug für die JSON-Dateien der App.

    Die Genauigkeit richtet sich nach der Größe des größten Teils: etwa 1/detail seiner Ausdehnung (Deutschland ~ 0,03°,
    eine Stadt ~ 0,001°). Löcher (Seen) und Inseln, die dabei verschwinden würden, fallen weg.
    """
    parts = [p for p in polygons(geometry) if p and len(p[0]) >= 4]
    if not parts:
        return None
    largest = _box(max((p[0] for p in parts), key=ring_area))  # Überseegebiete sollen den Umriss nicht vergröbern
    extent = max(largest[2] - largest[0], largest[3] - largest[1])
    tolerance = max(extent / detail, 10 ** -digits)
    result = []
    for part in parts:
        if ring_area(part[0]) < (3 * tolerance) ** 2:
            continue
        ring: Ring = []
        for lon, lat in (p[:2] for p in _douglas_peucker([list(p[:2]) for p in part[0]], tolerance)):
            point = [round(lon, digits), round(lat, digits)]
            if not ring or point != ring[-1]:
                ring.append(point)
        if len(ring) >= 4:
            result.append([ring])
    if not result:
        return None
    return {"type": "MultiPolygon", "coordinates": result}


def square_bounds(lat: float, lon: float, area_km2: float) -> List[List[float]]:
    """Quadratischer Ausschnitt mit der Fläche eines Orts um seinen Mittelpunkt (wenn kein Umriss bekannt ist)."""
    half_km = math.sqrt(max(area_km2, 1.0)) / 2
    dlat = half_km / 111.32
    dlon = half_km / (111.32 * max(math.cos(math.radians(lat)), 0.01))
    return [[round(lat - dlat, 4), round(lon - dlon, 4)], [round(lat + dlat, 4), round(lon + dlon, 4)]]


def union(*boxes: Optional[List[List[float]]]) -> Optional[List[List[float]]]:
    """Ausschnitt, der alle angegebenen Ausschnitte enthält."""
    boxes = [b for b in boxes if b]
    return bounds([p for b in boxes for p in ((b[0][0], b[0][1]), (b[1][0], b[1][1]))]) if boxes else None
