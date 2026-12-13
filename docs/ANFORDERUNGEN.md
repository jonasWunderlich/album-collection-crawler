# Anforderungen

Was der Crawler und der Export für die Quarkus-App leisten sollen. Neue Wünsche kommen unter **Offen**,
erledigte wandern mit PR-Nummer nach **Umgesetzt**.

## Offen

- **music.db verkleinern (später, nach Sichtung auf der Webseite):** Erster echter Export (2026-12-11): 641 MB bei
  53.480 Alben, fast alles lange Texte (`artist.about` 143 MB, `album.wikipedia` 61 MB, `album.reviews` 30 MB).
  Für die Performance unkritisch (große Spalten stehen am Zeilenende), kostet nur Platz und Kopierzeit. Jonas will
  die Texte erst auf der Webseite sehen und dann entscheiden. Ideen, gemessen mit `python analyze_database.py`:
  Paket A nur über `export_fields.json` (~110–125 MB): Wikipedia nur `summary` (~60 MB), Reviews `maxChars` 1000,
  Track-Gastmusiker weg, Videos `maxItems` 5, Bandcamp `maxChars` 2000. Paket B braucht Code (Regeln auch für
  Künstler/Labels/Orte, ~125–165 MB): `about`-Texte von Künstlern, Labels, Städten, Styles kürzen oder nur
  Zusammenfassungen.
- **Spotify-, Apple-Music- und RateYourMusic-Links pro Album** crawlen (Quellen siehe [DATENKATALOG.md](DATENKATALOG.md)).
- **Datenkatalog pflegen:** [DATENKATALOG.md](DATENKATALOG.md) listet, was gesammelt und was davon exportiert wird;
  jede Änderung an Crawl-Schritten oder Exportfeldern wird dort nachgetragen.
- **Last.fm-Hörzahlen pro Album:** Listener und Playcount je Album über Last.fm `album.getInfo` crawlen. Wie die
  anderen Schritte gilt dabei die 45-Tage-Regel (`retryAfterDays`) für „nicht gefunden“. Die Werte fließen
  anschließend in `popularity` ein, als stärkstes Signal.
- **Discogs-Master statt Release (optional):** `have`/`want` und die Bewertungen der Master-Release abfragen statt
  der konkreten Pressung. Dann wirken bekannte Alben in seltenen Reissue-Pressungen nicht unpopulär. Das kostet
  eine zusätzliche Discogs-Abfrage pro Album.

- **KI-Texte auf Englisch (optional):** `export.periods.texts.languages` um `"en"` erweitern, sobald das Frontend
  zweisprachig ist (kostet einen zweiten Text pro Zeitraum).

## Umgesetzt

### Aufräumen (Dezember 2026)

- **Altlasten entfernt:** alter JSON-Export (`--json`, Album-Texte-Kopie mit `urlTexts`), statische HTML-Website
  (Crawl-Auswahl jetzt in `musiccrawler/enrich/selection.py`), `summarize_missing_metadata.py`. Export-Ablauf in
  `musiccrawler/export/run.py`. Ruff (`pyproject.toml`) und GitHub Actions (pytest + ruff bei jedem PR).
- **`crawl.py` statt `generate_site.py`, nur noch Bilder in `export/entities`:** der Crawl heißt jetzt `crawl.py`
  (`generate_site.py` startet ihn noch für alte Aufrufe); der Export kopiert nur noch die Bilder, keine
  `entity.json`/`index.json` mehr (las niemand).

### Export (`export_enriched_library.py`)

- **Bandcamp-ID für den Embedded Player (PR #55):** `album.bandcamp` enthält `albumId` (bzw. `trackId` bei einer
  Track-Seite). Neue Alben bekommen die ID beim Schritt `bandcamp`, bestehende über den Schritt `bandcampId`
  (lädt nur die Bandcamp-Seite, ändert keine anderen Texte).

