"""
musiccrawler - Crawlt Metadaten und Cover für eine Musiksammlung und baut daraus
eine statische Webseite.

Aufbau:
    core/     Gemeinsame Grundlagen ohne Netz und ohne HTML (Config, Library, Logs, Namen, Laufsteuerung)
    sources/  Je externe Quelle ein Modul: nur "abfragen und parsen"
    enrich/   Was mit den Quellen gemacht wird: Alben (und später Künstler/Labels) anreichern
    covers/   Cover finden, herunterladen und als webp speichern
    website/  HTML-Seiten bauen, ausschließlich aus bereits gesammelten Daten
"""
