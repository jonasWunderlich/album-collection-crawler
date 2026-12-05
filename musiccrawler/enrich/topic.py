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
    area       nur Länder und Städte: echte Ausdehnung und Umriss für die Karte
                 country  Natural Earth (einmal geladen, dann aus dem Cache)
                 city     OpenStreetMap/Nominatim (max. 1 Anfrage pro Sekunde), sonst Fläche aus Wikidata
    venues     nur Städte: Konzertorte mit Koordinaten, bestehende und geschlossene, für die Karte
               (OpenStreetMap/Overpass innerhalb der Stadtrelation aus "area", sonst im Rechteck um die Stadt,
               ergänzt um die MusicBrainz-Places der Area)
    lastfm     Reichweite und Beschreibung des Tags (nur genre/style, braucht API-Key)
    discogs    Anzahl der Releases mit diesem Genre/Style (nur genre/style, braucht DISCOGS_TOKEN)
    images     ein Bild herunterladen (webp)

Aufteilung:
    topic_ids.py     welche Themen es gibt (Schlüssel, Ländercodes, Städte mit Land)
    topic.py         Einstellungen und die Schritte pro Thema (diese Datei)
    topic_places.py  Szene und Konzertorte eines Orts (Konzertorte: sources/overpass.py)
    topic_area.py    Ausdehnung und Umriss eines Orts
    topic_phase.py   die Phase mit Workern und Fortschrittsbalken

Namen, die sich nicht eindeutig zuordnen lassen, stehen in topic_overrides.json:

    {"style": {"Indie": "Q11366", "Experimental": ""}, "city": {"Portland, US": "Q6106"}}