- **SQLite-Datenbank statt JSON-Dateien:** Der Export schreibt eine Datei `music.db` ins Quarkus-Projekt neben
  `resources` (`export.database.file`), die alle bisherigen JSONs ersetzt: eine Tabelle pro früherer Datei, Spalten
  wie die JSON-Felder, Listen/Objekte als JSON-Text, Verknüpfung über Namen. Jahre/Jahrzehnte nur noch als KI-Texte
  (`periodText`), die Zusammenfassungen rechnet Quarkus. Pro Album zusätzlich Details, gesteuert über
  `export_fields.json` (an/aus, Regeln wie `maxItems`, `maxChars`, `fields`): an sind Typ, Release-Land, Tracklist,
  Discogs-Credits, Bandcamp-Credits (getrennt), Notizen, Videos, Links, Wikipedia, Reviews, Bandcamp-Text; aus
  (vorerst) secondaryTypes, Labels, Format, Bandcamp-Tags, Firmen, MusicBrainz-Genres. `--json` schreibt
  zusätzlich die alten Dateien. Aufbau für die App: [SQLITE-SCHNITTSTELLE.md](SQLITE-SCHNITTSTELLE.md),
  Konzept: [KONZEPT-SQLITE.md](archiv/KONZEPT-SQLITE.md), [KONZEPT-FELDKONFIGURATION.md](KONZEPT-FELDKONFIGURATION.md). (#48)
- **Quarkus-Ordner (`export.resources_dir`):** Dort landen nur JSON-Dateien: `library.json`, `albumArtists.json`,
  `publisher.json`, `releaseYears.json`, `genres.json`, `styles.json`, `countries.json`, `cities.json`, `world.json`, `year.json`, `decade.json`. Album-Texte und Künstler/Labels liegen
  außerhalb, unter `export/album-texts` und `export/entities`; beide Pfade sind konfigurierbar. (#11)
- **library.json:** Versteckte Alben (`hidden: true`) werden entfernt. Jedes Album bekommt `urlCover`,
  `urlWikipedia`, `urlArtist`, `urlAlbum`, `urlVideo` und `urlTexts`.
- **Bundesstaat/Region bei Städten:** Steht im Stadtfeld ein Komma, ist der Teil davor die Stadt und der Teil danach
  `state`: `"Chicago, IL"` → `"city": "Chicago"`, `"state": "IL"`; `"London, Greater London"` → `"city": "London"`,
  `"state": "Greater London"` (library.json und cities.json). Ein Ländercode nach dem Komma ist kein state
  („London, UK“, „Berlin, DE“ bei DE). Städte mit und ohne Zusatz teilen sich einen Eintrag (`Chicago, US`), die
  Schlüssel und damit KI-Texte bleiben unverändert. Beim Zuordnen gewinnt ein Ort, dessen Beschreibung den state
  nennt (Portland, ME statt Portland, OR); nennt ihn keiner, entscheidet die Bekanntheit. Schon zugeordnete Städte
  mit Zusatz werden einmal neu geprüft. (#29)
- **Cover-Vorschau (`thumbHash`):** Jedes Album mit lokalem Cover bekommt in library.json einen
  [ThumbHash](https://evanw.github.io/thumbhash/) (Base64, ca. 25 Byte). Das Frontend malt daraus sofort eine unscharfe
  Vorschau (Farben und Grobform, kann Transparenz) und blendet weich auf das echte Cover über. Gerechnet wird aus den
  lokalen Dateien (`export/thumb/…webp`, sonst Original), also ohne zusätzliche Anfragen an Quellen. Die Hashes liegen
  im Cache `export/thumbhash-cache.json` und werden nur neu gerechnet, wenn sich die Cover-Datei ändert. Neue
  Hashes laufen als Phase mit Fortschrittsbalken und Restzeit auf allen CPU-Kernen (`export.thumb_hash.workers`),
  der Cache wird alle 500 Hashes zwischengespeichert; `s`/`q` brechen ab, der Rest folgt beim nächsten Export.
  (`musiccrawler/covers/thumbhash.py`, `musiccrawler/export/thumb_hashes.py`, #44)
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
  - `city`: häufigste Stadt seiner Alben mit `key` (Link auf cities.json) und `lat`/`lon` für die Karte (#18)
- **publisher.json:** ein Eintrag pro Label mit:
  - `discogsId`, Typ und Label-Code
  - Ort, Gründung und Auflösung
  - Mutter- und Sublabels
  - Genres und Styles
  - Links, Texten und Bild
  - `firstYear`/`lastYear` der eigenen Alben
  - `myRating` und `communityRating`/`communityVotes`
  - `city`: häufigste Stadt seiner Alben mit `key` und `lat`/`lon` (#18)

  Keine Künstlerliste und keine Albenzahl. (#11)
- **Genre vs. Style:** Genre sind nur die 15 Discogs-Hauptgenres (Blues, Brass & Military, Children's, Classical,
  Electronic, Folk, World, & Country, Funk / Soul, Hip Hop, Jazz, Latin, Non-Music, Pop, Reggae, Rock, Stage & Screen).
  Alles andere im Genre-Feld wird beim Laden, Crawlen und Export zum Style; Schreibweisen werden vereinheitlicht.
  MusicBrainz-Genres von Künstlern/Labels, die kein Hauptgenre sind, werden zu Styles (albumArtists.json,
  publisher.json und musicbrainz.styles in export/entities). (`musiccrawler/core/genres.py`)
- **Genres/Styles nur aus der Sammlung:** Genres und Styles aus fremden Quellen (MusicBrainz, Wikidata, …) werden
  gegen den Pool aus library.json geprüft und auf dessen Schreibweise gebracht („Post Punk“ → „Post-Punk“,
  „hip-hop“ → „Hip Hop“; Groß/Klein, Bindestrich/Leerzeichen, &/and/'n', Akzente und angehängtes „music“ zählen
  nicht). Nur so verifizierte Werte stehen in Feldern, die verlinkt werden: `genres`/`styles` in albumArtists.json,
  publisher.json und `musicbrainz` in export/entities, `parentGenres`/`subgenres` in genres.json/styles.json
  (als `{"type", "name"}`) und `scene.genres[].type`/`key` in countries.json/cities.json. Der Rest bleibt reiner
  Text: bei Künstlern/Labels unter `tags`, bei Genres/Styles unter `otherParentGenres`/`otherSubgenres`, in der
  Szene mit leerem `key`. (`musiccrawler/core/genre_pool.py`)
- **genres.json, styles.json, countries.json, cities.json** (bis #15: genre/style/country/city.json): ein Eintrag pro Wert, nach Albenzahl sortiert.
  - Aus der Sammlung: Albenzahl, Künstlerzahl, erstes/letztes Jahr, Jahrzehnte, `myRating`, `popularity`
    (Durchschnitt), Top-Künstler und -Labels, gewichtete Genres/Styles/Länder/Städte (`albums`, `share`) und
    `typicalStyles` (Styles, die hier deutlich häufiger sind als in der ganzen Sammlung)
  - Genres haben längere Listen (Standard: 100 Styles, 25 typische Styles, 50 Künstler, 50 Labels, alle Länder
    und Städte), einstellbar pro Typ unter `export.topics.limits`. Städte in den Listen mit `name`, `key`, `country`.
  - Von außen: Beschreibung und Texte (de + en), bei Orten zuerst der Artikel zur Musikgeschichte
    („Music of …“, „Musik in …“), Links, Bild
  - genre/style: Entstehung (Jahr, Länder), Über- und Untergenres, Last.fm-Reichweite, Discogs-Link und -Releasezahl
  - country: `code` wie in library.json („UK“), dazu `iso` („GB“), Flagge, Name, Koordinaten, Szene
  - city: Name, Land, Region, Koordinaten, Szene (bekannte Bands, Genres, Labels, Konzertorte laut Wikidata). (#14)
  - Für Karten im Frontend (#14):
    - Länderkarte: `country.cities` enthält alle Städte des Landes mit `key` (Link auf cities.json), `lat`/`lon`,
      `albums` und `share` (Gewichtung). Dazu `bounds` als Kartenausschnitt: das Kerngebiet des Landes aus
      Natural Earth (ohne Überseegebiete), nicht mehr das Rechteck um die Städte der Sammlung, und `outline`
      als vereinfachter GeoJSON-Umriss zum Einfärben. `boundsSource` sagt, woher `bounds` kommt.
    - Stadtkarte: `city.venues` mit Koordinaten, Eröffnungs- und Schließjahr, `historic` (geschlossen), `type` und
      `osm` (OSM-Element), aus OpenStreetMap (Overpass, innerhalb der Stadtgrenze) und MusicBrainz, bekannteste zuerst,
      höchstens 150 pro Stadt in cities.json (alle in `entities/city/…`). Früher aus Wikidata, das lief ständig in
      Timeouts/502. Dazu `bounds` als echte Ausdehnung der Stadt aus OpenStreetMap (Nominatim, über die
      OSM-Relation aus Wikidata; ohne Treffer ein Quadrat mit der Wikidata-Fläche), erweitert um die Konzertorte,
      und `outline` als Stadtumriss.
    - Weltkarte (Complete-Seite): cities.json mit `lat`/`lon`, `albums` und `share` (Anteil an der ganzen Sammlung).
    - Länder: `iso` ist der ISO-3166-Code („GB“), `code` bleibt wie in library.json.

- **world.json** für die Weltansicht (Globus): kompakter Überblick über die ganze Sammlung, ohne Texte, Bilder und
  Umrisse, weil der Endpunkt die Datei komplett ausliefert. Enthält Kennzahlen (`totals`), alle Länder mit Gewichtung
  (`albums`, `share`, `iso`, `lat`/`lon`, `bounds`), Städte zum Einzeichnen (`key`, `lat`/`lon`, `albums`, `share`),
  alle Genres sowie die häufigsten Styles, Labels und Künstler. Die Zahl der Städte begrenzt `export.world.max_cities`
  (nach Albenzahl, 0 = alle). Die Schlüssel verweisen auf countries.json, cities.json usw.
- **year.json und decade.json:** eine Zusammenfassung pro Erscheinungsjahr bzw. Jahrzehnt der Sammlung, analog zu
  world.json und ohne Einrückung. Enthält Kennzahlen (`totals`: Alben, Anteil an der Sammlung, Künstler, Labels,
  Länder, Städte, `myRating`, `popularity`), alle Genres, die häufigsten Styles, `typicalStyles`, Länder (`code`),
  Städte (`key`), Labels, Künstler und `highlights` (wichtigste Alben nach eigener Bewertung und `popularity`).
  Jahre enthalten alle Länder und Städte. Jahrzehnte haben dazu die Alben pro Jahr und längere Listen (Standard: 50 Styles, 20 typische Styles, 25 Länder,
  30 Städte, 30 Labels, 30 Künstler; `export.periods.decade`). Dazu `text`: ein KI-generierter Text (Claude API, `claude-opus-5-5`) zur
  Bedeutung des Jahres/Jahrzehnts in der Musikgeschichte, mit Bezug auf die Alben der Sammlung, und `textSource`
  (`type: "ai"`, Modell, Datum). Die Texte liegen als Cache in `export/period-texts` (pro Zeitraum und Sprache) und werden
  nie von selbst neu erzeugt, auch nicht bei geänderter Datenlage; nur fehlende Texte werden angefragt, Neuschreiben
  nur ausdrücklich mit `--refresh-period-texts [1979 1980s ...]`. API-Key über `ANTHROPIC_API_KEY` (`.env`), Einstellungen unter
  `export.periods`.

### Crawler

- **Wiederholungen:** Suchen ohne Ergebnis werden erst nach `retryAfterDays` (Standard 45) wiederholt. Das gilt
  für Album-Links, Covers, Album-Texte sowie Künstler und Labels. HTTP 404/410 zählt dabei als „nicht gefunden“. (#8, #10)
- **Lyrics** sind standardmäßig aus. (#2)
- **Konsolenausgabe:** Im Terminal gibt es farbige Log-Level und pro Phase einen Fortschrittsbalken. Er zeigt
  Anzahl, Prozent, Restzeit und den aktuellen Eintrag, dazu die Tasten `s` (überspringen) und `q` (beenden).
  Ohne Terminal, ohne rich oder mit `NO_COLOR` bzw. `MUSICCRAWLER_PLAIN` bleibt die schlichte Ausgabe wie bisher.
- **Genres, Styles, Länder und Städte:** zwei eigene Phasen „Genres & Styles“ und „Länder & Städte“ (jede einzeln mit [s] überspringbar) mit den Schritten `wikidata`,
  `wikipedia`, `scene`, `area`, `venues`, `lastfm`, `discogs` und `images`, gespeichert unter `entities/<typ>/`, mit 45-Tage-Regel.
  Städte: In library.json ist das Land meist das Herkunftsland, die Stadt der aktuelle Ort oder Aufnahmeort; beides muss
  nicht zusammenpassen. Deshalb gewinnt der bekannteste Ort mit dem Namen (Sydney in Australien, nicht in Nova Scotia),
  das Land der Alben zählt nur doppelt. Von der alten Logik zugeordnete Städte werden einmal neu zugeordnet.
  Falsch zugeordnete Namen lassen sich in `topic_overrides.json` korrigieren. Discogs-Seiten werden nicht gescrapt,
  nur Link und Releasezahl über die API. (#14)
- **Parallel crawlen:** Alben, Künstler/Labels, Genres/Styles, Länder/Städte und Cover laufen mit mehreren Workern
  (`"workers": 4` in config.json, `--workers N`, 1 = nacheinander). Die Limits pro Quelle gelten für alle Worker
  gemeinsam, MusicBrainz, Discogs und Bandcamp nur mit einer Anfrage gleichzeitig. Bei HTTP 429 pausiert die
  Quelle für alle Worker, so lange wie `Retry-After` verlangt. Das Discogs-Restkontingent wird beachtet. (#15)
- **Konzertorte aus OpenStreetMap:** Der Schritt `venues` holt Konzertorte über die Overpass API
  (`amenity=music_venue`, `nightclub`, `concert_hall`, Theater mit Musikprogramm, geschlossene über `disused:`/`was:`)
  innerhalb der Stadtrelation aus dem Schritt `area` (läuft deshalb davor), sonst in einem Rechteck von höchstens
  ±15 km. Overpass-Regeln: eine Abfrage nach der anderen, 2 s Abstand, 60 s Serverlimit (Client bricht nach 80 s ab),
  bei 429 Pause für alle Worker, nach 3 Fehlern in Folge 30 min Ruhe; dann `error` und beim nächsten Lauf nachholen,
  das Skript hängt nie. Städte mit Konzertorten aus der alten Wikidata-Abfrage werden einmal neu geholt.
  overpass-api.de lehnt seit 2026 Standard- und Browser-User-Agents mit HTTP 406 ab und sperrt Clients, die weiter
  fragen (Dez. 2026: IP-Sperre, Verbindung abgelehnt). Deshalb (#32):
  - eigener User-Agent mit Projekt-URL, unabhängig von `USER_AGENT` in der `.env` (`OVERPASS_USER_AGENT`)
  - immer nur eine Overpass-Abfrage gleichzeitig, über alle Worker und beide Server; vor jeder Abfrage `/api/status`
    lesen und auf einen freien Slot warten (höchstens 60 s); 2 s Abstand pro Server
  - Tageslimit 1.000 Abfragen (`OVERPASS_DAILY_LIMIT`), gezählt über alle Läufe des Tages
    (`entities/_cache/overpass_usage.json`); danach wird der Schritt still übersprungen und später nachgeholt
  - Sperre erkennen (403/406/Verbindung abgelehnt) und gar nicht mehr anfragen: gespeichert in
    `entities/_cache/overpass_blocks.json`, gilt auch für neue Läufe, 6 h, bei erneuter Ablehnung 12 h, 24 h, max. 48 h.
    Nach Ablauf genau eine Testanfrage an `/api/status`, echte Abfragen erst, wenn der Server wieder antwortet.
    Bis dahin geht alles an den Ausweichserver overpass.private.coffee (auch bei Timeouts und Serverfehlern).
  - Sind alle Server gesperrt, wird der Schritt still übersprungen; die übrigen Schritte der Stadt laufen weiter.
