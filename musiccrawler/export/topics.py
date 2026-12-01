"""
genres.json, styles.json, countries.json und cities.json für die App.

Pro Eintrag kommt zusammen, was die Phase "Genres, Styles & Orte" (enrich/topic.py) gesammelt hat,
und was die eigene Sammlung darüber verrät. Zahlen aus der Sammlung:

    albums, artists, firstYear, lastYear, myRating, popularity (Durchschnitt der Alben), decades
    genres/styles/countries/cities   gewichtet: [{"name": "Post-Punk", "albums": 42, "share": 0.31}]
    typicalStyles                    Styles, die hier deutlich häufiger sind als in der ganzen Sammlung
                                     ("lift" 3.2 = dreimal so häufig), mindestens 3 Alben
    topArtists, topLabels            nach Albenzahl

Von außen (Wikidata, Wikipedia, Last.fm, Discogs):

    genre/style   description, about, origin (Jahr, Länder), parentGenres, subgenres,
                  lastfmReach, discogsReleases, links, image
    country       code (wie in library.json), iso, flag, name, lat/lon, description, about, scene, links, image
    city          name, country, countryIso, region, lat/lon, description, about, scene, links, image

Für Karten:

    country.cities   alle Städte des Landes: {"name", "key" (= cities.json key, für den Link), "lat", "lon", "albums", "share"}
    country.bounds   Kartenausschnitt um diese Städte, [[süd, west], [nord, ost]]
    city.venues      Konzertorte mit lat/lon, opened/closed, historic (geschlossen) – Quelle Wikidata und MusicBrainz
    city.bounds      Ausschnitt um Stadt und Konzertorte
    city.share       Anteil der Stadt an der ganzen Sammlung (Weltkarte: cities.json mit lat/lon/albums/share)

"about" beginnt bei Orten mit dem Text zur Musikgeschichte ("Music of ...", "Musik in ..."), dann die
Zusammenfassung des Hauptartikels. "scene" sind die bekanntesten Bands, Genres/Szenen, Labels und
Konzertorte des Orts laut Wikidata.
"""

from collections import Counter, defaultdict
from typing import Any, Dict, Iterable, List, Optional

from ..core.entities import EntityStore
from ..enrich.topic import TOPIC_TYPES, album_topics, flag, iso_code, split_values

TOP = 10
TYPICAL_MIN_ALBUMS = 3


def _rating(item: Dict[str, Any]) -> Optional[int]:
    try:
        value = int(str(item.get("rating")).strip())
    except (TypeError, ValueError):
        return None
    return value if value > 0 else None


def _avg(values: List[float], digits: int = 1) -> Optional[float]:
    return round(sum(values) / len(values), digits) if values else None


def _weighted(counter: Counter, total: int, limit: int = TOP, key: str = "name") -> List[Dict[str, Any]]:
    return [{key: name, "albums": n, "share": round(n / total, 3)} for name, n in counter.most_common(limit)] if total else []


def _typical(counter: Counter, total: int, overall: Counter, overall_total: int, limit: int = 8) -> List[Dict[str, Any]]:
    """Was hier deutlich häufiger vorkommt als in der ganzen Sammlung."""
    result = []
    for name, n in counter.items():
        if n < TYPICAL_MIN_ALBUMS or not overall.get(name):
            continue
        lift = (n / total) / (overall[name] / overall_total)
        if lift >= 1.5:
            result.append({"name": name, "albums": n, "lift": round(lift, 1)})
    return sorted(result, key=lambda r: (-r["lift"], -r["albums"]))[:limit]


class _Stats:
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
        if _rating(item):
            self.ratings.append(_rating(item))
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
            "myRating": _avg(self.ratings),
            "popularity": round(_avg(self.popularity, 0)) if self.popularity else None,
            "topArtists": _weighted(self.artists, self.albums),
            "topLabels": _weighted(self.labels, self.albums),
        }


