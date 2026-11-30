"""
Album-Logs: die gesammelten Daten pro Album.

Pro Erscheinungsjahr gibt es eine Datei log/<jahr>.json. Darin steht für jedes
Album unter dem Schlüssel "<Künstler> - <Titel>" alles, was die Crawler
gefunden haben (links, discogs, musicbrainz, wikipedia, album_art, ...).
"""

import json
import logging
from pathlib import Path
from typing import Any, Dict, Set

log = logging.getLogger(__name__)

DEFAULT_LOG_DIR = Path("log")


def get_log_path(year: str, log_dir: Path = DEFAULT_LOG_DIR) -> Path:
    """Pfad zur Log-Datei eines Jahres. Unbekannte Jahre landen in 0000.json."""
    clean_year = str(year).strip()
    if not clean_year or clean_year == "None":
        clean_year = "0000"
    return log_dir / f"{clean_year}.json"


def load_data_log(year: str, log_dir: Path = DEFAULT_LOG_DIR) -> Dict[str, Any]:
    """Lädt die Log-Daten eines Jahres (leeres Dict, falls nicht vorhanden oder defekt)."""
    log_file = get_log_path(year, log_dir)
    if not log_file.exists():
        return {}
    try:
        return json.loads(log_file.read_text(encoding="utf-8"))
    except Exception as exc:
        log.error("Fehler beim Laden von %s: %s", log_file, exc)
        return {}


def save_data_log(year: str, data: Dict[str, Any], log_dir: Path = DEFAULT_LOG_DIR) -> None:
    """Speichert die Log-Daten eines Jahres."""
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = get_log_path(year, log_dir)
    try:
        log_file.write_text(json.dumps(data, indent=4, ensure_ascii=False), encoding="utf-8")
    except Exception as exc:
        log.error("Fehler beim Speichern von %s: %s", log_file, exc)


class AlbumLogStore:
    """
    Hält die Log-Dateien im Speicher und schreibt nur geänderte Jahre zurück.

        store = AlbumLogStore()
        entry = store.entry("1979", "Germs - (GI)")
        entry["wikipedia"] = "..."
        store.mark_dirty("1979")
        store.save()
    """

    def __init__(self, log_dir: Path = DEFAULT_LOG_DIR):
        self.log_dir = log_dir
        self._years: Dict[str, Dict[str, Any]] = {}
        self._dirty: Set[str] = set()

    def year(self, year: str) -> Dict[str, Any]:
        """Alle Einträge eines Jahres (wird beim ersten Zugriff geladen)."""
        if year not in self._years:
            self._years[year] = load_data_log(year, self.log_dir)
        return self._years[year]

    def entry(self, year: str, key: str) -> Dict[str, Any]:
        """Der Eintrag eines Albums; wird bei Bedarf leer angelegt."""
        return self.year(year).setdefault(key, {})

    def mark_dirty(self, year: str) -> None:
        self._dirty.add(year)

    def save(self) -> None:
        """Schreibt alle geänderten Jahre auf die Platte."""
        for year in sorted(self._dirty):
            save_data_log(year, self._years[year], self.log_dir)
        self._dirty.clear()
