"""
Lange Album-Texte: Wikipedia-Artikel, Bandcamp-Beschreibung, Lyrics, Kritiken.

Die Jahres-Logs (log/<jahr>.json) sind teils schon 40 MB groß. Damit sie
schnell bleiben, liegen die langen Texte in einer eigenen Datei pro Album:

    album_texts/<jahr>/<erster buchstabe>/<cover-stem>.json
    album_texts/1979/g/germs--gi.json

Der Dateiname ist derselbe Stamm wie beim Cover. Durch die Unterordner pro
Anfangsbuchstabe liegen in keinem Ordner tausende Dateien. Im Log-Eintrag
steht unter "texts" nur, welcher Schritt wann gelaufen ist und ob er etwas
gefunden hat.
"""

import json
import logging
from pathlib import Path
from typing import Any, Dict

from .naming import get_cover_stem

log = logging.getLogger(__name__)

DEFAULT_TEXTS_DIR = Path("album_texts")


def texts_path(album: Dict[str, Any], base_dir: Path = DEFAULT_TEXTS_DIR) -> Path:
    """Pfad der Text-Datei eines normalisierten Albums."""
    stem = get_cover_stem(album["display_artist"], album["title"])
    shard = stem[0] if stem[0].isalpha() else "0-9"
    return base_dir / (album["releaseYear"] or "0000") / shard / f"{stem}.json"


def load_texts(album: Dict[str, Any], base_dir: Path = DEFAULT_TEXTS_DIR) -> Dict[str, Any]:
    path = texts_path(album, base_dir)
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        log.error("Fehler beim Laden von %s: %s", path, exc)
        return {}


def save_texts(album: Dict[str, Any], texts: Dict[str, Any], base_dir: Path = DEFAULT_TEXTS_DIR) -> Path:
    path = texts_path(album, base_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    texts = {"album": album["log_key"], **{k: v for k, v in texts.items() if k != "album"}}
    path.write_text(json.dumps(texts, indent=2, ensure_ascii=False), encoding="utf-8")
    return path
