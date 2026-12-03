"""
Künstler und Labels für die App.

Pro Attribut ein Index und eine Datei pro Entität, wie in entities/:

    <ziel>/albumArtist/index.json                    Name aus library.json -> Kurzinfo
    <ziel>/albumArtist/g/ge/germs/entity.json        alles zu einem Künstler
    <ziel>/albumArtist/g/ge/germs/images/wikipedia-1.webp

Index-Eintrag (reicht für Listen und Filterseiten):

    "Germs": {"path": "albumArtist/g/ge/germs/entity.json", "albums": 3,
              "image": "entities/albumArtist/g/ge/germs/images/wikipedia-1.webp",
              "description": {"en": "American punk rock band"}, "sources": ["discogs", "wikipedia"]}

Exportiert werden nur Entitäten, die auf einem exportierten (nicht versteckten) Album vorkommen.
Interne Felder wie "status" bleiben weg, Bilder bekommen zusätzlich "src" (Pfad für die App).
musicbrainz.genres und musicbrainz.styles enthalten nur Werte, die es in der Sammlung gibt, in deren Schreibweise
(nur die 15 Discogs-Hauptgenres sind Genres, core/genre_pool.py); die übrigen MusicBrainz-Genres stehen als
reiner Text unter musicbrainz.tags.
"""

import logging
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set

from ..core.entities import EntityStore
from ..core.genre_pool import GenrePool
from ..enrich.topic_ids import TOPIC_TYPES, album_topics
from .album_artists import _unique
from .files import copy_file, write_json

log = logging.getLogger(__name__)

TEXT_MODES = ("full", "summary", "none")


def names_in_albums(albums: Iterable[Dict[str, Any]], entity_type: str) -> Set[str]:
    """Alle Werte eines Attributs (z. B. albumArtist) in den exportierten Alben."""
    names: Set[str] = set()
    if entity_type in TOPIC_TYPES:  # Genres, Styles, Länder, Städte: Schlüssel wie in enrich/topic.py
        for item in albums:
            names.update(key for key, _ in album_topics(item)[entity_type])
        return names
    for item in albums:
        value = item.get(entity_type)
        if entity_type == "albumArtist" and not value:
            value = item.get("artist")
        for name in value if isinstance(value, list) else [value]:
            if name:
                names.add(str(name).strip())
    return names


def _short(text: Dict[str, Any]) -> Dict[str, Any]:
    """Nur die Zusammenfassung, sonst der erste Absatz."""
    summary = text.get("summary") or (text.get("text") or "").split("\n\n")[0]
    return {**{k: v for k, v in text.items() if k not in ("text", "summary")}, "text": summary}


def _sorted_source_genres(source: Any, pool: GenrePool) -> Any:
    """MusicBrainz-Daten mit genres/styles nur aus dem Pool der Sammlung; der Rest wandert zu den Tags."""
    if not isinstance(source, dict) or not (source.get("genres") or source.get("styles")):
        return source
    genres, styles, rest = pool.sort(list(source.get("genres") or []) + list(source.get("styles") or []))
    return {**source, "genres": genres, "styles": styles, "tags": _unique(list(source.get("tags") or []) + rest)}


def export_entity(data: Dict[str, Any], url_base: str, text_mode: str, pool: Optional[GenrePool] = None) -> Dict[str, Any]:
    """Die App-Fassung eines entity.json. pool: Genres/Styles der Sammlung (ohne: keine MusicBrainz-Genres)."""
    result = {k: v for k, v in data.items() if k != "status"}
    if "musicbrainz" in result:
        result["musicbrainz"] = _sorted_source_genres(result["musicbrainz"], pool if pool is not None else GenrePool())
    if text_mode == "none":
        result["texts"] = []
    elif text_mode == "summary":
        result["texts"] = [_short(t) for t in data.get("texts", [])]
    result["images"] = [
        {**img, "src": f"{url_base}/{img['file']}"} for img in data.get("images", []) if img.get("file")
    ] + [img for img in data.get("images", []) if not img.get("file")]
    return result


def export_entities(
    albums: List[Dict[str, Any]],
    out_dir: Path,
    url_prefix: str,
    types: Iterable[str] = ("albumArtist", "publisher"),
    text_mode: str = "full",
    images: bool = True,
    store: EntityStore = None,
) -> Dict[str, int]:
    """
    out_dir:     Zielordner, z. B. <resources>/entities
    url_prefix:  so beginnen die Pfade in index.json und bei Bildern, z. B. "entities"
    """
    store = store or EntityStore()
    pool = GenrePool.from_albums(albums)
    counts = {"entities": 0, "written": 0, "images": 0}
    for entity_type in types:
        wanted = names_in_albums(albums, entity_type)
        index: Dict[str, Any] = {}
        for name, item in store.index(entity_type).items():
            if name not in wanted:
                continue
            data = store.load(entity_type, name)
            if not data:
                continue
            folder = f"{entity_type}/{item['path']}"
            exported = export_entity(data, f"{url_prefix}/{folder}", text_mode, pool)
            if write_json(out_dir / folder / "entity.json", exported):
                counts["written"] += 1
            if images:
                source_folder = store.folder(entity_type, name, create=False)
                for img in exported["images"]:
                    if img.get("file") and (source_folder / img["file"]).exists():
                        counts["images"] += copy_file(source_folder / img["file"], out_dir / folder / img["file"])
            first_image = next((img["src"] for img in exported["images"] if img.get("src")), "")
            index[name] = {
                "path": f"{folder}/entity.json",
                "albums": data.get("album_count", 0),
                "image": first_image if images else "",
                "description": (data.get("wikidata") or {}).get("description", {}),
                "sources": sorted({t["source"] for t in exported.get("texts", [])}),
            }
            counts["entities"] += 1
        write_json(out_dir / entity_type / "index.json", dict(sorted(index.items(), key=lambda kv: kv[0].lower())), indent=1)
    return counts
