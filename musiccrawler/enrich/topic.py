"""
Genres, Styles, Länder und Städte ("Themen").

Wie Künstler und Labels (enrich/entity.py) bekommt jeder Wert der Album-Attribute
genre, style, country und city einen Ordner unter entities/<attribut>/... mit entity.json.

Schritte in dieser Reihenfolge, jeder nutzt die Ergebnisse der vorherigen:

    wikidata   Eintrag finden und Fakten holen:
                 genre/style  über MusicBrainz-Genres (Wikidata P8052), sonst die Wikidata-Suche;
                              Entstehungsjahr, Herkunftsland, Obergenres, Untergenres
                 country      über den ISO-Code (P297); Koordinaten
                 city         Wikidata-Suche, passend zum Land der Alben; Koordinaten, Land, Region
    wikipedia  Artikel (de/en); bei Ländern und Städten zusätzlich die Musikgeschichte des Orts:
               "Music of ..." (en) und "Musik in ..." (de), falls es sie gibt
    scene      nur Länder und Städte: was den Ort musikalisch ausmacht, aus Wikidata, nach Bekanntheit:
               Bands, die hier gegründet wurden, Genres/Szenen von hier, Labels mit Sitz hier, Konzertorte
    venues     nur Städte: Konzertorte mit Koordinaten, bestehende und geschlossene, für die Karte
               (Wikidata und MusicBrainz-Places der Area, zusammengeführt)
    lastfm     Reichweite und Beschreibung des Tags (nur genre/style, braucht API-Key)
    discogs    Anzahl der Releases mit diesem Genre/Style (nur genre/style, braucht DISCOGS_TOKEN)
    images     ein Bild herunterladen (webp)

Namen, die sich nicht eindeutig zuordnen lassen, stehen in topic_overrides.json:

    {"style": {"Indie": "Q11366", "Experimental": ""}, "city": {"Portland, US": "Q6106"}}

Eine leere ID heißt: nicht suchen. Wiederholt wird wie überall nach retryAfterDays.
"""

import datetime
import json
import logging
import re
import threading
from collections import Counter
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from ..core.entities import EntityStore
from ..core.images import image_download_url, save_webp
from ..core.run_control import Phase, run_parallel
from ..sources import discogs, lastfm, musicbrainz, wikidata, wikipedia
from ..sources.http import fetch_bytes_or_none
from .entity import set_images, set_links, set_texts
from .step_status import StepSwitch, error_status, is_due, is_not_found_error, result_status, retry_after_days, status_map, step_record, today

log = logging.getLogger(__name__)

TOPIC_TYPES = ("genre", "style", "country", "city")
STEPS = ("wikidata", "wikipedia", "scene", "venues", "lastfm", "discogs", "images")
GENRE_ONLY_STEPS = {"lastfm", "discogs"}
PLACE_ONLY_STEPS = {"scene"}
CITY_ONLY_STEPS = {"venues"}
VENUE_MAX_KM = 40  # weiter entfernte Treffer gehören nicht zur Stadt (falsche Zuordnung)

# Länder-Codes aus library.json, die kein ISO-3166-Code sind
COUNTRY_CODES = {"UK": "GB", "EN": "GB", "UK & EUROPE": "GB"}

# Woran man in der Wikidata-Suche einen Musikstil erkennt (Kurzbeschreibung)
GENRE_WORDS = ("genre", "music", "musik", "style", "stil")

SAVE_INDEX_EVERY = 25
MB_GENRE_CACHE_DAYS = 90


@dataclass
class TopicRef:
    """Ein Genre, Style, Land oder eine Stadt aus library.json."""

    type: str  # genre, style, country, city
    name: str  # Schlüssel: wie in library.json, bei Städten "Stadt, Land"
    raw: List[str] = field(default_factory=list)  # Schreibweisen in library.json
    albums: List[str] = field(default_factory=list)  # log_keys, neueste zuerst
    country: str = ""  # bei Städten: Land der meisten Alben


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
    name = city.split(",")[0].strip()
    return (f"{name}, {country}" if country else name), name


