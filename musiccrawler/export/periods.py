"""
year.json und decade.json: was die Sammlung über ein Jahr oder ein Jahrzehnt verrät.

Gezählt wird nach releaseYear. Ein Eintrag pro Jahr (bzw. Jahrzehnt) mit Alben, aufsteigend sortiert:

    year / decade   1979 bzw. 1970 (wie in releaseYears.json); Jahre haben dazu "decade"
    totals          albums, share (Anteil an der ganzen Sammlung), artists, labels, countries, cities,
                    myRating (Durchschnitt), popularity (Durchschnitt); Jahrzehnte auch firstYear/lastYear
    years           nur Jahrzehnte: Alben pro Jahr (year, albums, share am Jahrzehnt)
    genres          alle Genres (name = genres.json "name"), albums, share am Jahr/Jahrzehnt
    styles          die häufigsten Styles (periods.max_styles, bei Jahrzehnten periods.decade.max_styles), wie genres
    typicalStyles   Styles, die hier deutlich häufiger sind als in der ganzen Sammlung (lift)
    countries       Länder (bei Jahren alle, bei Jahrzehnten die häufigsten): code (= countries.json "code"), albums, share
    cities          Städte (bei Jahren alle, bei Jahrzehnten die häufigsten): key (= cities.json "key"), name ("London"), country ("UK"), albums, share
    labels          häufigste Labels: name (= publisher.json), albums, share
    artists         häufigste Künstler: name (= albumArtists.json), albums, share
    highlights      die wichtigsten Alben der Sammlung (eigene Bewertung und popularity): albumArtists (Liste), title,
                    releaseYear, myRating, popularity

Den KI-Text (text, textSource) hängt export/period_texts.py an.
"""

from collections import Counter, defaultdict
from dataclasses import dataclass, fields, replace
from typing import Any, Dict, Iterable, List, Optional, Tuple

from ..enrich.topic_ids import album_topics, city_parts, split_values
from .topic_stats import Stats, avg, rating, typical, weighted


@dataclass
class PeriodSettings:
    """Obergrenzen der Listen pro Jahr bzw. Jahrzehnt; 0 heißt: alle."""

    max_styles: int = 15
    max_typical_styles: int = 8
    max_countries: int = 0
    max_cities: int = 0
    max_labels: int = 10
    max_artists: int = 10
    max_highlights: int = 10

    @classmethod
    def from_config(cls, cfg: Dict[str, Any]) -> "PeriodSettings":
        """Grenzen für year.json: export.periods.max_*."""
        return cls().updated(cfg)

    @classmethod
    def decade_from_config(cls, cfg: Dict[str, Any]) -> "PeriodSettings":
        """Grenzen für decade.json: export.periods.decade.max_*, sonst die längeren DECADE_SETTINGS."""
        return DECADE_SETTINGS.updated((cfg or {}).get("decade"))

    def updated(self, cfg: Optional[Dict[str, Any]]) -> "PeriodSettings":
        cfg = cfg or {}
        return replace(self, **{f.name: int(cfg[f.name] or 0) for f in fields(self) if f.name in cfg})


# Ein Jahrzehnt fasst zehn Jahre zusammen, seine Listen dürfen entsprechend länger sein.
DECADE_SETTINGS = PeriodSettings(max_styles=50, max_typical_styles=20, max_countries=25, max_cities=30,
                                 max_labels=30, max_artists=30, max_highlights=10)


def release_year(item: Dict[str, Any]) -> Optional[int]:
    try:
        year = int(str(item.get("releaseYear") or item.get("year") or "").strip()[:4])
    except ValueError:
        return None
    return year if year > 0 else None


def album_score(item: Dict[str, Any]) -> float:
    """Wie sehr ein Album für die Sammlung steht: eigene Bewertung (1-10) und popularity (0-100) gemittelt."""
    values = []
    if rating(item):
        values.append(rating(item) * 10)
    if isinstance(item.get("popularity"), (int, float)):
        values.append(item["popularity"])
    score = sum(values) / len(values) if values else 0
    return score + (5 if item.get("favorite") is True else 0)


def album_ref(item: Dict[str, Any]) -> Dict[str, Any]:
    return {
        # wie library.json "albumArtist" (nicht "artist"); jeder Name = albumArtists.json "name"
        "albumArtists": split_values(item.get("albumArtist") or item.get("artist")),
        "title": item.get("title") or item.get("album") or "",
        "releaseYear": release_year(item),
        "myRating": rating(item),
        "popularity": item.get("popularity") if isinstance(item.get("popularity"), (int, float)) else None,
    }


def favorite_albums(albums: Iterable[Dict[str, Any]], limit: Optional[int]) -> List[Dict[str, Any]]:
    """Die am besten selbst bewerteten Alben (nur bewertete); bei gleicher Bewertung entscheidet popularity."""
    rated = [a for a in albums if rating(a)]
    ordered = sorted(rated, key=lambda a: (-rating(a), -(a.get("popularity") if isinstance(a.get("popularity"), (int, float)) else -1),
                                           str(a.get("title") or "")))
    return [album_ref(a) for a in ordered[:limit]]


