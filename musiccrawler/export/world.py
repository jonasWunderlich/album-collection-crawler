"""
world.json für die Weltansicht (Globus) der App: ein kompakter Überblick über die ganze Sammlung.

Der Endpunkt liefert die Datei komplett aus, deshalb stehen hier nur Zahlen und Schlüssel, keine Texte,
Bilder, Umrisse oder Konzertorte. Details holt das Frontend über die Schlüssel aus den anderen Dateien:

    totals      Kennzahlen der ganzen Sammlung: albums, artists, labels, countries, cities,
                firstYear, lastYear, myRating, popularity (Durchschnitt), decades
    countries   alle Länder nach Albenzahl: code (= countries.json "code"), iso, name, lat/lon, bounds,
                albums, share, artists, cities (Anzahl Städte)
    cities      Städte zum Einzeichnen, nach Albenzahl, höchstens world.max_cities (0 = alle):
                key (= cities.json "key"), name, country, lat/lon, albums, share. Städte ohne Koordinaten fehlen.
    genres      alle Genres der Sammlung: name (= genres.json "name"), albums, share
    styles      die häufigsten Styles (world.max_styles), wie genres
    labels      die häufigsten Labels (world.max_labels): name (= publisher.json), albums, share
    artists     die häufigsten Künstler (world.max_artists): name (= albumArtists.json), albums, share

"share" ist immer der Anteil an allen Alben der Sammlung.
"""

from collections import Counter
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from ..enrich.topic_ids import album_topics
from .topic_stats import Stats, weighted

COORD_DIGITS = 2  # etwa 1 km, genug für einen Globus


@dataclass
class WorldSettings:
    """Obergrenzen der Listen; 0 heißt: alle."""

    max_cities: int = 2000
    max_styles: int = 50
    max_labels: int = 25
    max_artists: int = 25

    @classmethod
    def from_config(cls, cfg: Dict[str, Any]) -> "WorldSettings":
        defaults = cls()
        return cls(**{f: int(cfg.get(f, getattr(defaults, f)) or 0) for f in defaults.__dataclass_fields__})


def _limit(value: int) -> Optional[int]:
    return value or None


def _coord(value: Any) -> Optional[float]:
    return round(value, COORD_DIGITS) if isinstance(value, (int, float)) else None


def _share(albums: int, total: int, digits: int = 3) -> float:
    return round(albums / total, digits) if total else 0


def _totals(stats: Stats, countries: int, cities: int) -> Dict[str, Any]:
    summary = stats.summary()
    return {
        "albums": stats.albums,
        "artists": len(stats.artists),
        "labels": len(stats.labels),
        "countries": countries,
        "cities": cities,
        **{k: summary[k] for k in ("firstYear", "lastYear", "myRating", "popularity", "decades")},
    }


def _country(entry: Dict[str, Any], total: int) -> Dict[str, Any]:
    return {
        "code": entry["code"],
        "iso": entry.get("iso", ""),
        "name": entry.get("name"),
        "lat": _coord(entry.get("lat")),
        "lon": _coord(entry.get("lon")),
        "bounds": entry.get("bounds"),
        "albums": entry["albums"],
        "share": _share(entry["albums"], total),
        "artists": entry.get("artists", 0),
        "cities": len(entry.get("cities") or []),
    }


def _city(entry: Dict[str, Any], total: int) -> Dict[str, Any]:
    return {
        "key": entry["key"],
        "name": entry.get("name", entry["key"]),
        "country": entry.get("country", ""),
        "lat": _coord(entry["lat"]),
        "lon": _coord(entry["lon"]),
        "albums": entry["albums"],
        "share": _share(entry["albums"], total, 4),
    }


def build_world(albums: List[Dict[str, Any]], topics: Dict[str, List[Dict[str, Any]]],
                settings: Optional[WorldSettings] = None) -> Dict[str, Any]:
    """world.json aus den Alben und den fertigen countries/cities-Einträgen von build_topics()."""
    settings = settings or WorldSettings()
    total = len(albums)
    stats = Stats()
    counts: Dict[str, Counter] = {"genre": Counter(), "style": Counter()}
    for item in albums:
        topics_of_album = album_topics(item)
        stats.add(item, {})
        for topic_type, counter in counts.items():
            for key, _ in topics_of_album[topic_type]:
                counter[key] += 1

    countries = topics.get("country", [])
    all_cities = topics.get("city", [])
    drawable = [c for c in all_cities if c.get("lat") is not None and c.get("lon") is not None]
    return {
        "totals": _totals(stats, len(countries), len(all_cities)),
        "countries": [_country(c, total) for c in countries],
        "cities": [_city(c, total) for c in drawable[:_limit(settings.max_cities)]],
        "genres": weighted(counts["genre"], total, None),
        "styles": weighted(counts["style"], total, _limit(settings.max_styles)),
        "labels": weighted(stats.labels, total, _limit(settings.max_labels)),
        "artists": weighted(stats.artists, total, _limit(settings.max_artists)),
    }