def album_topics(album: Dict[str, Any]) -> Dict[str, List[Tuple[str, str]]]:
    """(Schlüssel, Schreibweise) pro Attribut eines Albums (normalisiert oder roh aus library.json)."""
    raw = album.get("raw") or album
    countries = split_values(raw.get("country"))
    country = countries[0] if countries else ""
    cities = raw.get("city")
    cities = [c for c in cities if c] if isinstance(cities, list) else ([cities] if cities else [])
    return {
        "genre": [(g, g) for g in split_values(raw.get("genre"))],
        "style": [(s, s) for s in split_values(raw.get("style"))],
        "country": [(c, c) for c in countries],
        "city": [(city_key(str(c).strip(), country)[0], str(c).strip()) for c in cities if str(c).strip()],
    }


def collect_topics(albums: Iterable[Dict[str, Any]], types: Iterable[str] = TOPIC_TYPES, names: Optional[Iterable[str]] = None) -> List[TopicRef]:
    """Alle Themen der Alben in deren Reihenfolge (neueste zuerst, wenn die Alben so sortiert sind)."""
    wanted = set(types)
    wanted_names = set(names) if names else None
    refs: Dict[Tuple[str, str], TopicRef] = {}
    countries: Dict[str, Counter] = {}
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
                if raw_name not in ref.raw:
                    ref.raw.append(raw_name)
                log_key = album.get("log_key", "")
                if log_key and log_key not in ref.albums:
                    ref.albums.append(log_key)
                if topic_type == "city" and album_country:
                    countries.setdefault(key, Counter())[album_country] += 1
    for (topic_type, key), ref in refs.items():
        if topic_type == "city" and key in countries:
            ref.country = countries[key].most_common(1)[0][0]
    return list(refs.values())


@dataclass(frozen=True)
class TopicSettings:
    """Einstellungen aus config.json -> topics."""

    steps: Dict[str, StepSwitch]
    types: Tuple[str, ...] = TOPIC_TYPES
    languages: Tuple[str, ...] = ("en", "de")
    max_images: int = 1
    max_subgenres: int = 30
    overrides_file: str = "topic_overrides.json"

    @classmethod
    def from_config(cls, config: Dict[str, Any], crawlers_enabled: bool = True) -> "TopicSettings":
        cfg = config.get("topics", {})
        enabled = crawlers_enabled and cfg.get("enabled", True)
        languages = cfg.get("languages") or config.get("entities", {}).get("languages") or ("en", "de")
        return cls(
            steps={name: StepSwitch.from_config(cfg.get(name, {}), enabled, retry_after_days(config)) for name in STEPS},
            types=tuple(cfg.get("types", TOPIC_TYPES)),
            languages=tuple(languages),
            max_images=cfg.get("max_images", 1),
            max_subgenres=cfg.get("max_subgenres", 30),
            overrides_file=cfg.get("overrides_file", "topic_overrides.json"),
        )

    @property
    def any_enabled(self) -> bool:
        return any(step.enabled for step in self.steps.values())

    def adjusted(self, only_steps: Optional[Iterable[str]] = None, full: bool = False, refresh_after_days: int = 0, retry_not_found: bool = False) -> "TopicSettings":
        """Kopie mit Änderungen von der Kommandozeile (crawl_entities.py)."""
        only = set(only_steps or STEPS)
        steps = {}
        for name, switch in self.steps.items():
            switch = replace(switch, enabled=switch.enabled and name in only)
            if full:
                switch = replace(switch, full=True)
            if refresh_after_days:
                switch = replace(switch, refresh_after_days=refresh_after_days)
            if retry_not_found:
                switch = replace(switch, retry_after_days=0)
            steps[name] = switch
        return replace(self, steps=steps)


def load_overrides(path: Path) -> Dict[str, Dict[str, str]]:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        log.error("Fehler beim Laden von %s: %s", path, exc)
        return {}


def _norm_genre(name: str) -> str:
    """'Post-Punk' und 'post punk' sind dasselbe; '&' = 'and'."""
    return re.sub(r"[^a-z0-9]+", "", (name or "").lower().replace("&", "and"))


def _norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (name or "").lower().replace("the ", ""))


def distance_km(a: Tuple[float, float], b: Tuple[float, float]) -> float:
    """Entfernung zweier Punkte (Breite, Länge) in km."""
    import math
    lat1, lon1, lat2, lon2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(h))


