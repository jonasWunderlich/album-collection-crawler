"""
Interaktiver Cover-Download für Listen in lists/*.txt.

    python download_covers.py                 Liste auswählen, Limit wählen, Cover laden
    python download_covers.py --replacements  nur album_covers/replacements verarbeiten
"""

import argparse
import logging
import sys
from pathlib import Path

from ..core.album_log import load_data_log, save_data_log
from ..core.config import load_config
from ..core.run_control import Phase
from ..core.workers import run_parallel, set_workers
from .download import download_cover, record_result
from .lists import parse_music_html, parse_music_txt
from .local_files import process_replacements
from .paths import IMAGE_EXTENSIONS, REPLACEMENTS_DIR


def _cover_failed(entry) -> bool:
    """Ist die Cover-Suche für diesen Log-Eintrag schon einmal gescheitert? (alte Formate zählen nicht)"""
    album_art = entry.get("album_art") if isinstance(entry, dict) else None
    return isinstance(album_art, dict) and album_art.get("status") == "failed"

log = logging.getLogger(__name__)

LISTS_DIR = Path("lists")


def _ask_options():
    """Fragt Liste, Limit und Wiederholung fehlgeschlagener Alben ab. None bei Abbruch."""
    try:
        import questionary
    except ImportError:
        log.warning("questionary ist nicht installiert. Für interaktive Listenauswahl: pip install questionary")
        return None

    LISTS_DIR.mkdir(exist_ok=True)
    files = {f.stem: f for f in sorted(LISTS_DIR.glob("*.txt"))}
    if not files:
        log.info("Keine Dateien mit Format *.txt in %s gefunden.", LISTS_DIR)
        return None

    name = questionary.autocomplete(
        "Welche Datei soll verarbeitet werden? (Suche durch Tippen)", choices=sorted(files, reverse=True)
    ).ask()
    if not name:
        sys.exit(0)
    limit = questionary.select("Maximale Anzahl an Downloads?", choices=["10", "50", "100", "Alle"]).ask()
    if not limit:
        sys.exit(0)
    retry_failed = questionary.confirm("Fehlgeschlagene Alben erneut versuchen?", default=False).ask()
    return files[name], (0 if limit == "Alle" else int(limit)), retry_failed


def _key(album_info) -> str:
    return f"{album_info['artist']} - {album_info['album']}"


def main() -> None:
    parser = argparse.ArgumentParser(description="Cover Downloader & Manager")
    parser.add_argument("--replacements", action="store_true", help="Cover aus album_covers/replacements verarbeiten und nach processed verschieben")
    parser.add_argument("--workers", "-w", type=int, default=None, metavar="N", help="So viele Cover gleichzeitig (Standard: config.json workers)")
    args, _ = parser.parse_known_args()
    set_workers(args.workers or load_config().get("workers", 4))

    if args.replacements:
        process_replacements()
        return
    if REPLACEMENTS_DIR.exists() and any(f.suffix.lower() in IMAGE_EXTENSIONS for f in REPLACEMENTS_DIR.glob("*")):
        log.info("Es wurden Replacement-Cover in %s gefunden. Verarbeite diese...", REPLACEMENTS_DIR)
        process_replacements()

    options = _ask_options()
    if not options:
        return
    input_file, limit, retry_failed = options
    albums = parse_music_txt(input_file) if input_file.suffix.lower() == ".txt" else parse_music_html(input_file)

    counts = {"processed": 0, "success": 0, "failed": 0}
    logs = {}

    def todo():
        for album_info in albums:
            if limit and counts["processed"] >= limit:
                log.info("Limit von %d Verarbeitungen erreicht. Breche ab.", limit)
                return
            year = album_info.get("date", "0000")
            log_data = logs.setdefault(year, load_data_log(year))
            if not retry_failed and _cover_failed(log_data.get(_key(album_info))):
                continue
            counts["processed"] += 1
            yield album_info

    def done(album_info, result):
        ok, source, _ = result
        year = album_info.get("date", "0000")
        record_result(logs[year], _key(album_info), ok, source)
        save_data_log(year, logs[year])
        counts["success" if ok else "failed"] += 1

    with Phase("Cover herunterladen", total=limit or len(albums)) as phase:
        run_parallel(phase, todo(), lambda info: download_cover(info, log_data=logs[info.get("date", "0000")]), label=_key, on_done=done)
    processed, success, failed = counts["processed"], counts["success"], counts["failed"]

    log.info("─" * 50)
    log.info("Fertig!  Echte Verarbeitungen: %d | Erfolgreich: %d | Fehlgeschlagen: %d", processed, success, failed)
