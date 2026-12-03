"""
genres.json, styles.json, countries.json und cities.json für die App.

Pro Eintrag kommt zusammen, was die Phasen "Genres & Styles" und "Länder & Städte" (enrich/topic.py) gesammelt hat,
und was die eigene Sammlung darüber verrät. Zahlen aus der Sammlung:

    albums, artists, firstYear, lastYear, myRating, popularity (Durchschnitt der Alben), decades
    genres/styles/countries/cities   gewichtet: [{"name": "Post-Punk", "albums": 42, "share": 0.31}]
    typicalStyles                    Styles, die hier deutlich häufiger sind als in der ganzen Sammlung
                                     ("lift" 3.2 = dreimal so häufig), mindestens 3 Alben
    topArtists, topLabels            nach Albenzahl

Wie lang die Listen werden, steht in topic_stats.DEFAULT_LIMITS (Genres ausführlicher, es gibt nur 15) und
lässt sich pro Typ über export.topics.limits in config.json ändern ({"genre": {"max_styles": 100}}, 0 = alle).

Von außen (Wikidata, Wikipedia, Last.fm, Discogs):

    genre/style   description, about, origin (Jahr, Länder), parentGenres, subgenres,
                  lastfmReach, discogsReleases, links, image
                  parentGenres/subgenres nur mit Werten aus der Sammlung, als Link {"type": "style", "name": "Post-Punk"}
                  (Schreibweise der Sammlung, core/genre_pool.py); der Rest als reiner Text unter
                  otherParentGenres/otherSubgenres
    country       code (wie in library.json), iso, flag, name, lat/lon, description, about, scene, links, image
    city          name, country, countryIso, state (Teil nach dem Komma in library.json: "IL", "Greater London"), region, lat/lon, description, about, scene, links, image

Für Karten (country.cities, bounds, outline, boundsSource, city.venues, city.share): siehe export/topic_places.py.
Die Zahlen aus der Sammlung kommen aus export/topic_stats.py.

"about" beginnt bei Orten mit dem Text zur Musikgeschichte ("Music of ...", "Musik in ..."), dann die
Zusammenfassung des Hauptartikels. "scene" sind die bekanntesten Bands, Genres/Szenen, Labels und
Konzertorte des Orts laut Wikidata; Genres/Szenen aus der Sammlung bekommen "type" und "key" für den Link.
"""

from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional, Tuple

from ..core.entities import EntityStore
from ..core.genre_pool import GenrePool
from ..enrich.topic_ids import TOPIC_TYPES, album_state, album_topics, city_parts, flag, iso_code
from . import topic_places as places
from .topic_stats import DEFAULT_LIMITS, ListLimits, Stats, typical, weighted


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


def _genre_links(items: List[Dict[str, Any]], pool: GenrePool, own: str = "") -> Tuple[List[Dict[str, str]], List[str]]:
    """Wikidata-Genres als Links auf genres.json/styles.json, nur wenn es sie in der Sammlung gibt; dazu der Rest als Text."""
    links: List[Dict[str, str]] = []
    rest: List[str] = []
    for item in items:
        if not item:
            continue
        found = next((m for m in (pool.match(item.get(lang)) for lang in ("en", "de") if item.get(lang)) if m), None)
        if found:
            link = {"type": found[0], "name": found[1]}
            if found[1] != own and link not in links:
                links.append(link)
            continue
        name = item.get("en") or item.get("de") or ""
        if name and name not in rest:
            rest.append(name)
    return links, rest


@dataclass
class _Context:
    """Was alle Einträge eines Exports brauchen."""

    album_count: int
    overall: Dict[str, Counter]
    city_names: Dict[str, str]
    cities: places.CityPoints
    city_states: Dict[str, Counter]
    limits: Dict[str, ListLimits]
    pool: GenrePool


def _entry(topic_type: str, key: str, stats: Stats, data: Dict[str, Any], image_base: str, ctx: _Context) -> Dict[str, Any]:
    wd = data.get("wikidata") or {}
    related = stats.related
    related[topic_type].pop(key, None)  # der Eintrag selbst zählt bei seinen eigenen Listen nicht mit
    common = {
        "description": wd.get("description", {}),
        "about": _about(data, topic_type in ("country", "city")),
        "links": _links(data),
        **_image(data, image_base),
    }
    limits = ctx.limits.get(topic_type) or ListLimits()
    own = stats.summary(limits.max_artists, limits.max_labels)
    lists = {
        "genres": weighted(related["genre"], stats.albums),
        "styles": weighted(related["style"], stats.albums, limits.max_styles),
        "typicalStyles": typical(related["style"], stats.albums, ctx.overall["style"], ctx.album_count, limits.max_typical_styles),
    }
    if topic_type in ("genre", "style"):
        return _genre_entry(topic_type, key, wd, data, common, own, lists, related, stats, ctx, limits)
    if topic_type == "country":
        return _country_entry(key, wd, data, common, own, lists, related, stats, ctx)
    return _city_entry(key, wd, data, common, own, lists, stats, ctx)


