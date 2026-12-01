"""
Cover herunterladen.

Reihenfolge pro Album:
  0. album_covers/replacements  (ersetzt auch vorhandene Cover)
  1. schon vorhanden?           (fehlendes Thumbnail wird nachgeneriert)
  2. album_covers/local         (Fuzzy-Suche)
  3. Bandcamp (nur mit ALBUM_LINK), Cover Art Archive, Last.fm, iTunes
     bei mehreren Künstlern ("A, B") ohne Treffer noch einmal mit dem ersten Künstler

Das Ergebnis steht im Album-Log unter album_art (mit Datum unter "checked"). Alben, für die
in den letzten retryAfterDays Tagen (config.json, Standard 45) kein Cover gefunden wurde,
werden übersprungen.
"""

import datetime
import logging
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

from ..core.album_log import load_data_log, save_data_log
from ..core.naming import get_cover_filename
from ..core.run_control import Phase
from ..core.workers import run_parallel
from ..enrich.step_status import DEFAULT_RETRY_AFTER_DAYS, not_found_recently, today
from ..sources import bandcamp, coverart, itunes, lastfm
from .local_files import fuzzy_local_search, process_replacements
from .paths import FUZZY_THRESHOLD, LOCAL_DIR, MAX_ORIGINAL_WIDTH, ORIGINALS_DIR, PROCESSED_DIR, REPLACEMENTS_DIR, THUMBS_DIR
from .storage import move_to_processed, save_cover

log = logging.getLogger(__name__)


def _album_link_from_log(artist: str, album: str, year: str, log_data: Optional[dict]) -> str:
    key = f"{artist} - {album}"
    if log_data is None:
        log_data = load_data_log(year)
    return (log_data.get(key, {}).get("links", {}).get("ALBUM_LINK") or "").strip()


def _from_online_sources(artist: str, album: str, album_link: str) -> Optional[Tuple[bytes, str]]:
    """Fragt die Online-Quellen der Reihe nach ab. Gibt (Bilddaten, Quellenname) zurück."""
    if album_link.startswith("http"):
        data = bandcamp.fetch_cover(album_link)
        if data:
            return data, "Bandcamp"
    for name, fetcher in (
        ("Cover Art Archive", coverart.fetch_cover),
        ("Last.fm", lastfm.fetch_album_cover),
        ("iTunes", lambda a, b: itunes.fetch_album_cover(a, b, size=MAX_ORIGINAL_WIDTH)),
    ):
        data = fetcher(artist, album)
        if data:
            return data, name
    return None


_local_files = threading.Lock()


def download_cover(album_info: Dict[str, Any], log_data: Optional[dict] = None) -> Tuple[bool, str, Optional[str]]:
    """
    Besorgt das Cover eines Albums.
    album_info: {"artist", "album", "date", optional "album_link"}
    Gibt (Erfolg, Quelle oder Grund, Dateiname) zurück.
    """
    artist = album_info["artist"]
    album = album_info["album"]
    year = album_info.get("date", "0000")
    filename = get_cover_filename(artist, album, extension="jpg")
    original = ORIGINALS_DIR / year / filename
    thumb = THUMBS_DIR / year / (original.stem + ".webp")

    # lokale Dateien werden verschoben: nie zwei Worker gleichzeitig auf denselben Ordnern
    with _local_files:
        if REPLACEMENTS_DIR.exists():
            replacement = fuzzy_local_search(artist, album, [REPLACEMENTS_DIR], FUZZY_THRESHOLD)
            if replacement:
                log.info("  ✓ Replacement-Cover gefunden: %s", replacement.name)
                save_cover(replacement.read_bytes(), filename, year)
                move_to_processed(replacement, PROCESSED_DIR)
                return True, f"Replacement ({replacement.name})", filename

    if original.exists() and thumb.exists():
        return True, "Bereits vorhanden", filename
    if original.exists():
        log.info("  → Original vorhanden, generiere fehlendes Thumbnail...")
        save_cover(original.read_bytes(), filename, year)
        return True, "Thumbnail nachgeneriert", filename

    log.info("Suche Cover: %s – %s (%s)", artist, album, year)

    with _local_files:
        if LOCAL_DIR.exists():
            local = fuzzy_local_search(artist, album, [LOCAL_DIR], FUZZY_THRESHOLD)
            if local:
                save_cover(local.read_bytes(), filename, year)
                move_to_processed(local, PROCESSED_DIR)
                return True, f"Local ({local.name})", filename

    album_link = (album_info.get("album_link") or "").strip() or _album_link_from_log(artist, album, year, log_data)
    result = _from_online_sources(artist, album, album_link)
    if not result and "," in artist:
        first_artist = artist.split(",")[0].strip()
        log.info("  → Kein Treffer. Versuche Fallback: %s", first_artist)
        result = _from_online_sources(first_artist, album, album_link)

    if result:
        data, source = result
        save_cover(data, filename, year)
        log.info("  ✓ Gefunden via %s", source)
        return True, source, filename

    log.warning("  ✗ Kein Cover gefunden für: %s - %s", artist, album)
    return False, "Not found", None


