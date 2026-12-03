"""
Welche Genres, Styles, Länder und Städte es in der Sammlung gibt, und wie sie heißen.

Schlüssel wie in library.json; Städte bekommen das Land dazu, damit gleichnamige Orte getrennt bleiben:

    "Manchester" in einem UK-Album   -> "Manchester, UK"
    "Los Angeles, CA" in einem US-Album -> "Los Angeles, US" (eine Stadt mit beiden Schreibweisen)

Der Teil nach dem Komma ("CA", "Greater London") fällt aus dem Schlüssel heraus (core/cities.py), bleibt aber als
TopicRef.state erhalten: Hinweis, welcher gleichnamige Ort gemeint ist.

Gebraucht vom Crawler (enrich/topic.py) und vom Export (export/topics.py).
"""

import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Tuple

from ..core.cities import split_city
from ..core.genres import sort_genres

TOPIC_TYPES = ("genre", "style", "country", "city")

# Länder-Codes aus library.json, die kein ISO-3166-Code sind
COUNTRY_CODES = {"UK": "GB", "EN": "GB", "UK & EUROPE": "GB"}


@dataclass
class TopicRef:
    """Ein Genre, Style, Land oder eine Stadt aus library.json."""

    type: str  # genre, style, country, city
    name: str  # Schlüssel: wie in library.json, bei Städten "Stadt, Land"
    raw: List[str] = field(default_factory=list)  # Schreibweisen in library.json
    albums: List[str] = field(default_factory=list)  # log_keys, neueste zuerst
    country: str = ""  # bei Städten: Land der meisten Alben
    city: str = ""  # bei Städten: nur der Stadtname ("London"), so geht er in alle Abfragen
    state: str = ""  # bei Städten: häufigster Teil nach dem Komma ("IL", "Greater London"), sonst ""


def iso_code(code: str) -> str:
    """Länder-Code aus library.json -> ISO 3166-1 alpha-2 ('UK' -> 'GB'); '' wenn es keiner ist."""
    code = (code or "").strip().upper()
    code = COUNTRY_CODES.get(code, code)
    return code if re.fullmatch(r"[A-Z]{2}", code) else ""


def flag(iso: str) -> str:
    """'GB' -> 🇬🇧"""
    return "".join(chr(0x1F1E6 + ord(c) - ord("A")) for c in iso) if re.fullmatch(r"[A-Z]{2}", iso or "") else ""


def split_values(value: Any) -> List[str]:
    if isinstance(value, list):
        return [str(v).strip() for v in value if v and str(v).strip()]
    return [v.strip() for v in str(value or "").split(",") if v.strip()]


def city_key(city: str, country: str) -> Tuple[str, str]:
    """('Los Angeles, CA', 'US') -> ('Los Angeles, US', 'Los Angeles'): Schlüssel und Anzeigename."""
    name = split_city(city, country)[0]  # wie bisher: alles nach dem ersten Komma fällt weg
    return (f"{name}, {country}" if country else name), name


def city_parts(key: str) -> Tuple[str, str]:
    """'London, UK' -> ('London', 'UK'): Anzeigename und Land aus dem Stadt-Schlüssel (ohne Land: ('London', ''))."""
    name, _, country = key.rpartition(", ")
    return (name, country) if name else (key, "")


def album_topics(album: Dict[str, Any]) -> Dict[str, List[Tuple[str, str]]]:
    """(Schlüssel, Schreibweise) pro Attribut eines Albums (normalisiert oder roh aus library.json)."""
    raw = album.get("raw") or album
    countries = split_values(raw.get("country"))
    country = countries[0] if countries else ""
    cities = raw.get("city")
    cities = [c for c in cities if c] if isinstance(cities, list) else ([cities] if cities else [])
    genres, styles = sort_genres(raw.get("genre"), raw.get("style"))  # nur Discogs-Hauptgenres sind Genres
    return {
        "genre": [(g, g) for g in genres],
        "style": [(s, s) for s in styles],
        "country": [(c, c) for c in countries],
        "city": [(city_key(str(c).strip(), country)[0], str(c).strip()) for c in cities if str(c).strip()],
    }


def city_query(ref: TopicRef) -> str:
    """Stadtname für Abfragen (Wikidata, Nominatim, Overpass ...): ohne state und Land; der state ist nur Hinweis."""
    return ref.city or ref.name.split(",")[0].strip()


def album_state(album: Dict[str, Any], raw_city: str, country: str) -> str:
    """state der Stadt: aus der Schreibweise ("Chicago, IL", "London, Greater London") oder dem Feld state (schon normalisiert)."""
    raw = album.get("raw") or album
    return split_city(raw_city, country)[1] or str(raw.get("state") or "").strip()


def collect_topics(albums: Iterable[Dict[str, Any]], types: Iterable[str] = TOPIC_TYPES, names: Optional[Iterable[str]] = None) -> List[TopicRef]:
    """Alle Themen der Alben in deren Reihenfolge (neueste zuerst, wenn die Alben so sortiert sind)."""
    wanted = set(types)
    wanted_names = set(names) if names else None
    refs: Dict[Tuple[str, str], TopicRef] = {}
    countries: Dict[str, Counter] = {}
    states: Dict[str, Counter] = {}
    for album in albums:
        topics = album_topics(album)
        album_country = (topics["country"] or [("", "")])[0][0]
        for topic_type in TOPIC_TYPES:
            if topic_type not in wanted:
                continue
            for key, raw_name in topics[topic_type]:
                if wanted_names is not None and key not in wanted_names and raw_name not in wanted_names:
                    continue
                ref = refs.setdefault((topic_type, key), TopicRef(topic_type, key))
                if topic_type == "city" and not ref.city:
                    ref.city = city_key(raw_name, album_country)[1]
                if raw_name not in ref.raw:
                    ref.raw.append(raw_name)
                log_key = album.get("log_key", "")
                if log_key and log_key not in ref.albums:
                    ref.albums.append(log_key)
                if topic_type == "city" and album_country:
                    countries.setdefault(key, Counter())[album_country] += 1
                if topic_type == "city":
                    state = album_state(album, raw_name, album_country)
                    if state:
                        states.setdefault(key, Counter())[state] += 1
    for (topic_type, key), ref in refs.items():
        if topic_type == "city" and key in countries:
            ref.country = countries[key].most_common(1)[0][0]
        if topic_type == "city" and key in states:
            ref.state = states[key].most_common(1)[0][0]
    return list(refs.values())
