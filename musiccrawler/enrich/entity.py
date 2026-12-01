"""
Künstler- und Label-Anreicherung.

Sammelt für jeden Künstler (albumArtist) und jedes Label (publisher) Texte,
Bilder, Links und Fakten und schreibt sie nach entities/... (core/entities.py).
Jeder Schritt ist eine eigene Methode mit derselben Form wie bei den Alben:

    1. Grundlage prüfen (z. B. ist eine Wikidata-ID bekannt?), sonst None
    2. abfragen und das Ergebnis in die Daten der Entität schreiben
    3. True (gefunden) oder False (nichts gefunden) zurückgeben

Schritte in dieser Reihenfolge, jeder nutzt die Ergebnisse der vorherigen:

    musicbrainz  MBID finden (über bekannte IDs, nur im Notfall über den Namen), Links, Genres, Lebensdaten
    discogs      Profiltext, Mitglieder, Sublabels, Bilder, Links
    wikidata     Gründung/Auflösung, Geburt/Tod, Bild, Logo, Wikipedia-Links
    wikipedia    komplette Artikel in allen gewünschten Sprachen
    lastfm       Biografie (en + de), Tags, Hörerzahlen, ähnliche Künstler (nur Künstler, braucht API-Key)
    bandcamp     Bio, Ort und Bild von der Bandcamp-Seite (Link aus MusicBrainz)
    images       Bilder herunterladen (webp) in den images/-Ordner der Entität

Im entity.json steht unter "status.<schritt>" wann ein Schritt lief und ob er
etwas gefunden hat. Wiederholt wird nach denselben Regeln wie bei den Album-Texten
(enrich/step_status.py).
"""

import logging
import re
from dataclasses import dataclass, replace
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from ..core.entities import EntityStore
from ..core.images import image_download_url, save_webp
from ..sources import bandcamp, discogs, lastfm, musicbrainz, wikidata, wikipedia
from ..sources.http import fetch_bytes_or_none
from .entity_ids import EntityRef, normalize
from .step_status import StepSwitch, error_status, is_due, is_not_found_error, result_status, retry_after_days, status_map, step_record, today

log = logging.getLogger(__name__)

STEPS = ("musicbrainz", "discogs", "wikidata", "wikipedia", "lastfm", "bandcamp", "images")
ARTIST_ONLY_STEPS = {"lastfm"}

# Reihenfolge, in der Bilder heruntergeladen werden (bestes zuerst)
IMAGE_PREFERENCE = ("wikidata", "wikipedia", "discogs", "bandcamp", "wikidata-logo")


@dataclass(frozen=True)
class EntitySettings:
    """Einstellungen aus config.json -> entities."""

    steps: Dict[str, StepSwitch]
    types: Tuple[str, ...] = ("albumArtist", "publisher")
    languages: Tuple[str, ...] = ("en", "de")
    max_images: int = 3
    max_albums: int = 200  # so viele Album-Keys stehen höchstens im entity.json

    @classmethod
    def from_config(cls, config: Dict[str, Any], crawlers_enabled: bool = True) -> "EntitySettings":
        cfg = config.get("entities", {})
        enabled = crawlers_enabled and cfg.get("enabled", True)
        return cls(
            steps={name: StepSwitch.from_config(cfg.get(name, {}), enabled, retry_after_days(config)) for name in STEPS},
            types=tuple(cfg.get("types", ("albumArtist", "publisher"))),
            languages=tuple(cfg.get("languages", ("en", "de"))),
            max_images=cfg.get("max_images", 3),
            max_albums=cfg.get("max_albums", 200),
        )

    @property
    def any_enabled(self) -> bool:
        return any(step.enabled for step in self.steps.values())

    def adjusted(
        self,
        only_steps: Optional[Iterable[str]] = None,
        full: bool = False,
        refresh_after_days: int = 0,
        retry_not_found: bool = False,
    ) -> "EntitySettings":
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


