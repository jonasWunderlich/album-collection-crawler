"""
Album-Texte für die App: die Dateien aus album_texts/ werden 1:1 kopiert,
das Album in der library.json bekommt den Pfad unter "urlTexts".
"""

import logging
from pathlib import Path
from typing import Any, Dict, List

from ..core.album_texts import DEFAULT_TEXTS_DIR, texts_path
from ..core.library import normalize_album
from .files import copy_file

log = logging.getLogger(__name__)


def export_album_texts(albums: List[Dict[str, Any]], out_dir: Path, url_prefix: str, source_dir: Path = DEFAULT_TEXTS_DIR) -> Dict[str, int]:
    """
    albums:      Alben der exportierten library.json (werden um urlTexts ergänzt)
    out_dir:     Zielordner, z. B. <resources>/album-texts
    url_prefix:  so steht der Pfad in urlTexts, z. B. "album-texts"
    """
    counts = {"albums": 0, "copied": 0}
    for item in albums:
        source = texts_path(normalize_album(item), source_dir)
        if not source.exists():
            continue
        relative = source.relative_to(source_dir).as_posix()
        if copy_file(source, out_dir / relative):
            counts["copied"] += 1
        item["urlTexts"] = f"{url_prefix}/{relative}"
        counts["albums"] += 1
    return counts
