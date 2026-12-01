"""
Ablage der Künstler- und Label-Daten.

Jeder Wert eines Album-Attributs (z. B. ein Eintrag aus albumArtist oder
publisher) ist eine "Entität" mit eigenem Ordner:

    entities/<attribut>/<1. buchstabe>/<2 buchstaben>/<slug>/entity.json
    entities/<attribut>/<1. buchstabe>/<2 buchstaben>/<slug>/images/<quelle>-<nr>.webp

    entities/albumArtist/g/ge/germs/entity.json
    entities/publisher/s/sl/slash/entity.json
    entities/albumArtist/s/st/the-stooges/entity.json   (ein führendes 'the-' zählt nicht)

Durch die zwei Ebenen liegen auch bei zehntausenden Künstlern höchstens ein
paar hundert Einträge in einem Ordner. Pro Attribut gibt es eine index.json,
die den exakten Namen aus library.json auf den Ordner abbildet:

    {"Germs": {"slug": "germs", "path": "g/ge/germs", "albums": 3, "checked": "2026-11-30"}}

Der Name ist der Schlüssel, der Slug nur der Ordnername. Haben zwei Namen
denselben Slug, bekommt der zweite ein "-2" angehängt.
"""

import json
import threading
import logging
from pathlib import Path
from typing import Any, Dict, Optional, Set

from .naming import sanitize_name

log = logging.getLogger(__name__)

DEFAULT_ENTITIES_DIR = Path("entities")

# Album-Attribute, für die Entitäten gesammelt werden
ENTITY_TYPES = ("albumArtist", "publisher")


def make_slug(name: str) -> str:
    return sanitize_name(name, is_artist=True, space_replacement="-", max_length=60) or "unknown"


def shard_path(slug: str) -> str:
    """
    'germs' -> 'g/ge/germs', '999-records' -> '0-9/99/999-records'

    Ein führendes 'the-' zählt nicht, sonst landen sehr viele Bands unter t/th.
    """
    key = slug[4:] if slug.startswith("the-") and len(slug) > 4 else slug
    first = key[0] if key[0].isalpha() else "0-9"
    return f"{first}/{key[:2]}/{slug}"


class EntityStore:
    """Liest und schreibt entity.json-Dateien und die index.json pro Attribut."""

    def __init__(self, base_dir: Path = DEFAULT_ENTITIES_DIR):
        self.base_dir = base_dir
        self._indexes: Dict[str, Dict[str, Dict[str, Any]]] = {}
        self._dirty: Set[str] = set()
        self._lock = threading.RLock()  # Index-Zugriffe aus mehreren Worker-Threads

    # ── Index ─────────────────────────────────────────────────────────────

    def index_path(self, entity_type: str) -> Path:
        return self.base_dir / entity_type / "index.json"

    def index(self, entity_type: str) -> Dict[str, Dict[str, Any]]:
        with self._lock:
            return self._load_index(entity_type)

    def _load_index(self, entity_type: str) -> Dict[str, Dict[str, Any]]:
        if entity_type not in self._indexes:
            path = self.index_path(entity_type)
            try:
                self._indexes[entity_type] = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
            except Exception as exc:
                log.error("Fehler beim Laden von %s: %s", path, exc)
                self._indexes[entity_type] = {}
        return self._indexes[entity_type]

    def save_index(self) -> None:
        with self._lock:
            self._save_index()

    def _save_index(self) -> None:
        for entity_type in sorted(self._dirty):
            path = self.index_path(entity_type)
            path.parent.mkdir(parents=True, exist_ok=True)
            data = dict(sorted(self.index(entity_type).items(), key=lambda item: item[0].lower()))
            path.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
        self._dirty.clear()

    # ── Ordner ────────────────────────────────────────────────────────────

    def _new_slug(self, entity_type: str, name: str) -> str:
        base = make_slug(name)
        taken = {item["slug"] for item in self.index(entity_type).values()}
        slug, number = base, 2
        while slug in taken:
            slug, number = f"{base}-{number}", number + 1
        return slug

    def folder(self, entity_type: str, name: str, create: bool = True) -> Optional[Path]:
        """Ordner einer Entität. Neue Namen bekommen beim ersten Aufruf einen Slug."""
        with self._lock:
            return self._folder(entity_type, name, create)

    def _folder(self, entity_type: str, name: str, create: bool) -> Optional[Path]:
        item = self.index(entity_type).get(name)
        if item is None:
            if not create:
                return None
            slug = self._new_slug(entity_type, name)
            item = {"slug": slug, "path": shard_path(slug)}
            self.index(entity_type)[name] = item
            self._dirty.add(entity_type)
        return self.base_dir / entity_type / item["path"]

    def image_dir(self, entity_type: str, name: str) -> Path:
        return self.folder(entity_type, name) / "images"

    # ── entity.json ───────────────────────────────────────────────────────

    def load(self, entity_type: str, name: str) -> Dict[str, Any]:
        folder = self.folder(entity_type, name, create=False)
        path = folder / "entity.json" if folder else None
        if not path or not path.exists():
            return {}
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            log.error("Fehler beim Laden von %s: %s", path, exc)
            return {}

    def save(self, entity_type: str, name: str, data: Dict[str, Any], summary: Optional[Dict[str, Any]] = None) -> Path:
        """Schreibt entity.json und trägt die Kurzinfo (summary) in den Index ein."""
        folder = self.folder(entity_type, name)
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / "entity.json"
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        if summary:
            with self._lock:
                self.index(entity_type)[name].update(summary)
                self._dirty.add(entity_type)
        return path