def _genre_entry(topic_type, key, wd, data, common, own, lists, related, stats, ctx, limits) -> Dict[str, Any]:
    if topic_type == "style":
        own_lists = {"genres": lists["genres"], "relatedStyles": lists["styles"]}
    else:
        own_lists = {"styles": lists["styles"], "typicalStyles": lists["typicalStyles"]}
    parents, other_parents = _genre_links(wd.get("parents", []), ctx.pool, key)
    subgenres, other_subgenres = _genre_links(wd.get("subgenres", []), ctx.pool, key)
    return {
        "name": key,
        **common,
        "origin": {"year": wd.get("inception", ""), "countries": wd.get("origin", [])},
        "parentGenres": parents,
        "otherParentGenres": other_parents,
        "subgenres": subgenres,
        "otherSubgenres": other_subgenres,
        "lastfmReach": (data.get("lastfm") or {}).get("reach"),
        "discogsReleases": (data.get("discogs") or {}).get("releases"),
        **own,
        **own_lists,
        "countries": weighted(related["country"], stats.albums, limits.max_countries, key="code"),
        "cities": ctx.cities.weighted(related["city"], stats.albums, limits.max_cities),
    }


def _country_entry(key, wd, data, common, own, lists, related, stats, ctx) -> Dict[str, Any]:
    iso = wd.get("iso") or iso_code(key)
    cities = ctx.cities.weighted(related["city"], stats.albums, None)  # alle Städte des Landes, für die Länderkarte
    return {
        "code": key,
        "iso": iso,
        "flag": flag(iso),
        "name": wd.get("label") or {"en": key},
        "lat": wd.get("lat"),
        "lon": wd.get("lon"),
        **common,
        "scene": places.scene(data, ctx.pool),
        **own,
        **lists,
        "cities": cities,
        **places.country_map(cities, data),
    }


def _most_common(counter: Optional[Counter]) -> str:
    return counter.most_common(1)[0][0] if counter else ""


def _city_entry(key, wd, data, common, own, lists, stats, ctx) -> Dict[str, Any]:
    country = data.get("country") or city_parts(key)[1]
    venues = places.venues(data)
    return {
        "name": ctx.city_names.get(key, key),
        "key": key,
        "raw": stats.raw,
        "country": country,
        "countryIso": wd.get("countryIso") or iso_code(country),
        "state": _most_common(ctx.city_states.get(key)) or data.get("state", ""),
        "region": wd.get("region") or {},
        "lat": wd.get("lat"),
        "lon": wd.get("lon"),
        "share": round(stats.albums / ctx.album_count, 4) if ctx.album_count else 0,
        **common,
        "scene": places.scene(data, ctx.pool),
        "venues": venues,
        **places.city_map(wd.get("lat"), wd.get("lon"), venues, data),
        **own,
        **lists,
    }


def build_topics(
    albums: List[Dict[str, Any]],
    store: Optional[EntityStore] = None,
    image_prefix: str = "",
    types: Iterable[str] = TOPIC_TYPES,
    limits: Optional[Dict[str, ListLimits]] = None,
) -> Dict[str, List[Dict[str, Any]]]:
    """{"genre": [...], "style": [...], "country": [...], "city": [...]}, jeweils nach Albenzahl sortiert."""
    store = store or EntityStore()
    types = [t for t in types if t in TOPIC_TYPES]
    stats: Dict[str, Dict[str, Stats]] = {t: defaultdict(Stats) for t in TOPIC_TYPES}
    overall: Dict[str, Counter] = defaultdict(Counter)
    city_names: Dict[str, str] = {}
    city_states: Dict[str, Counter] = defaultdict(Counter)
    for item in albums:
        topics = album_topics(item)
        country = (topics["country"] or [("", "")])[0][0]
        for key, raw in topics["city"]:
            city_names.setdefault(key, city_parts(key)[0])
            state = album_state(item, raw, country)
            if state:
                city_states[key][state] += 1
        for topic_type, values in topics.items():
            for key, raw in values:
                overall[topic_type][key] += 1
                entry = stats[topic_type][key]
                entry.add(item, topics)
                if raw not in entry.raw:
                    entry.raw.append(raw)
    ctx = _Context(len(albums), overall, city_names, places.CityPoints(stats["city"], city_names, store), city_states,
                   {**DEFAULT_LIMITS, **(limits or {})}, GenrePool.from_albums(albums))

    result: Dict[str, List[Dict[str, Any]]] = {}
    for topic_type in types:
        index = store.index(topic_type)
        result[topic_type] = [
            _entry(topic_type, key, entry, store.load(topic_type, key) if key in index else {},
                   f"{image_prefix}/{topic_type}/{index[key]['path']}" if image_prefix and key in index else "", ctx)
            for key, entry in sorted(stats[topic_type].items(), key=lambda kv: (-kv[1].albums, kv[0].lower()))
        ]
    return result
