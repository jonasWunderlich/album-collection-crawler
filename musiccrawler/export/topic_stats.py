"""
Was die eigene Sammlung über ein Genre, einen Style, ein Land oder eine Stadt verrät.

    Stats          zählt pro Eintrag Alben, Künstler, Labels, Jahre, Bewertungen und verwandte Themen
    weighted()     [{"name": "Post-Punk", "albums": 42, "share": 0.31}]
    typical()      Styles, die hier deutlich häufiger sind als in der ganzen Sammlung ("lift")
    ListLimits     wie lang die Listen (Styles, Künstler, Labels, Länder, Städte) pro Eintrag werden
"""

from collections import Counter, defaultdict
from dataclasses import dataclass, fields, replace
from typing import Any, Dict, List, Optional

from ..enrich.topic_ids import split_values

TOP = 10
TYPICAL_MIN_ALBUMS = 3


@dataclass
class ListLimits:
    """Obergrenzen der Listen eines Eintrags; 0 heißt: alle."""

    max_styles: int = 15
    max_typical_styles: int = 8
    max_artists: int = TOP
    max_labels: int = TOP
    max_countries: int = TOP
    max_cities: int = TOP

    def updated(self, cfg: Optional[Dict[str, Any]]) -> "ListLimits":
        """Diese Grenzen, überschrieben mit den Werten aus der Config (z. B. export.topics.limits.genre)."""
        cfg = cfg or {}
        return replace(self, **{f.name: int(cfg[f.name] or 0) for f in fields(self) if f.name in cfg})


# Es gibt nur 15 Genres, die dürfen ausführlicher sein als Styles, Länder und Städte.
DEFAULT_LIMITS: Dict[str, ListLimits] = {
    "genre": ListLimits(max_styles=100, max_typical_styles=25, max_artists=50, max_labels=50, max_countries=40, max_cities=50),
    "style": ListLimits(),
    "country": ListLimits(),
    "city": ListLimits(),
}


def limits_from_config(cfg: Optional[Dict[str, Any]]) -> Dict[str, ListLimits]:
    """{"genre": {"max_styles": 100, ...}, ...} aus export.topics.limits über die Standardwerte gelegt."""
    cfg = cfg or {}
    return {t: limits.updated(cfg.get(t)) for t, limits in DEFAULT_LIMITS.items()}


def rating(item: Dict[str, Any]) -> Optional[int]:
    try:
        value = int(str(item.get("rating")).strip())
    except (TypeError, ValueError):
        return None
    return value if value > 0 else None


def avg(values: List[float], digits: int = 1) -> Optional[float]:
    return round(sum(values) / len(values), digits) if values else None


def weighted(counter: Counter, total: int, limit: Optional[int] = TOP, key: str = "name") -> List[Dict[str, Any]]:
    """limit 0 oder None: alle."""
    return [{key: name, "albums": n, "share": round(n / total, 3)} for name, n in counter.most_common(limit or None)] if total else []


def typical(counter: Counter, total: int, overall: Counter, overall_total: int, limit: int = 8) -> List[Dict[str, Any]]:
    """Was hier deutlich häufiger vorkommt als in der ganzen Sammlung."""
    result = []
    for name, n in counter.items():
        if n < TYPICAL_MIN_ALBUMS or not overall.get(name):
            continue
        lift = (n / total) / (overall[name] / overall_total)
        if lift >= 1.5:
            result.append({"name": name, "albums": n, "lift": round(lift, 1)})
    return sorted(result, key=lambda r: (-r["lift"], -r["albums"]))[:limit or None]


class Stats:
    """Zählt für einen Eintrag (z. B. die Stadt Manchester) alles aus seinen Alben."""

    def __init__(self):
        self.albums = 0
        self.artists: Counter = Counter()
        self.labels: Counter = Counter()
        self.years: List[str] = []
        self.ratings: List[int] = []
        self.popularity: List[float] = []
        self.decades: Counter = Counter()
        self.related: Dict[str, Counter] = defaultdict(Counter)
        self.raw: List[str] = []

    def add(self, item: Dict[str, Any], topics: Dict[str, List[Any]]) -> None:
        self.albums += 1
        for artist in split_values(item.get("albumArtist") or item.get("artist")):
            self.artists[artist] += 1
        for label in split_values(item.get("publisher")):
            self.labels[label] += 1
        year = str(item.get("releaseYear") or "")
        if year.isdigit() and year != "0000":
            self.years.append(year)
            self.decades[f"{year[:3]}0s"] += 1
        if rating(item):
            self.ratings.append(rating(item))
        if isinstance(item.get("popularity"), (int, float)):
            self.popularity.append(item["popularity"])
        for topic_type, values in topics.items():
            for key, _ in values:
                self.related[topic_type][key] += 1

    def summary(self, max_artists: int = TOP, max_labels: int = TOP) -> Dict[str, Any]:
        years = sorted(self.years)
        return {
            "albums": self.albums,
            "artists": len(self.artists),
            "firstYear": years[0] if years else "",
            "lastYear": years[-1] if years else "",
            "decades": dict(sorted(self.decades.items())),
            "myRating": avg(self.ratings),
            "popularity": round(avg(self.popularity, 0)) if self.popularity else None,
            "topArtists": weighted(self.artists, self.albums, max_artists),
            "topLabels": weighted(self.labels, self.albums, max_labels),
        }