def record_result(log_data: Dict[str, Any], key: str, ok: bool, source: str) -> None:
    """Vermerkt das Ergebnis im Album-Log unter album_art."""
    album_art = {"status": "success" if ok else "failed", "timestamp": time.ctime(), "checked": today()}
    album_art["source" if ok else "reason"] = source
    log_data.setdefault(key, {})["album_art"] = album_art


def _checked_date(album_art: Dict[str, Any]) -> str:
    """Datum der letzten Suche; ältere Einträge haben nur 'timestamp' im ctime-Format."""
    if album_art.get("checked"):
        return album_art["checked"]
    try:
        return datetime.datetime.strptime(album_art.get("timestamp", ""), "%a %b %d %H:%M:%S %Y").date().isoformat()
    except ValueError:
        return ""


def failed_recently(album_art: Dict[str, Any], days: int) -> bool:
    """Wurde in den letzten `days` Tagen vergeblich nach dem Cover gesucht?"""
    if not isinstance(album_art, dict) or album_art.get("status") != "failed":
        return False
    return not_found_recently({"status": "not_found", "checked": _checked_date(album_art)}, days)


def _album_info(item: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "artist": item.get("display_artist") or item.get("artist"),
        "album": item.get("title") or item.get("album"),
        "date": str(item.get("releaseYear") or item.get("date") or "0000"),
        "album_link": item.get("album_link") or "",
    }


def download_missing_covers(missing_covers: List[Dict[str, Any]], retry_after_days: int = DEFAULT_RETRY_AFTER_DAYS) -> Phase:
    """
    Lädt Cover für eine Liste normalisierter Alben und vermerkt das Ergebnis in den Logs.
    retry_after_days: Alben, die in dieser Zeit schon vergeblich gesucht wurden, auslassen (0 = alle versuchen).
    """
    if REPLACEMENTS_DIR.exists():
        process_replacements()

    logs: Dict[str, Dict[str, Any]] = {}
    todo = []
    for item in missing_covers:
        info = _album_info(item)
        log_data = logs.setdefault(info["date"], load_data_log(info["date"]))
        album_art = log_data.get(f"{info['artist']} - {info['album']}", {}).get("album_art", {})
        if not failed_recently(album_art, retry_after_days):
            todo.append(info)
    if len(todo) < len(missing_covers):
        log.info("%d Alben übersprungen: in den letzten %d Tagen schon vergeblich gesucht.", len(missing_covers) - len(todo), retry_after_days)

    def key_of(album_info: Dict[str, Any]) -> str:
        return f"{album_info['artist']} - {album_info['album']}"

    def done(album_info: Dict[str, Any], result: Tuple[bool, str, Optional[str]]) -> None:
        ok, source, _ = result
        log_data = logs[album_info["date"]]
        record_result(log_data, key_of(album_info), ok, source)
        save_data_log(album_info["date"], log_data)

    with Phase("Cover herunterladen", total=len(todo)) as phase:
        run_parallel(phase, todo, lambda info: download_cover(info, log_data=logs[info["date"]]), label=key_of, on_done=done)
    return phase
