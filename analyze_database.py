#!/usr/bin/env python3
"""
analyze_database.py - zeigt, was in der music.db wie viel Platz braucht (nur lesen, ändert nichts).

    python analyze_database.py                          # Datei aus config.json -> export.database.file
    python analyze_database.py /pfad/zur/music.db --top 40 --albums 30

Ausgabe: Größe pro Tabelle, die größten Spalten (gesamt, Anteil, wie viele Zeilen gefüllt, Durchschnitt, größter
Wert), die langen Texte in den json-Spalten (Wikipedia-Artikel, Reviews, Künstler-Texte …) und die größten Alben
mit ihren größten Spalten. Daraus lässt sich ablesen, welche Regeln in export_fields.json am meisten bringen.
"""

import argparse
import sys
from pathlib import Path

from musiccrawler.core.config import load_config
from musiccrawler.export.database.report import report


def main() -> None:
    parser = argparse.ArgumentParser(description="Größenauswertung der music.db")
    parser.add_argument("database", nargs="?", type=Path, default=None, help="Pfad zur music.db (sonst export.database.file)")
    parser.add_argument("--config", "-c", type=Path, default=Path("config.json"))
    parser.add_argument("--top", type=int, default=25, help="so viele Spalten anzeigen")
    parser.add_argument("--albums", type=int, default=15, help="so viele Alben anzeigen")
    args = parser.parse_args()
    path = args.database
    if path is None:
        path = Path(((load_config(args.config).get("export") or {}).get("database") or {}).get("file") or "music.db")
    if not path.exists():
        sys.exit(f"Datenbank {path} nicht gefunden.")
    print(report(path, top=args.top, albums=args.albums))


if __name__ == "__main__":
    main()
