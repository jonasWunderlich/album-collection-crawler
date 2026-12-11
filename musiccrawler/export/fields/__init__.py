"""
Album-Details für die Datenbank, gesteuert über export_fields.json.

    config.py    export_fields.json laden und prüfen
    sources.py   Rohwerte aus Log-Eintrag und Album-Texten holen ("discogs.tracklist" -> Liste)
    rules.py     Regeln zum Begrenzen und Umformen (fields, maxItems, maxChars, …)
    album.py     Details eines Albums bauen: Quelle(n) holen -> Regeln anwenden -> Feld
"""
