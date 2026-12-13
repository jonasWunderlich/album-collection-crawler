"""
musiccrawler - Crawlt Metadaten und Cover für eine Musiksammlung und exportiert sie als music.db.

Aufbau:
    core/     Gemeinsame Grundlagen ohne Netz (Config, Library, Logs, Namen, Laufsteuerung, Ablagen)
    sources/  Je externe Quelle ein Modul: nur "abfragen und parsen"
    enrich/   Was mit den Quellen gemacht wird: Alben, Künstler/Labels, Genres/Styles, Orte anreichern
    covers/   Cover finden, herunterladen und als webp speichern
    export/   Aus den Ablagen auswerten und die music.db schreiben, ohne Netz (außer KI-Texte)
"""