# ── Hilfen für die gemeinsamen Listen texts, images, links ────────────────


def _replace_source(items: List[Dict[str, Any]], source: str, new: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [item for item in items if item.get("source") != source] + [{"source": source, **item} for item in new]


def set_texts(data: Dict[str, Any], source: str, texts: List[Dict[str, Any]]) -> None:
    """Ersetzt alle Texte einer Quelle. Jeder Text: {source, lang, title, url, summary, text, license}."""
    data["texts"] = _replace_source(data.get("texts", []), source, [t for t in texts if t.get("text")])


def set_images(data: Dict[str, Any], source: str, urls: List[Tuple[str, str]]) -> None:
    """Ersetzt die Bild-URLs einer Quelle; schon heruntergeladene Dateien bleiben erhalten. urls: [(url, lizenz)]"""
    downloaded = {img["url"]: img.get("file") for img in data.get("images", []) if img.get("file")}
    new = []
    for url, license_name in urls:
        if url and url not in (n["url"] for n in new):
            image = {"url": url, "license": license_name}
            if downloaded.get(url):
                image["file"] = downloaded[url]
            new.append(image)
    data["images"] = _replace_source(data.get("images", []), source, new)


def set_links(data: Dict[str, Any], source: str, links: List[Dict[str, str]]) -> None:
    """Ersetzt die Links einer Quelle. Jeder Link: {source, type, url}."""
    known = {link["url"] for link in data.get("links", []) if link.get("source") != source}
    unique: List[Dict[str, str]] = []
    for link in links:
        if link.get("url") and link["url"] not in known and link["url"] not in (u["url"] for u in unique):
            unique.append(link)
    data["links"] = _replace_source(data.get("links", []), source, unique)


def _add_id(ids: Dict[str, Any], key: str, value: Any) -> None:
    values = ids.setdefault(key, [])
    if value and value not in values:
        values.append(value)


def _names(items: List[Dict[str, Any]]) -> List[str]:
    return [item["name"] for item in items or [] if item.get("name")]


# ── Anreicherung ──────────────────────────────────────────────────────────


class EntityEnricher:
    """Führt die Schritte für einen Künstler oder ein Label aus und speichert das Ergebnis."""

    def __init__(self, settings: EntitySettings, store: EntityStore):
        self.settings = settings
        self.store = store
        self._steps: Dict[str, Callable[[EntityRef, Dict[str, Any]], Optional[bool]]] = {
            "musicbrainz": self._musicbrainz,
            "discogs": self._discogs,
            "wikidata": self._wikidata,
            "wikipedia": self._wikipedia,
            "lastfm": self._lastfm,
            "bandcamp": self._bandcamp,
            "images": self._images,
        }

    # ── Ablauf ────────────────────────────────────────────────────────────

    def due_steps(self, ref: EntityRef, data: Dict[str, Any]) -> List[str]:
        status = data.get("status")
        status = status if isinstance(status, dict) else {}
        return [
            name
            for name in STEPS
            if not (name in ARTIST_ONLY_STEPS and ref.kind != "artist") and is_due(self.settings.steps[name], status.get(name))
        ]

    def enrich(self, ref: EntityRef) -> bool:
        """Führt alle fälligen Schritte aus. True, wenn entity.json neu geschrieben wurde."""
        data = self.store.load(ref.type, ref.name)
        due = self.due_steps(ref, data)
        albums = ref.albums[: self.settings.max_albums]
        changed = data.get("albums") != albums or data.get("album_count") != len(ref.albums)
        if not due and not changed:
            return False

        data.update({"name": ref.name, "type": ref.type, "album_count": len(ref.albums), "albums": albums})
        ids = data.setdefault("ids", {})
        for discogs_id in ref.discogs_ids:
            _add_id(ids, "discogs", discogs_id)
        status = status_map(data)

        due_set = set(due)
        for name in STEPS:  # feste Reihenfolge, jeder Schritt nutzt die Ergebnisse der vorherigen
            if name not in due_set:
                continue
            try:
                found = self._steps[name](ref, data)
            except Exception as exc:
                if is_not_found_error(exc):
                    log.debug("  – %s für %s nicht gefunden: %s", name, ref.name, exc)
                    status[name] = result_status(False)
                    changed = True
                    continue
                log.warning("  ✗ %s für %s fehlgeschlagen: %s", name, ref.name, exc)
                status[name] = error_status(exc)
                changed = True
                continue
            if found is not None:  # None = keine Grundlage (z. B. keine Wikidata-ID), später erneut
                status[name] = result_status(found)
                changed = True
            if name == "musicbrainz" and found:
                # neue IDs: Schritte, die vorher mangels Grundlage nichts fanden, gleich erneut versuchen
                for later in STEPS[STEPS.index(name) + 1 :]:
                    if (step_record(status.get(later)) or {}).get("status") == "not_found":
                        del status[later]
                due_set.update(self.due_steps(ref, data))

        if not changed:
            return False
        found_steps = [name for name, s in status.items() if (step_record(s) or {}).get("status") == "found"]
        self.store.save(ref.type, ref.name, data, summary={"albums": len(ref.albums), "found": found_steps, "checked": today()})
        return True

    def _checked(self, data: Dict[str, Any], step: str) -> Optional[bool]:
        """
        Rückgabe eines Schritts ohne Grundlage: False (nicht gefunden), wenn der Schritt,
        der die Grundlage liefert, erfolgreich gelaufen ist; sonst None (später erneut).
        """
        statuses = data.get("status")
        status = (step_record(statuses.get(step)) or {}).get("status") if isinstance(statuses, dict) else None
        return False if status in ("found", "not_found") else None

    # ── MusicBrainz ───────────────────────────────────────────────────────

    def _resolve_mbid(self, ref: EntityRef, ids: Dict[str, Any]) -> Tuple[Optional[str], str]:
        """MBID über (1) Album-Credits, (2) Discogs-ID, (3) Release-Group der Alben, (4) eindeutigen Namen."""
        if ref.musicbrainz_ids:
            return ref.musicbrainz_ids[0], "album_credit"
        for discogs_id in ids.get("discogs", [])[:2]:
            mbid = musicbrainz.lookup_by_url(f"https://www.discogs.com/{ref.kind}/{discogs_id}", ref.kind)
            if mbid:
                return mbid, "discogs_id"
        if ref.kind == "artist":
            for group_id in ref.release_groups[:2]:
                credits = musicbrainz.fetch_release_group_credits(group_id)
                matches = [c["id"] for c in credits if normalize(c["name"]) == normalize(ref.name) or normalize(c["artist_name"]) == normalize(ref.name)]
                if not matches and len(credits) == 1:
                    matches = [credits[0]["id"]]
                if matches:
                    return matches[0], "release_group"
        mbid = musicbrainz.search_exact(ref.kind, ref.name)
        return (mbid, "name") if mbid else (None, "")

    def _musicbrainz(self, ref: EntityRef, data: Dict[str, Any]) -> bool:
        ids = data["ids"]
        mbid, matched_by = ids.get("musicbrainz"), (data.get("musicbrainz") or {}).get("matched_by", "")
        if not mbid:
            mbid, matched_by = self._resolve_mbid(ref, ids)
        if not mbid:
            return False
        raw = musicbrainz.fetch_entity(ref.kind, mbid)
        if not raw:
            return False

        log.info("  → MusicBrainz: %s (%s, über %s)", raw.get("name"), mbid, matched_by)
        ids["musicbrainz"] = mbid
        data["musicbrainz"] = {
            "id": mbid,
            "matched_by": matched_by,  # album_credit, discogs_id, release_group oder name
            "name": raw.get("name", ""),
            "type": raw.get("type", ""),
            "disambiguation": raw.get("disambiguation", ""),
            "country": raw.get("country", ""),
            "area": (raw.get("area") or {}).get("name", ""),
            "begin_area": (raw.get("begin-area") or {}).get("name", ""),
            "life_span": raw.get("life-span", {}),
            "genres": _names(sorted(raw.get("genres", []), key=lambda g: -g.get("count", 0))),
            "tags": _names(sorted(raw.get("tags", []), key=lambda t: -t.get("count", 0))),
            "aliases": sorted({a["name"] for a in raw.get("aliases", []) if a.get("name")}),
            "label_code": raw.get("label-code"),
            "rating": raw.get("rating") or {},  # {"value": 4.5, "votes-count": 2}, Maßstab 0-5
        }

        links = musicbrainz.url_relations(raw)
        set_links(data, "musicbrainz", links)
        for link in links:
            url = link["url"]
            if link["type"] == "wikidata":
                ids["wikidata"] = wikidata.qid(url)
            elif link["type"] == "discogs":
                match = re.search(r"/(?:artist|label)/(\d+)", url)
                if match:
                    _add_id(ids, "discogs", int(match.group(1)))
            elif link["type"] == "bandcamp":
                ids["bandcamp"] = url
            elif "last.fm" in url:
                ids["lastfm"] = url

        annotation = (raw.get("annotation") or "").strip()
        set_texts(data, "musicbrainz", [{"lang": "en", "title": "Annotation", "url": f"https://musicbrainz.org/{ref.kind}/{mbid}", "text": annotation, "license": "CC BY-NC-SA 3.0"}])
        return True

    # ── Discogs ───────────────────────────────────────────────────────────

    def _discogs(self, ref: EntityRef, data: Dict[str, Any]) -> Optional[bool]:
        discogs_ids = data["ids"].get("discogs", [])
        if not discogs_ids:
            return self._checked(data, "musicbrainz")

        results, texts, images, links = [], [], [], []
        for discogs_id in discogs_ids[:3]:
            raw = discogs.fetch_entity(ref.kind, discogs_id)
            if not raw:
                continue
            profile = discogs.clean_profile(raw.get("profile", ""))
            results.append(
                {
                    "id": raw.get("id"),
                    "name": raw.get("name", ""),
                    "realname": raw.get("realname", ""),
                    "url": raw.get("uri", ""),
                    "namevariations": raw.get("namevariations", []),
                    "aliases": _names(raw.get("aliases")),
                    "members": [{"name": m.get("name"), "id": m.get("id"), "active": m.get("active")} for m in raw.get("members", [])],
                    "groups": _names(raw.get("groups")),
                    "sublabels": _names(raw.get("sublabels")),
                    "parent_label": (raw.get("parent_label") or {}).get("name", ""),
                    "contact_info": raw.get("contact_info", ""),
                }
            )
            texts.append({"lang": "en", "title": raw.get("name", ""), "url": raw.get("uri", ""), "text": profile, "license": "CC0"})
            images += [(img["uri"], "Discogs") for img in sorted(raw.get("images", []), key=lambda i: i.get("type") != "primary") if img.get("uri")]
            links += [{"type": "website", "url": url} for url in raw.get("urls", []) if url]

        log.info("  → Discogs: %d Einträge für %s", len(results), ref.name)
        data["discogs"] = results
        set_texts(data, "discogs", texts)
        set_images(data, "discogs", images[:4])
        set_links(data, "discogs", links)
        return bool(results)

    # ── Wikidata + Wikipedia ──────────────────────────────────────────────

    def _wikidata(self, ref: EntityRef, data: Dict[str, Any]) -> Optional[bool]:
        entity_id = data["ids"].get("wikidata")
        if not entity_id:
            return self._checked(data, "musicbrainz")
        entity = wikidata.fetch_entity(entity_id)
        if not entity:
            return False
        facts = wikidata.facts(entity)
        data["wikidata"] = {"id": entity_id, **facts, "wikipedia": wikidata.sitelink_urls(entity, self.settings.languages)}
        set_images(data, "wikidata", [(facts["image"], "Wikimedia Commons")] if facts.get("image") else [])
        set_images(data, "wikidata-logo", [(facts["logo"], "Wikimedia Commons")] if facts.get("logo") else [])
        return True

    def _wikipedia(self, ref: EntityRef, data: Dict[str, Any]) -> Optional[bool]:
        if "wikidata" not in data:
            return self._checked(data, "wikidata")
        articles = []
        for url in data["wikidata"].get("wikipedia", {}).values():
            lang_title = wikipedia.parse_url(url)
            article = wikipedia.fetch_article(*lang_title) if lang_title else None
            if article:
                articles.append(article)
        log.info("  → Wikipedia: %d Artikel für %s", len(articles), ref.name)
        set_texts(data, "wikipedia", [{k: a[k] for k in ("lang", "title", "url", "summary", "text", "license")} for a in articles])
        set_images(data, "wikipedia", [(a["image"], "siehe Wikipedia") for a in articles if a.get("image")])
        return bool(articles)

    # ── Last.fm ───────────────────────────────────────────────────────────

    def _lastfm(self, ref: EntityRef, data: Dict[str, Any]) -> Optional[bool]:
        if not lastfm.api_key():
            return None
        mbid = data["ids"].get("musicbrainz", "")
        infos = []
        for lang in self.settings.languages:
            info = lastfm.artist_info(ref.name, mbid, lang) or (lastfm.artist_info(ref.name, "", lang) if mbid else None)
            if info:
                infos.append(info)
        if not infos:
            return False
        first = infos[0]
        data["lastfm"] = {k: first[k] for k in ("name", "url", "listeners", "playcount", "tags", "similar")}
        data["ids"]["lastfm"] = first["url"]
        texts, seen = [], set()
        for info in infos:
            if info["text"] and info["text"] not in seen:  # ohne Übersetzung liefert Last.fm den englischen Text
                seen.add(info["text"])
                texts.append({"lang": info["lang"], "title": info["name"], "url": info["url"], "summary": info["summary"], "text": info["text"], "license": info["license"]})
        set_texts(data, "lastfm", texts)
        return True

    # ── Bandcamp ──────────────────────────────────────────────────────────

    def _bandcamp(self, ref: EntityRef, data: Dict[str, Any]) -> Optional[bool]:
        url = data["ids"].get("bandcamp")
        if not url:
            return self._checked(data, "musicbrainz")
        details = bandcamp.fetch_band_details(url)
        if not details:
            return False
        data["bandcamp"] = {k: details[k] for k in ("url", "name", "location")}
        set_texts(data, "bandcamp", [{"lang": "", "title": details["name"], "url": url, "text": details["bio"], "license": ""}])
        set_images(data, "bandcamp", [(details["image"], "Bandcamp")] if details.get("image") else [])
        return bool(details["bio"] or details["image"])

    # ── Bilder ────────────────────────────────────────────────────────────

    def _images(self, ref: EntityRef, data: Dict[str, Any]) -> Optional[bool]:
        images = data.get("images", [])
        if not images:
            return None
        have = sum(1 for img in images if img.get("file"))
        rank = {source: i for i, source in enumerate(IMAGE_PREFERENCE)}
        for image in sorted(images, key=lambda img: rank.get(img["source"], 99)):
            if have >= self.settings.max_images:
                break
            if image.get("file"):
                continue
            url = image_download_url(image["url"])
            content = fetch_bytes_or_none(url, timeout=20)
            filename = f"{image['source']}-{have + 1}.webp"
            if content and save_webp(content, self.store.image_dir(ref.type, ref.name) / filename, source_url=image["url"]):
                image["file"] = f"images/{filename}"
                have += 1
        if have:
            log.info("  → %d Bild(er) für %s", have, ref.name)
        return have > 0
