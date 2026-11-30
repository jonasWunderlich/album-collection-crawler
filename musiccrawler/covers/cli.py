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
from ..core.run_control import Phase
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


def main() -> None:
    parser = argparse.ArgumentParser(description="Cover Downloader & Manager")
    parser.add_argument("--replacements", action="store_true", help="Cover aus album_covers/replacements verarbeiten und nach processed verschieben")
    args, _ = parser.parse_known_args()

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

    processed = success = failed = 0
    logs = {}
    with Phase("Cover herunterladen", total=limit or len(albums)) as phase:
        for album_info in albums:
            if phase.stopped:
                break
            if limit and processed >= limit:
                log.info("Limit von %d Verarbeitungen erreicht. Breche ab.", limit)
                break

            year = album_info.get("date", "0000")
            key = f"{album_info['artist']} - {album_info['album']}"
            log_data = logs.setdefault(year, load_data_log(year))
            if not retry_failed and _cover_failed(log_data.get(key)):
                continue

            processed += 1
            phase.step(key)
            ok, source, _ = download_cover(album_info, log_data=log_data)
            record_result(log_data, key, ok, source)
            save_data_log(year, log_data)
            success += ok
            failed += not ok

    log.info("─" * 50)
    log.info("Fertig!  Echte Verarbeitungen: %d | Erfolgreich: %d | Fehlgeschlagen: %d", processed, success, failed)
