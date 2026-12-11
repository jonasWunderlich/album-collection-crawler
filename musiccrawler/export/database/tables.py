"""
Die Einträge der Exporter in Tabellenzeilen übersetzen (ohne Datenbank-Zugriff).

    album       Album aus library.json (angereichert) + key + Album-Details aus export_fields.json
    periodText  die KI-Texte aus year.json/decade.json; die Zusammenfassungen rechnet Quarkus selbst
    overview    world.json als Ganzes
Die übrigen Tabellen (artist, label, genre, style, country, city) übernehmen die Einträge unverändert.
"""

import logging
from pathlib import Path
from typing import Any, Dict, List

from ...core.album_texts import DEFAULT_TEXTS_DIR, load_texts
from ...core.library import normalize_album
from ..fields.album import build_details
from ..fields.config import FieldSpec
from ..library import album_key, make_match_key

log = logging.getLogger(__name__)

# Felder der Alben, die in der Datenbank nicht gebraucht werden: die Texte stehen jetzt direkt in den Details,
DROPPED_ALBUM_FIELDS = ("urlTexts", "hidden")  # hidden: versteckte Alben werden gar nicht exportiert


def _unique_key(key: str, used: set) -> str:
    if key not in used:
        return key
    number = 2
    while f"{key}-{number}" in used:
        number += 1
    log.warning("Datenbank: Album-Schlüssel %s doppelt, der zweite heißt %s-%d.", key, key, number)
    return f"{key}-{number}"


def album_rows(albums: List[Dict[str, Any]], crawl_lookup: Dict[str, Dict[str, Any]], specs: List[FieldSpec],
               texts_dir: Path = DEFAULT_TEXTS_DIR) -> List[Dict[str, Any]]:
    rows = []
    used: set = set()
    for item in albums:
        key = _unique_key(album_key(item), used)
        used.add(key)
        row = {"key": key, **{k: v for k, v in item.items() if k not in DROPPED_ALBUM_FIELDS}}
        if specs:
            artist = item.get("albumArtist") or item.get("artist")
            entry = crawl_lookup.get(make_match_key(artist, item.get("title") or item.get("album"))) or {}
            texts = load_texts(normalize_album(item), texts_dir)
            for name, value in build_details(specs, item, entry, texts).items():
                if name in row:
                    log.warning("Datenbank: Album-Detail '%s' heißt wie ein Feld aus library.json und wird übersprungen.", name)
                    continue
                row[name] = value
        rows.append(row)
    return rows


def period_text_rows(years: List[Dict[str, Any]], decades: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Eine Zeile pro Zeitraum und Sprache: kind year/decade, period 1979 bzw. 1970, lang, text, model, generatedAt."""
    rows = []
    for kind, entries in (("year", years), ("decade", decades)):
        for entry in entries:
            source = entry.get("textSource") or {}
            for lang, text in (entry.get("text") or {}).items():
                rows.append({"kind": kind, "period": entry[kind], "lang": lang, "text": text,
                             "source": source.get("type"), "model": source.get("model"), "generatedAt": source.get("generatedAt")})
    return rows


def overview_rows(world: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [{"name": "world", "content": world}] if world else []
