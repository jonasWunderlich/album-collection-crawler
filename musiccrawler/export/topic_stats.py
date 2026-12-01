"""
Was die eigene Sammlung über ein Genre, einen Style, ein Land oder eine Stadt verrät.

    Stats          zählt pro Eintrag Alben, Künstler, Labels, Jahre, Bewertungen und verwandte Themen
    weighted()     [{"name": "Post-Punk", "albums": 42, "share": 0.31}]
    typical()      Styles, die hier deutlich häufiger sind als in der ganzen Sammlung ("lift")
"""

from collections import Counter, defaultdict
from typing import Any, Dict, List, Optional

from ..enrich.topic_ids import split_values

TOP = 10
TYPICAL_MIN_ALBUMS = 3


def rating(item: Dict[str, Any]) -> Optional[int]:
    try:
        value = int(str(item.get("rating")).strip())
    except (TypeError, ValueError):
        return None
    return value if value > 0 else None


def avg(values: List[float], digits: int = 1) -> Optional[float]:
    return round(sum(values) / len(values), digits) if values else None


def weighted(counter: Counter, total: int, limit: int = TOP, key: str = "name") -> List[Dict[str, Any]]:
    return [{key: name, "albums": n, "share": round(n / total, 3)} for name, n in counter.most_common(limit)] if total else []


def typical(counter: Counter, total: int, overall: Counter, overall_total: int, limit: int = 8) -> List[Dict[str, Any]]:
    """Was hier deutlich häufiger vorkommt als in der ganzen Sammlung."""
    result = []
    for name, n in counter.items():
        if n < TYPICAL_MIN_ALBUMS or not overall.get(name):
            continue
        lift = (n / total) / (overall[name] / overall_total)
        if lift >= 1.5:
            result.append({"name": name, "albums": n, "lift": round(lift, 1)})
    return sorted(result, key=lambda r: (-r["lift"], -r["albums"]))[:limit]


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

    def summary(self) -> Dict[str, Any]:
        years = sorted(self.years)
        return {
            "albums": self.albums,
            "artists": len(self.artists),
            "firstYear": years[0] if years else "",
            "lastYear": years[-1] if years else "",
            "decades": dict(sorted(self.decades.items())),
            "myRating": avg(self.ratings),
            "popularity": round(avg(self.popularity, 0)) if self.popularity else None,
            "topArtists": weighted(self.artists, self.albums),
            "topLabels": weighted(self.labels, self.albums),
        }
