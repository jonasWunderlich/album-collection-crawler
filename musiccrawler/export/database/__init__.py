"""
Die SQLite-Datenbank für die Quarkus-App (ersetzt die einzelnen JSON-Dateien).

    schema.py   welche Tabellen es gibt, ihre Schlüssel, Schema-Version
    rows.py     Einträge (dicts) -> Spalten und Zeilen; Listen/Objekte werden JSON-Text
    writer.py   baut die Datei komplett neu (Temp-Datei, Prüfungen, dann atomar umbenennen)
    checks.py   Prüfungen vor dem Umbenennen
"""