def ranked_albums(albums: Iterable[Dict[str, Any]], limit: Optional[int]) -> List[Dict[str, Any]]:
    ordered = sorted(albums, key=lambda a: (-album_score(a), str(a.get("title") or "")))
    return [album_ref(a) for a in ordered[:limit]]


def _cities(counter: Counter, total: int, limit: Optional[int]) -> List[Dict[str, Any]]:
    """Städte mit Name und Land getrennt; key bleibt der Verweis auf cities.json."""
    result = []
    for entry in weighted(counter, total, limit, key="key"):
        name, country = city_parts(entry["key"])
        result.append({"key": entry["key"], "name": name, "country": country, "albums": entry["albums"], "share": entry["share"]})
    return result


def _limit(value: int) -> Optional[int]:
    return value or None


class _Period:
    """Sammelt die Alben eines Jahres oder Jahrzehnts."""

    def __init__(self):
        self.stats = Stats()
        self.items: List[Dict[str, Any]] = []
        self.counts: Dict[str, Counter] = defaultdict(Counter)
        self.years: Counter = Counter()

    def add(self, item: Dict[str, Any], topics: Dict[str, List[Tuple[str, str]]], year: int) -> None:
        self.stats.add(item, {})
        self.items.append(item)
        self.years[year] += 1
        for topic_type, values in topics.items():
            for key in dict.fromkeys(k for k, _ in values):  # pro Album jeden Schlüssel einmal
                self.counts[topic_type][key] += 1


def _entry(period: _Period, total: int, overall: Dict[str, Counter], settings: PeriodSettings) -> Dict[str, Any]:
    stats, n = period.stats, period.stats.albums
    return {
        "totals": {
            "albums": n,
            "share": round(n / total, 4) if total else 0,
            "artists": len(stats.artists),
            "labels": len(stats.labels),
            "countries": len(period.counts["country"]),
            "cities": len(period.counts["city"]),
            "myRating": avg(stats.ratings),
            "popularity": round(avg(stats.popularity, 0)) if stats.popularity else None,
        },
        "genres": weighted(period.counts["genre"], n, None),
        "styles": weighted(period.counts["style"], n, _limit(settings.max_styles)),
        "typicalStyles": typical(period.counts["style"], n, overall["style"], total, settings.max_typical_styles),
        "countries": weighted(period.counts["country"], n, _limit(settings.max_countries), key="code"),
        "cities": _cities(period.counts["city"], n, _limit(settings.max_cities)),
        "labels": weighted(stats.labels, n, _limit(settings.max_labels)),
        "artists": weighted(stats.artists, n, _limit(settings.max_artists)),
        "highlights": ranked_albums(period.items, _limit(settings.max_highlights)),
    }


def build_periods(albums: List[Dict[str, Any]], settings: Optional[PeriodSettings] = None,
                  decade_settings: Optional[PeriodSettings] = None) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, Dict[int, List[Dict[str, Any]]]]]:
    """
    (year.json, decade.json, Alben pro Zeitraum) aus den Alben der Sammlung.

    Die Alben pro Zeitraum ({"year": {1979: [...]}, "decade": {1970: [...]}}) braucht period_texts für den Prompt.
    """
    settings = settings or PeriodSettings()
    decade_settings = decade_settings or DECADE_SETTINGS
    total = len(albums)
    years: Dict[int, _Period] = defaultdict(_Period)
    decades: Dict[int, _Period] = defaultdict(_Period)
    overall: Dict[str, Counter] = defaultdict(Counter)
    for item in albums:
        topics = album_topics(item)
        for topic_type, values in topics.items():
            for key in dict.fromkeys(k for k, _ in values):
                overall[topic_type][key] += 1
        year = release_year(item)
        if year is None:
            continue
        years[year].add(item, topics, year)
        decades[year // 10 * 10].add(item, topics, year)

    year_entries = []
    for year in sorted(years):
        year_entries.append({"year": year, "decade": year // 10 * 10, **_entry(years[year], total, overall, settings)})

    decade_entries = []
    for decade in sorted(decades):
        period = decades[decade]
        entry = {"decade": decade, **_entry(period, total, overall, decade_settings)}
        entry["totals"]["firstYear"] = min(period.years)
        entry["totals"]["lastYear"] = max(period.years)
        n = period.stats.albums
        entry["years"] = [{"year": y, "albums": c, "share": round(c / n, 3)} for y, c in sorted(period.years.items())]
        decade_entries.append(entry)

    items = {"year": {y: p.items for y, p in years.items()}, "decade": {d: p.items for d, p in decades.items()}}
    return year_entries, decade_entries, items
