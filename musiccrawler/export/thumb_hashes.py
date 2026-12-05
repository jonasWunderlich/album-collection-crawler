"""
thumbHash pro Album für library.json: unscharfe Vorschau des Covers, bis das echte Bild geladen ist.

Gerechnet wird aus den lokalen Cover-Dateien (kein Netzwerk): zuerst das Thumbnail
export/thumb/<jahr>/<name>.webp, sonst das Original album_covers/org/<jahr>/<name>.jpg.
Die Hashes liegen in einem Cache (Standard: export/thumbhash-cache.json, außerhalb des Quarkus-Ordners)
und werden nur neu gerechnet, wenn sich die Cover-Datei geändert hat (Größe oder Änderungszeit).
"""

import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

from ..covers.paths import IMAGE_EXTENSIONS, ORIGINALS_DIR, THUMBS_DIR
from ..covers.thumbhash import image_thumb_hash

log = logging.getLogger(__name__)

DEFAULT_CACHE_FILE = "export/thumbhash-cache.json"


@dataclass
class ThumbHashSettings:
    enabled: bool = True
    cache_file: str = DEFAULT_CACHE_FILE
    thumbs_dir: str = str(THUMBS_DIR)
    originals_dir: str = str(ORIGINALS_DIR)

    @classmethod
    def from_config(cls, cfg: Optional[Dict[str, Any]]) -> "ThumbHashSettings":
        cfg = cfg or {}
        return cls(**{k: cfg[k] for k in cls.__dataclass_fields__ if k in cfg})


class ThumbHashCache:
    """{ "<jahr>/<name>": {"file": ..., "size": ..., "mtime": ..., "thumbHash": ...} } als JSON-Datei."""

    def __init__(self, path: Path):
        self.path = path
        self.entries: Dict[str, Dict[str, Any]] = {}
        self.changed = False
        if path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                self.entries = data if isinstance(data, dict) else {}
            except Exception as exc:
                log.warning("ThumbHash-Cache %s nicht lesbar, wird neu aufgebaut: %s", path, exc)

    def get(self, key: str, file: Path) -> Optional[str]:
        entry = self.entries.get(key)
        if not entry:
            return None
        stat = file.stat()
        if entry.get("file") == file.name and entry.get("size") == stat.st_size and entry.get("mtime") == int(stat.st_mtime):
            return entry.get("thumbHash")
        return None

    def put(self, key: str, file: Path, value: str) -> None:
        stat = file.stat()
        self.entries[key] = {"file": file.name, "size": stat.st_size, "mtime": int(stat.st_mtime), "thumbHash": value}
        self.changed = True

    def save(self) -> None:
        if not self.changed:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.entries, indent=1, ensure_ascii=False, sort_keys=True), encoding="utf-8")
        self.changed = False


def _cover_key(url_cover: str) -> str:
    """'cover/1979/germs--gi.webp' -> '1979/germs--gi' (Jahr und Dateiname ohne Endung)."""
    parts = url_cover.strip("/").split("/")
    if len(parts) < 2:
        return ""
    return f"{parts[-2]}/{Path(parts[-1]).stem}"


def find_cover_file(key: str, settings: ThumbHashSettings) -> Optional[Path]:
    """Lokale Cover-Datei zum Schlüssel: Thumbnail (webp) vor Original."""
    year, stem = key.split("/", 1)
    for folder in (Path(settings.thumbs_dir), Path(settings.originals_dir)):
        for ext in (".webp",) + IMAGE_EXTENSIONS:
            candidate = folder / year / f"{stem}{ext}"
            if candidate.is_file():
                return candidate
    return None


def add_thumb_hashes(albums: List[Dict[str, Any]], settings: ThumbHashSettings) -> Dict[str, int]:
    """Setzt thumbHash (Base64) bei allen Alben mit lokalem Cover. Gibt Zähler für die Ausgabe zurück."""
    counts = {"albums": 0, "computed": 0, "cached": 0, "missing": 0, "failed": 0}
    cache = ThumbHashCache(Path(settings.cache_file))
    try:
        for item in albums:
            key = _cover_key(str(item.get("urlCover") or ""))
            file = find_cover_file(key, settings) if key else None
            if not file:
                counts["missing"] += 1
                continue
            value = cache.get(key, file)
            if value:
                counts["cached"] += 1
            else:
                try:
                    value = image_thumb_hash(file)
                except Exception as exc:
                    log.info("  ThumbHash nicht berechnet (%s): %s", file, exc)
                    counts["failed"] += 1
                    continue
                cache.put(key, file, value)
                counts["computed"] += 1
            item["thumbHash"] = value
            counts["albums"] += 1
    finally:
        cache.save()  # auch bei Abbruch: bereits gerechnete Hashes behalten
    return counts
