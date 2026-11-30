"""
Lokale Cover-Dateien.

- album_covers/local:        Bilder werden per Fuzzy-Suche einem Album zugeordnet
- album_covers/replacements: Bilder ersetzen ein vorhandenes Cover (Name "Künstler - Album" oder "kuenstler--album")
Verarbeitete Dateien wandern nach album_covers/processed.
"""

import json
import logging
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from ..core.album_log import load_data_log, save_data_log
from ..core.naming import get_cover_filename, get_cover_stem, sanitize_filename
from .paths import FUZZY_THRESHOLD, IMAGE_EXTENSIONS, PROCESSED_DIR, REPLACEMENTS_DIR
from .storage import move_to_processed, save_cover

try:
    from thefuzz import fuzz
except ImportError:  # Fuzzy-Suche ist optional
    fuzz = None

log = logging.getLogger(__name__)


def _normalize(stem: str) -> str:
    return re.sub(r"[\s_\-]+", " ", stem.lower()).strip()


def _similarity(a: str, b: str) -> int:
    return max(fuzz.ratio(a, b), fuzz.ratio(_normalize(a), _normalize(b)))


def fuzzy_local_search(artist: str, album: str, search_dirs: List[Path], threshold: int) -> Optional[Path]:
    """Sucht in den Ordnern das Bild, dessen Dateiname am besten zu Künstler und Album passt."""
    if not fuzz:
        log.warning("thefuzz ist nicht installiert. Fuzzy search deaktiviert.")
        return None

    target = get_cover_stem(artist, album)
    best_match, best_score = None, 0
    for directory in search_dirs:
        if not directory.exists():
            continue
        for file in directory.glob("*"):
            if file.suffix.lower() not in IMAGE_EXTENSIONS:
                continue
            score = _similarity(target, sanitize_filename(file.stem))
            if score > best_score:
                best_match, best_score = file, score

    if best_score >= threshold:
        log.info("  ✓ Fuzzy Treffer (%d%%): %s", best_score, best_match.name)
        return best_match
    return None


def _album_artist_and_title(item: Dict[str, Any]):
    return item.get("albumArtist") or item.get("artist"), item.get("title") or item.get("album")


def _match_album(target_stem: str, albums: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Findet das Album zu einem Datei-Stamm: erst exakt, dann per Fuzzy-Suche."""
    for item in albums:
        if get_cover_stem(*_album_artist_and_title(item)) == target_stem:
            return item

    if not fuzz:
        return None
    matched, best_score = None, 0
    for item in albums:
        score = _similarity(target_stem, get_cover_stem(*_album_artist_and_title(item)))
        if score > best_score:
            best_score = score
            if score >= FUZZY_THRESHOLD:
                matched = item
                if score == 100:
                    break
    return matched


def process_replacements(library_file: Path = Path("library.json")) -> int:
    """
    Ordnet die Bilder in album_covers/replacements Alben der library zu, ersetzt deren
    Cover und verschiebt die Dateien nach album_covers/processed.
    Gibt die Anzahl ersetzter Cover zurück.
    """
    if not REPLACEMENTS_DIR.exists():
        return 0
    files = [f for f in REPLACEMENTS_DIR.glob("*") if f.suffix.lower() in IMAGE_EXTENSIONS]
    if not files:
        return 0

    log.info("Verarbeite Replacements: %d Dateien in %s gefunden.", len(files), REPLACEMENTS_DIR)
    if not library_file.exists():
        log.warning("Library-Datei %s nicht gefunden für Replacements-Verarbeitung.", library_file)
        return 0
    try:
        library = json.loads(library_file.read_text(encoding="utf-8"))
    except Exception as exc:
        log.error("Fehler beim Laden von %s: %s", library_file, exc)
        return 0
    albums = library if isinstance(library, list) else library.get("albums", [])

    replaced = 0
    logs: Dict[str, Dict[str, Any]] = {}
    for file in files:
        if " - " in file.stem:
            artist_part, album_part = file.stem.split(" - ", 1)
        elif "--" in file.stem:
            artist_part, album_part = file.stem.split("--", 1)
        else:
            artist_part, album_part = file.stem, ""

        matched = _match_album(get_cover_stem(artist_part, album_part), albums)
        if not matched:
            log.warning("  ✗ Kein passendes Album in Library gefunden für: %s", file.name)
            continue

        artist, title = _album_artist_and_title(matched)
        year = str(matched.get("releaseYear") or matched.get("year") or "0000").strip()
        filename = get_cover_filename(artist, title, extension="jpg")
        save_cover(file.read_bytes(), filename, year)
        move_to_processed(file, PROCESSED_DIR)
        replaced += 1

        year_log = logs.setdefault(year, load_data_log(year))
        display_artist = ", ".join(artist) if isinstance(artist, list) else artist
        year_log.setdefault(f"{display_artist} - {title}", {})["album_art"] = {
            "status": "success",
            "timestamp": time.ctime(),
            "source": f"Replacement ({file.name})",
        }
        save_data_log(year, year_log)
        log.info("  ✓ [%d/%d] Replacement angewendet: %s -> %s/%s", replaced, len(files), file.name, year, filename)

    log.info("Replacements abgeschlossen: %d von %d Dateien ersetzt und nach %s verschoben.", replaced, len(files), PROCESSED_DIR)
    return replaced
