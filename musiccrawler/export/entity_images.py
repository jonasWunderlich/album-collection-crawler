"""
Bilder der Künstler, Labels, Genres, Styles, Länder und Städte für die App.

Kopiert die Bilder aus entities/ in denselben Ordnern nach export/entities (config.json -> export.entities.out_dir):

    entities/albumArtist/g/ge/germs/images/wikipedia-1.webp
    -> export/entities/albumArtist/g/ge/germs/images/wikipedia-1.webp

In der Datenbank steht der Pfad mit url_prefix davor (Spalte `image`, z. B.
"entities/albumArtist/g/ge/germs/images/wikipedia-1.webp"). Kopiert werden nur Bilder von Einträgen, die auf einem
exportierten (nicht versteckten) Album vorkommen, und nur, wenn sie fehlen oder sich geändert haben.
"""

from collections.abc import Iterable
from pathlib import Path
from typing import Any

from ..core.entities import EntityStore
from ..enrich.topic_ids import TOPIC_TYPES, album_topics
from .files import copy_file


def names_in_albums(albums: Iterable[dict[str, Any]], entity_type: str) -> set[str]:
    """Alle Werte eines Attributs (z. B. albumArtist) in den exportierten Alben."""
    names: set[str] = set()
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


def export_entity_images(
    albums: list[dict[str, Any]],
    out_dir: Path,
    types: Iterable[str] = ("albumArtist", "publisher"),
    store: EntityStore | None = None,
) -> dict[str, int]:
    """Kopiert die Bilder; gibt {"entities": Einträge mit Bildern, "images": neu kopierte Bilder} zurück."""
    store = store or EntityStore()
    counts = {"entities": 0, "images": 0}
    for entity_type in types:
        wanted = names_in_albums(albums, entity_type)
        for name, item in store.index(entity_type).items():
            if name not in wanted:
                continue
            data = store.load(entity_type, name)
            files = [img["file"] for img in (data or {}).get("images", []) if img.get("file")]
            if not files:
                continue
            source_folder = store.folder(entity_type, name, create=False)
            target_folder = out_dir / entity_type / item["path"]
            for file in files:
                if (source_folder / file).exists():
                    counts["images"] += copy_file(source_folder / file, target_folder / file)
            counts["entities"] += 1
    return counts