def _about(data: Dict[str, Any], place: bool) -> List[Dict[str, Any]]:
    """Texte: bei Orten zuerst die Musikgeschichte (ganz), dann die Hauptartikel (Zusammenfassung)."""
    texts = [t for t in data.get("texts", []) if t.get("text")]
    if place:
        texts = sorted(texts, key=lambda t: t.get("kind") != "music")
    result = []
    for t in texts:
        short = place and t.get("kind") != "music"
        text = (t.get("summary") or t["text"].split("\n\n")[0]) if short else t["text"]
        result.append({"portal": t.get("source", ""), "lang": t.get("lang", ""), "title": t.get("title", ""), "url": t.get("url", ""),
                       "text": text, "license": t.get("license", ""), "musicHistory": t.get("kind") == "music"})
    return result


def _links(data: Dict[str, Any]) -> List[Dict[str, str]]:
    seen, result = set(), []
    for link in data.get("links", []):
        if link.get("url") and link["url"] not in seen:
            seen.add(link["url"])
            result.append({"portal": link.get("type") or link.get("source", ""), "url": link["url"]})
    return result


def _image(data: Dict[str, Any], base: str) -> Dict[str, str]:
    image = next((img for img in data.get("images", []) if img.get("file")), None)
    return {"image": f"{base}/{image['file']}" if image and base else "", "imageUrl": image["url"] if image else ""}


def _names(items: List[Dict[str, Any]], lang: str = "en") -> List[str]:
    return [i.get(lang) or i.get("en") or i.get("de") or "" for i in items if i]


def _scene(data: Dict[str, Any]) -> Dict[str, List[Dict[str, Any]]]:
    return {part: [{"name": e["label"].get("en") or e["label"].get("de"), "nameDe": e["label"].get("de", ""), "wikidata": e["id"]} for e in entries]
            for part, entries in (data.get("scene") or {}).items()}


def _place(key: str, city_names: Dict[str, str], data: Dict[str, Any]) -> Dict[str, Any]:
    wd = data.get("wikidata") or {}
    return {"name": city_names.get(key, key), "key": key, "lat": wd.get("lat"), "lon": wd.get("lon")}


