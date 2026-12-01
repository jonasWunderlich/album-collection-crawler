# Anforderungen

Was der Crawler und der Export für die Quarkus-App leisten sollen. Neue Wünsche kommen unter **Offen**,
erledigte wandern mit PR-Nummer nach **Umgesetzt**.

## Offen

- **Last.fm-Hörzahlen pro Album:** Listener und Playcount je Album über Last.fm `album.getInfo` crawlen. Wie die
  anderen Schritte gilt dabei die 45-Tage-Regel (`retryAfterDays`) für „nicht gefunden“. Die Werte fließen
  anschließend in `popularity` ein, als stärkstes Signal.
- **Discogs-Master statt Release (optional):** `have`/`want` und die Bewertungen der Master-Release abfragen statt
  der konkreten Pressung. Dann wirken bekannte Alben in seltenen Reissue-Pressungen nicht unpopulär. Das kostet
  eine zusätzliche Discogs-Abfrage pro Album.
- **Weitere Export-Dateien für den Quarkus-Ordner (später):** `genre.json`, `style.json`, `country.json`, `city.json`.
  Der Inhalt ist noch festzulegen.

## Umgesetzt

### Export (`export_enriched_library.py`)

- **Quarkus-Ordner (`export.resources_dir`):** Dort landen nur JSON-Dateien: `library.json`, `albumArtists.json`,
  `publisher.json`, `releaseYears.json`, später auch die oben genannten. Album-Texte und Künstler/Labels liegen
  außerhalb, unter `export/album-texts` und `export/entities`; beide Pfade sind konfigurierbar. (#11)
- **library.json:** Versteckte Alben (`hidden: true`) werden entfernt. Jedes Album bekommt `urlCover`,
  `urlWikipedia`, `urlArtist`, `urlAlbum`, `urlVideo` und `urlTexts`.
- **Datumsfelder:** `firstReleaseDate`, `releaseDate` und `releaseDateSource`, alle in camelCase.
  `releaseDate` liegt nie nach `firstReleaseDate`. (#5, #7, #9)
- **Popularität:** `popularity` (0–100) gibt den Rang innerhalb der Bibliothek an. Sie wird aus Discogs have/want
  und Stimmen, MusicBrainz-Stimmen, Wikipedia und Kritiken berechnet. Es gibt nur den Gesamtwert, keine Einzelwerte.
- **albumArtists.json:** ein Eintrag pro Künstler mit:
  - Links, Texten, Orten und Lebensdaten
  - Typ und Mitgliedern
  - Genres, Styles, Tags und Aliasen
  - `discogsId`: zuerst aus `discogs_artist_id` der library, dann aus den Künstlerdaten, Discogs-Links oder
    Album-Credits
  - `myRating`, dazu nur die Zusammenfassung `communityRating`/`communityVotes` (#5, #11)
- **publisher.json:** ein Eintrag pro Label mit:
  - `discogsId`, Typ und Label-Code
  - Ort, Gründung und Auflösung
  - Mutter- und Sublabels
  - Genres und Styles
  - Links, Texten und Bild
  - `firstYear`/`lastYear` der eigenen Alben
  - `myRating` und `communityRating`/`communityVotes`

  Keine Künstlerliste und keine Albenzahl. (#11)

### Crawler

- **Wiederholungen:** Suchen ohne Ergebnis werden erst nach `retryAfterDays` (Standard 45) wiederholt. Das gilt
  für Album-Links, Covers, Album-Texte sowie Künstler und Labels. HTTP 404/410 zählt dabei als „nicht gefunden“. (#8, #10)
- **Lyrics** sind standardmäßig aus. (#2)
- **Konsolenausgabe:** Im Terminal gibt es farbige Log-Level und pro Phase einen Fortschrittsbalken. Er zeigt
  Anzahl, Prozent, Restzeit und den aktuellen Eintrag, dazu die Tasten `s` (überspringen) und `q` (beenden).
  Ohne Terminal, ohne rich oder mit `NO_COLOR` bzw. `MUSICCRAWLER_PLAIN` bleibt die schlichte Ausgabe wie bisher.