Eine leere ID heißt: nicht suchen. Wiederholt wird wie überall nach retryAfterDays.
"""

import datetime
import json
import logging
import re
import threading
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from ..core.entities import EntityStore
from ..core.images import image_download_url, save_webp
from ..sources import discogs, lastfm, musicbrainz, wikidata, wikipedia
from ..sources.http import fetch_bytes_or_none
from . import topic_area, topic_city, topic_places
from .entity import set_images, set_links, set_texts
from .topic_ids import TOPIC_TYPES, TopicRef, city_query, iso_code
from .step_status import StepSwitch, error_status, is_due, is_not_found_error, result_status, retry_after_days, status_map, step_record, today

log = logging.getLogger(__name__)

STEPS = ("wikidata", "wikipedia", "scene", "area", "venues", "lastfm", "discogs", "images")  # area vor venues: Stadtrelation
GENRE_ONLY_STEPS = {"lastfm", "discogs"}
PLACE_ONLY_STEPS = {"scene", "area"}
CITY_ONLY_STEPS = {"venues"}

# Woran man in der Wikidata-Suche einen Musikstil erkennt (Kurzbeschreibung)
GENRE_WORDS = ("genre", "music", "musik", "style", "stil")

MB_GENRE_CACHE_DAYS = 90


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
            "area": self._area,
            "lastfm": self._lastfm,
            "discogs": self._discogs,
            "images": self._images,
        }
        self._mb_genres: Optional[Dict[str, str]] = None
        self._mb_lock = threading.Lock()  # die Genreliste nur einmal laden, auch mit mehreren Workern
        self._country_qids: Dict[str, str] = {}
        topic_places.overpass.set_cache_dir(store.base_dir / "_cache")  # Overpass: Tageszähler und Sperren

    # ── Ablauf ────────────────────────────────────────────────────────────

    def due_steps(self, ref: TopicRef, data: Dict[str, Any]) -> List[str]:
        status = data.get("status") if isinstance(data.get("status"), dict) else {}
        return [
            name
            for name in STEPS
            if not (name in GENRE_ONLY_STEPS and ref.type not in ("genre", "style"))
            and not (name in PLACE_ONLY_STEPS and ref.type not in ("country", "city"))
            and not (name in CITY_ONLY_STEPS and ref.type != "city")
            and (is_due(self.settings.steps[name], status.get(name)) or self._outdated(name, data))
        ]

    def _outdated(self, step: str, data: Dict[str, Any]) -> bool:
        """Konzertorte aus der alten Wikidata-Abfrage einmal über OpenStreetMap neu holen."""
        return (step == "venues" and self.settings.steps[step].enabled and bool(data.get("status", {}).get(step))
                and data.get("venuesVersion", 1) < topic_places.VERSION)

    def enrich(self, ref: TopicRef) -> bool:
        """Führt alle fälligen Schritte aus. True, wenn entity.json neu geschrieben wurde."""
        data = self.store.load(ref.type, ref.name)
        due = self.due_steps(ref, data)
        changed = data.get("raw") != ref.raw or data.get("album_count") != len(ref.albums) or data.get("country", "") != ref.country
        changed = changed or data.get("state", "") != ref.state
        if not due and not changed and not (ref.type == "city" and topic_city.needs_recheck(data, ref.state)):
            return False

        data.update({"name": ref.name, "type": ref.type, "raw": ref.raw, "album_count": len(ref.albums)})
        if ref.type == "city":
            data["country"] = ref.country
            if ref.state:
                data["state"] = ref.state
            else:
                data.pop("state", None)
        data.setdefault("ids", {})
        if self._recheck_city(ref, data):
            changed = True
            due = self.due_steps(ref, data)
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
                for later in ("wikipedia", "scene", "area", "venues", "images"):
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
        """Bekanntester Ort mit dem Namen; das Land der Alben ist nur ein Hinweis (enrich/topic_city.py)."""
        country_qid = self._country_qid(ref.country) if ref.country else ""
        return topic_city.choose(city_query(ref), country_qid, ref.state)  # Stadt und state getrennt

    def _recheck_city(self, ref: TopicRef, data: Dict[str, Any]) -> bool:
        """Städte, die die alte Logik zugeordnet hat, einmal neu zuordnen. True, wenn sich etwas geändert hat."""
        if ref.type != "city" or not topic_city.needs_recheck(data, ref.state) or self._override(ref) is not None:
            return False
        try:
            qid, _ = self._resolve_city(ref)
        except Exception as exc:
            log.warning("  ✗ Stadt %s nicht neu geprüft: %s", ref.name, exc)
            return False
        old = data["ids"].get("wikidata", "")
        if qid != old:  # auch wenn keiner mehr passt: die alte Zuordnung war falsch (z. B. Marskrater)
            log.info("  → %s war %s, ist jetzt %s: alle Schritte laufen neu", ref.name, old, qid)
            topic_city.reset(data)
        else:
            data["wikidata"]["resolver"] = topic_city.RESOLVER_VERSION
            data["wikidata"]["stateHint"] = ref.state
        return True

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
        if ref.type == "city" and matched_by == "search":
            facts["resolver"] = topic_city.RESOLVER_VERSION
            facts["stateHint"] = ref.state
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
                label = labels.get(lang) or (city_query(ref) if lang == "en" else "")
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

    # ── Musikszene und Konzertorte (enrich/topic_places.py) ───────────────

    def _scene(self, ref: TopicRef, data: Dict[str, Any]) -> Optional[bool]:
        qid = data["ids"].get("wikidata")
        if not qid:
            return self._checked(data, "wikidata")
        data["scene"] = topic_places.scene(qid, ref.type)
        log.info("  → Szene %s: %s", ref.name, ", ".join(f"{len(v)} {k}" for k, v in data["scene"].items()))
        return any(data["scene"].values())

    def _venues(self, ref: TopicRef, data: Dict[str, Any]) -> Optional[bool]:
        facts = data.get("wikidata") or {}
        center = (facts.get("lat"), facts.get("lon"))
        area = data.get("area") if (data.get("area") or {}).get("bounds") else None
        if None in center and not area:  # ohne Ort keine Suche; nach "wikidata"/"area" erneut
            return self._checked(data, "wikidata")
        if not topic_places.overpass.available():  # Overpass lehnt gerade ab: still überspringen, nächster Lauf holt nach
            return None
        data["venues"] = topic_places.venues(area, center, data["ids"].get("musicbrainzArea"))
        data["venuesVersion"] = topic_places.VERSION
        log.info("  → Konzertorte %s: %d (%d geschlossen)", ref.name, len(data["venues"]), sum(v["historic"] for v in data["venues"]))
        return bool(data["venues"])

    def _area(self, ref: TopicRef, data: Dict[str, Any]) -> Optional[bool]:
        facts = data.get("wikidata") or {}
        if ref.type == "country":
            area = topic_area.country_area(facts.get("iso") or iso_code(ref.name), self.store.base_dir / "_cache")
        else:
            qid = data["ids"].get("wikidata")
            if not qid:
                return self._checked(data, "wikidata")
            area = topic_area.city_area(qid, city_query(ref), facts.get("countryIso") or iso_code(ref.country),
                                        (facts.get("lat"), facts.get("lon")))
        if not area:
            data.pop("area", None)
            return False
        data["area"] = area
        log.info("  → Ausdehnung %s: %s (%s)", ref.name, area["bounds"], area["source"])
        return True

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