def _venues(data: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Konzertorte für die Stadtkarte; historic = geschlossen ("closed" "?" = Jahr unbekannt)."""
    fields = ("name", "nameDe", "lat", "lon", "opened", "closed", "historic", "type", "wikidata", "musicbrainz")
    return [{f: v.get(f, "") for f in fields} for v in data.get("venues", []) if v.get("lat") is not None]


def _bounds(points: List[Any], pad: float = 0.0) -> Optional[List[List[float]]]:
    """Kartenausschnitt [[süd, west], [nord, ost]] um alle Punkte mit Koordinaten (Leaflet: fitBounds)."""
    points = [(lat, lon) for lat, lon in points if lat is not None and lon is not None]
    if not points:
        return None
    lats, lons = [p[0] for p in points], [p[1] for p in points]
    return [[round(min(lats) - pad, 4), round(min(lons) - pad, 4)], [round(max(lats) + pad, 4), round(max(lons) + pad, 4)]]


def build_topics(
    albums: List[Dict[str, Any]],
    store: Optional[EntityStore] = None,
    image_prefix: str = "",
    types: Iterable[str] = TOPIC_TYPES,
) -> Dict[str, List[Dict[str, Any]]]:
    """{"genre": [...], "style": [...], "country": [...], "city": [...]}, jeweils nach Albenzahl sortiert."""
    store = store or EntityStore()
    types = [t for t in types if t in TOPIC_TYPES]
    stats: Dict[str, Dict[str, _Stats]] = {t: defaultdict(_Stats) for t in TOPIC_TYPES}
    overall: Dict[str, Counter] = defaultdict(Counter)
    city_names: Dict[str, str] = {}
    per_album = []
    for item in albums:
        topics = album_topics(item)
        for key, raw in topics["city"]:
            city_names.setdefault(key, key.rsplit(", ", 1)[0] if ", " in key else key)
        per_album.append((item, topics))
    for item, topics in per_album:
        for topic_type, values in topics.items():
            for key, raw in values:
                overall[topic_type][key] += 1
                entry = stats[topic_type][key]
                entry.add(item, topics)
                if raw not in entry.raw:
                    entry.raw.append(raw)
    totals = {t: len(albums) for t in TOPIC_TYPES}
    city_index = store.index("city")
    places = {key: _place(key, city_names, store.load("city", key) if key in city_index else {}) for key in stats["city"]}

    def cities(counter: Counter, total: int, limit: Optional[int] = TOP) -> List[Dict[str, Any]]:
        """Städte für Listen und Karten: Name, Schlüssel (für den Link), Koordinaten, Gewichtung."""
        return [{**places.get(key, {"name": key, "key": key, "lat": None, "lon": None}), "albums": n, "share": round(n / total, 3)}
                for key, n in counter.most_common(limit)] if total else []

    result: Dict[str, List[Dict[str, Any]]] = {}
    for topic_type in types:
        index = store.index(topic_type)
        entries = []
        for key, entry in sorted(stats[topic_type].items(), key=lambda kv: (-kv[1].albums, kv[0].lower())):
            data = store.load(topic_type, key) if key in index else {}
            wd = data.get("wikidata") or {}
            base = f"{image_prefix}/{topic_type}/{index[key]['path']}" if image_prefix and key in index else ""
            own = entry.summary()
            related = entry.related
            # der Eintrag selbst zählt bei seinen eigenen Listen nicht mit
            related[topic_type].pop(key, None)
            weighted = {
                "genres": _weighted(related["genre"], entry.albums),
                "styles": _weighted(related["style"], entry.albums, 15),
                "typicalStyles": _typical(related["style"], entry.albums, overall["style"], totals["style"]),
            }
            common = {
                "description": wd.get("description", {}),
                "about": _about(data, topic_type in ("country", "city")),
                "links": _links(data),
                **_image(data, base),
            }
            if topic_type in ("genre", "style"):
                parents = _names(wd.get("parents", []))
                item = {
                    "name": key,
                    **common,
                    "origin": {"year": wd.get("inception", ""), "countries": wd.get("origin", [])},
                    "parentGenres": parents,
                    "subgenres": _names(wd.get("subgenres", [])),
                    "lastfmReach": (data.get("lastfm") or {}).get("reach"),
                    "discogsReleases": (data.get("discogs") or {}).get("releases"),
                    **own,
                    **({"genres": weighted["genres"], "relatedStyles": weighted["styles"]} if topic_type == "style" else {"styles": weighted["styles"]}),
                    "countries": _weighted(related["country"], entry.albums, key="code"),
                    "cities": cities(related["city"], entry.albums),
                }
            elif topic_type == "country":
                iso = wd.get("iso") or iso_code(key)
                item = {
                    "code": key,
                    "iso": iso,
                    "flag": flag(iso),
                    "name": wd.get("label") or {"en": key},
                    "lat": wd.get("lat"),
                    "lon": wd.get("lon"),
                    **common,
                    "scene": _scene(data),
                    **own,
                    **weighted,
                    # alle Städte des Landes, für die Länderkarte
                    "cities": (country_cities := cities(related["city"], entry.albums, None)),
                    "bounds": _bounds([(c["lat"], c["lon"]) for c in country_cities]),
                }
            else:
                item = {
                    "name": city_names.get(key, key),
                    "key": key,
                    "raw": entry.raw,
                    "country": data.get("country") or (key.rsplit(", ", 1)[1] if ", " in key else ""),
                    "countryIso": wd.get("countryIso") or iso_code(data.get("country") or (key.rsplit(", ", 1)[1] if ", " in key else "")),
                    "region": wd.get("region") or {},
                    "lat": wd.get("lat"),
                    "lon": wd.get("lon"),
                    "share": round(entry.albums / len(albums), 4) if albums else 0,
                    **common,
                    "scene": _scene(data),
                    "venues": (venues := _venues(data)),
                    "bounds": _bounds([(wd.get("lat"), wd.get("lon"))] + [(v["lat"], v["lon"]) for v in venues], pad=0.02),
                    **own,
                    **weighted,
                }
            entries.append(item)
        result[topic_type] = entries
    return result