class TopicEnricher:
    """Führt die Schritte für ein Genre, einen Style, ein Land oder eine Stadt aus."""

    def __init__(self, settings: TopicSettings, store: EntityStore, overrides: Optional[Dict[str, Dict[str, str]]] = None):
        self.settings = settings
        self.store = store
        self.overrides = overrides if overrides is not None else load_overrides(Path(settings.overrides_file))
        self._steps: Dict[str, Callable[[TopicRef, Dict[str, Any]], Optional[bool]]] = {
            "wikidata": self._wikidata,
            "wikipedia": self._wikipedia,
            "scene": self._scene,
            "venues": self._venues,
            "lastfm": self._lastfm,
            "discogs": self._discogs,
            "images": self._images,
        }
        self._mb_genres: Optional[Dict[str, str]] = None
        self._mb_lock = threading.Lock()  # die Genreliste nur einmal laden, auch mit mehreren Workern
        self._country_qids: Dict[str, str] = {}

    # ── Ablauf ────────────────────────────────────────────────────────────

    def due_steps(self, ref: TopicRef, data: Dict[str, Any]) -> List[str]:
        status = data.get("status") if isinstance(data.get("status"), dict) else {}
        return [
            name
            for name in STEPS
            if not (name in GENRE_ONLY_STEPS and ref.type not in ("genre", "style"))
            and not (name in PLACE_ONLY_STEPS and ref.type not in ("country", "city"))
            and not (name in CITY_ONLY_STEPS and ref.type != "city")
            and is_due(self.settings.steps[name], status.get(name))
        ]

    def enrich(self, ref: TopicRef) -> bool:
        """Führt alle fälligen Schritte aus. True, wenn entity.json neu geschrieben wurde."""
        data = self.store.load(ref.type, ref.name)
        due = self.due_steps(ref, data)
        changed = data.get("raw") != ref.raw or data.get("album_count") != len(ref.albums) or data.get("country", "") != ref.country
        if not due and not changed:
            return False

        data.update({"name": ref.name, "type": ref.type, "raw": ref.raw, "album_count": len(ref.albums)})
        if ref.type == "city":
            data["country"] = ref.country
        data.setdefault("ids", {})
        status = status_map(data)
        for name in STEPS:
            if name not in due:
                continue
            try:
                found = self._steps[name](ref, data)
            except Exception as exc:
                if is_not_found_error(exc):
                    status[name] = result_status(False)
                    changed = True
                    continue
                log.warning("  ✗ %s für %s fehlgeschlagen: %s", name, ref.name, exc)
                status[name] = error_status(exc)
                changed = True
                continue
            if found is not None:
                status[name] = result_status(found)
                changed = True
            if name == "wikidata" and found:
                # neuer Wikidata-Eintrag: Schritte, die mangels Grundlage nichts fanden, gleich erneut versuchen
                for later in ("wikipedia", "scene", "venues", "images"):
                    if (step_record(status.get(later)) or {}).get("status") == "not_found":
                        del status[later]
                due = list(dict.fromkeys(due + self.due_steps(ref, data)))

        if not changed:
            return False
        found_steps = [name for name, s in status.items() if (step_record(s) or {}).get("status") == "found"]
        self.store.save(ref.type, ref.name, data, summary={"albums": len(ref.albums), "found": found_steps, "checked": today()})
        return True

    def _checked(self, data: Dict[str, Any], step: str) -> Optional[bool]:
        status = (step_record((data.get("status") or {}).get(step)) or {}).get("status")
        return False if status in ("found", "not_found") else None

    # ── Wikidata: Eintrag finden ──────────────────────────────────────────

    def _override(self, ref: TopicRef) -> Optional[str]:
        """QID aus topic_overrides.json; '' = bewusst keiner; None = nicht festgelegt."""
        by_type = self.overrides.get(ref.type) or {}
        for name in [ref.name] + ref.raw:
            if name in by_type:
                return by_type[name] or ""
        return None

    def _musicbrainz_genres(self) -> Dict[str, str]:
        """Name (normalisiert) -> MBID aller MusicBrainz-Genres, zwischengespeichert für MB_GENRE_CACHE_DAYS."""
        with self._mb_lock:
            return self._load_musicbrainz_genres()

    def _load_musicbrainz_genres(self) -> Dict[str, str]:
        if self._mb_genres is None:
            cache = self.store.base_dir / "_cache" / "musicbrainz_genres.json"
            genres = None
            if cache.exists():
                age = (datetime.date.today() - datetime.date.fromtimestamp(cache.stat().st_mtime)).days
                if age < MB_GENRE_CACHE_DAYS:
                    genres = json.loads(cache.read_text(encoding="utf-8"))
            if genres is None:
                genres = musicbrainz.all_genres()
                if genres:
                    cache.parent.mkdir(parents=True, exist_ok=True)
                    cache.write_text(json.dumps(genres, ensure_ascii=False), encoding="utf-8")
            self._mb_genres = {_norm_genre(g["name"]): g["id"] for g in genres or []}
        return self._mb_genres

    def _country_qid(self, code: str) -> str:
        iso = iso_code(code)
        if iso and iso not in self._country_qids:
            self._country_qids[iso] = wikidata.find_by_property("P297", iso)
        return self._country_qids.get(iso, "")

    def _resolve_genre(self, ref: TopicRef, data: Dict[str, Any]) -> Tuple[str, str]:
        mbid = self._musicbrainz_genres().get(_norm_genre(ref.name))
        if mbid:
            data["ids"]["musicbrainz"] = mbid
            qid = wikidata.find_by_property("P8052", mbid)
            if qid:
                return qid, "musicbrainz"
        for candidate in wikidata.search(ref.name):
            if _norm_genre(candidate["label"]) == _norm_genre(ref.name) and any(w in candidate["description"].lower() for w in GENRE_WORDS):
                return candidate["id"], "search"
        return "", ""

    def _resolve_city(self, ref: TopicRef) -> Tuple[str, str]:
        name = ref.name.split(",")[0].strip()
        country_qid = self._country_qid(ref.country) if ref.country else ""
        candidates = [c["id"] for c in wikidata.search(name)]
        entities = wikidata.fetch_entities(candidates, props="claims") if candidates else {}
        for qid in candidates:
            entity = entities.get(qid) or {}
            if not wikidata.coordinates(entity):
                continue
            if country_qid and country_qid not in wikidata.claim_ids(entity, "P17"):
                continue
            return qid, "search"
        return "", ""

    def _resolve(self, ref: TopicRef, data: Dict[str, Any]) -> Tuple[str, str]:
        override = self._override(ref)
        if override is not None:
            return override, "override"
        if data["ids"].get("wikidata"):
            return data["ids"]["wikidata"], (data.get("wikidata") or {}).get("matched_by", "")
        if ref.type in ("genre", "style"):
            return self._resolve_genre(ref, data)
        if ref.type == "country":
            return self._country_qid(ref.name), "iso"
        return self._resolve_city(ref)

    # ── Wikidata: Fakten ──────────────────────────────────────────────────

    def _labels(self, ids: List[str]) -> Dict[str, Dict[str, Any]]:
        return wikidata.fetch_entities(ids, props="labels|claims") if ids else {}

    def _iso_of(self, entities: Dict[str, Dict[str, Any]], qid: str) -> str:
        return wikidata.claim_value(entities.get(qid) or {}, "P297")

    def _wikidata(self, ref: TopicRef, data: Dict[str, Any]) -> bool:
        qid, matched_by = self._resolve(ref, data)
        if not qid:
            return False
        entity = wikidata.fetch_entities([qid]).get(qid) or {}
        if not entity.get("claims") and not entity.get("labels"):
            return False

        data["ids"]["wikidata"] = qid
        facts: Dict[str, Any] = {
            "id": qid,
            "matched_by": matched_by,
            "label": wikidata.labels(entity),
            "description": wikidata.descriptions(entity),
            "wikipedia": wikidata.sitelink_urls(entity, self.settings.languages),
        }
        coords = wikidata.coordinates(entity)
        if coords:
            facts["lat"], facts["lon"] = coords

        if ref.type in ("genre", "style"):
            origin_ids = wikidata.claim_ids(entity, "P495")
            parent_ids = wikidata.claim_ids(entity, "P279")
            sub_ids = wikidata.subclasses(qid, self.settings.max_subgenres)
            related = self._labels(origin_ids + parent_ids + sub_ids)
            facts["inception"] = wikidata.claim_value(entity, "P571")[:4]
            facts["origin"] = [self._iso_of(related, q) or wikidata.labels(related.get(q, {})).get("en", "") for q in origin_ids]
            facts["parents"] = [wikidata.labels(related.get(q, {})) for q in parent_ids]
            facts["subgenres"] = [wikidata.labels(related.get(q, {})) for q in sub_ids]
            mbid = wikidata.claim_value(entity, "P8052")
            if mbid:
                data["ids"]["musicbrainz"] = mbid
        elif ref.type == "country":
            facts["iso"] = wikidata.claim_value(entity, "P297")
        else:
            country_ids = wikidata.claim_ids(entity, "P17")[:1]
            region_ids = wikidata.claim_ids(entity, "P131")[:1]
            related = self._labels(country_ids + region_ids)
            facts["countryIso"] = self._iso_of(related, country_ids[0]) if country_ids else ""
            facts["region"] = wikidata.labels(related.get(region_ids[0], {})) if region_ids else {}
        if ref.type in ("country", "city"):
            area = wikidata.claim_value(entity, "P982")  # MusicBrainz-Area
            if area:
                data["ids"]["musicbrainzArea"] = area

        data["wikidata"] = facts
        links = [{"type": "wikidata", "url": f"https://www.wikidata.org/wiki/{qid}"}]
        if data["ids"].get("musicbrainz"):
            links.append({"type": "musicbrainz", "url": f"https://musicbrainz.org/genre/{data['ids']['musicbrainz']}"})
        set_links(data, "wikidata", links)
        image = wikidata.commons_url(entity, "P18")
        set_images(data, "wikidata", [(image, "Wikimedia Commons")] if image else [])
        log.info("  → Wikidata: %s = %s (%s)", ref.name, qid, matched_by)
        return True

    # ── Wikipedia ─────────────────────────────────────────────────────────

    def _wikipedia(self, ref: TopicRef, data: Dict[str, Any]) -> Optional[bool]:
        if "wikidata" not in data:
            return self._checked(data, "wikidata")
        articles = []
        for url in data["wikidata"].get("wikipedia", {}).values():
            lang_title = wikipedia.parse_url(url)
            article = wikipedia.fetch_article(*lang_title) if lang_title else None
            if article:
                article["kind"] = "main"
                articles.append(article)
        if ref.type in ("country", "city"):
            labels = data["wikidata"].get("label") or {}
            candidates = {
                "en": lambda label: (f"Music of {label}", f"Music of the {label}", f"Music in {label}"),
                "de": lambda label: (f"Musik in {label}", f"Musik {label}s", f"Musik der {label}"),
            }
            for lang in self.settings.languages:
                label = labels.get(lang) or (ref.name.split(",")[0] if lang == "en" else "")
                for title in candidates.get(lang, lambda _: ())(label) if label else ():
                    article = wikipedia.fetch_article(lang, title)
                    if article:
                        article["kind"] = "music"
                        articles.append(article)
                        break
        set_texts(data, "wikipedia", [{k: a.get(k, "") for k in ("lang", "title", "url", "summary", "text", "license", "kind")} for a in articles])
        set_images(data, "wikipedia", [(a["image"], "siehe Wikipedia") for a in articles if a.get("image") and a["kind"] == "main"])
        set_links(data, "wikipedia", [{"type": "wikipedia", "url": a["url"]} for a in articles if a.get("url")])
        return bool(articles)

    # ── Musikszene eines Orts ─────────────────────────────────────────────

    def _scene(self, ref: TopicRef, data: Dict[str, Any]) -> Optional[bool]:
        qid = data["ids"].get("wikidata")
        if not qid:
            return self._checked(data, "wikidata")
        suffix = "city" if ref.type == "city" else "country"
        result = {}
        for part in ("artists", "genres", "labels", "venues"):
            name = f"{part}_{suffix}"
            if name in wikidata.SCENE_QUERIES:
                result[part] = wikidata.scene(qid, name)
        data["scene"] = result
        log.info("  → Szene %s: %s", ref.name, ", ".join(f"{len(v)} {k}" for k, v in result.items()))
        return any(result.values())

    # ── Konzertorte einer Stadt ───────────────────────────────────────────

    def _venues(self, ref: TopicRef, data: Dict[str, Any]) -> Optional[bool]:
        qid = data["ids"].get("wikidata")
        if not qid:
            return self._checked(data, "wikidata")
        merged: Dict[str, Dict[str, Any]] = {}
        by_name: Dict[str, str] = {}
        for v in wikidata.venues(qid):
            key = v["id"]
            merged[key] = {"name": v["label"].get("en") or v["label"].get("de"), "nameDe": v["label"].get("de", ""),
                           "lat": v["lat"], "lon": v["lon"], "opened": v["opened"], "closed": v["closed"],
                           "type": "", "wikidata": v["id"], "musicbrainz": "", "sitelinks": v["sitelinks"], "sources": ["wikidata"]}
            by_name[_norm(merged[key]["name"])] = key
        area = data["ids"].get("musicbrainzArea")
        for p in musicbrainz.area_places(area) if area else []:
            key = p["wikidata"] if p["wikidata"] in merged else by_name.get(_norm(p["name"]))
            if key:
                entry = merged[key]
                entry.update({"musicbrainz": p["id"], "type": p["type"], "opened": entry["opened"] or p["opened"],
                              "closed": entry["closed"] or p["closed"]})
                entry["sources"].append("musicbrainz")
                if p["ended"] and not entry["closed"]:
                    entry["closed"] = "?"
                continue
            merged[p["id"]] = {"name": p["name"], "nameDe": "", "lat": p["lat"], "lon": p["lon"], "opened": p["opened"],
                               "closed": p["closed"] or ("?" if p["ended"] else ""), "type": p["type"], "wikidata": p["wikidata"],
                               "musicbrainz": p["id"], "sitelinks": 0, "sources": ["musicbrainz"]}
        center = (data.get("wikidata") or {}).get("lat"), (data.get("wikidata") or {}).get("lon")
        result = [v for v in merged.values() if None in center or distance_km(center, (v["lat"], v["lon"])) <= VENUE_MAX_KM]
        for v in result:
            v["historic"] = bool(v["closed"])
        data["venues"] = sorted(result, key=lambda v: (-v["sitelinks"], v["name"].lower()))
        log.info("  → Konzertorte %s: %d (%d geschlossen)", ref.name, len(result), sum(v["historic"] for v in result))
        return bool(result)

    # ── Last.fm ───────────────────────────────────────────────────────────

    def _lastfm(self, ref: TopicRef, data: Dict[str, Any]) -> Optional[bool]:
        if not lastfm.api_key():
            return None
        infos = [info for info in (lastfm.tag_info(ref.name, lang) for lang in self.settings.languages) if info]
        if not infos:
            return False
        first = infos[0]
        data["lastfm"] = {k: first[k] for k in ("name", "url", "reach", "taggings")}
        texts, seen = [], set()
        for info in infos:
            if info["text"] and info["text"] not in seen:
                seen.add(info["text"])
                texts.append({"lang": info["lang"], "title": info["name"], "url": info["url"], "summary": info["summary"], "text": info["text"], "license": info["license"]})
        set_texts(data, "lastfm", texts)
        set_links(data, "lastfm", [{"type": "lastfm", "url": first["url"]}])
        return True

    # ── Discogs ───────────────────────────────────────────────────────────

    def _discogs(self, ref: TopicRef, data: Dict[str, Any]) -> Optional[bool]:
        url = discogs.topic_url(ref.type, ref.name)
        set_links(data, "discogs", [{"type": "discogs", "url": url}])
        count = discogs.count_releases(ref.type, ref.name)
        if count is None:
            return None
        data["discogs"] = {"url": url, "releases": count}
        return count > 0

    # ── Bilder ────────────────────────────────────────────────────────────

    def _images(self, ref: TopicRef, data: Dict[str, Any]) -> Optional[bool]:
        images = data.get("images", [])
        if not images:
            return self._checked(data, "wikipedia")
        have = sum(1 for img in images if img.get("file"))
        for image in sorted(images, key=lambda img: img["source"] != "wikidata"):
            if have >= self.settings.max_images:
                break
            if image.get("file"):
                continue
            content = fetch_bytes_or_none(image_download_url(image["url"]), timeout=20)
            filename = f"{image['source']}-{have + 1}.webp"
            if content and save_webp(content, self.store.image_dir(ref.type, ref.name) / filename, source_url=image["url"]):
                image["file"] = f"images/{filename}"
                have += 1
        return have > 0


def crawl_topics(refs: List[TopicRef], enricher: TopicEnricher) -> Phase:
    """Phase "Genres & Orte": reichert die Themen der Reihe nach an."""
    written = {"count": 0}

    def done(ref, changed):
        if changed:
            written["count"] += 1
            if written["count"] % SAVE_INDEX_EVERY == 0:
                enricher.store.save_index()

    with Phase("Genres, Styles & Orte", total=len(refs), progress_seconds=10) as phase:
        try:
            run_parallel(phase, refs, enricher.enrich, label=lambda ref: f"{ref.type}: {ref.name}", on_done=done)
        finally:
            enricher.store.save_index()
    log.info("%d Genres, Styles, Länder und Städte aktualisiert.", written["count"])
    return phase
