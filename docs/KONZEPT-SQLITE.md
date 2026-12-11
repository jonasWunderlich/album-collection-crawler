# Konzept: Crawl-Daten als SQLite-Datenbank für Quarkus

> Status: **Entwurf zur Abstimmung**, noch keine Umsetzung. Offene Fragen stehen am Ende.
> Welche Daten es überhaupt gibt und was genutzt wird: [DATENKATALOG.md](DATENKATALOG.md).

## Entscheidungen (Jonas, 2026-12-11)

- **Eine SQLite-Datei ersetzt alle exportierten JSONs** (library, albumArtists, publisher, genres, styles,
  countries, cities, world, releaseYears, year, decade). Umsetzung auf einem eigenen Branch, erst nach Abstimmung.
- **Die DB-Datei kommt ins Quarkus-Projekt, aber in einen eigenen Ordner neben `resources`** (z. B.
  `src/main/data/music.db`, konfigurierbar). Grund: alles unter `resources` wird ins JAR gepackt, und SQLite kann
  keine Datei im JAR öffnen. So lassen sich App und Musikdaten unabhängig voneinander aktualisieren: neuer Export
  = neue Datei, ohne Neubau von Quarkus.
- **Jahre und Jahrzehnte** (inkl. KI-Texte) kommen mit in die DB.
- **Zusätzlich pro Album** (bisher nur gesammelt, nicht exportiert):
  Tracklist mit Dauer und Gastmusikern, Credits (Produzent, Musiker …), Format, Release-Land, Notizen,
  Videos (Discogs), Typ (MusicBrainz), alle Links (u. a. RateYourMusic), Wikipedia en + de, Reviews, Bandcamp-Text.
- **Neu zu crawlen:** Spotify- und Apple-Music-Links (siehe Datenkatalog 1.5).
- **Keine neuen Kennzahlen:** `communityRating`/`communityVotes` bleiben wie bisher berechnet.
- **Quarkus:** Native Image auf dem Raspberry Pi, DB als Datei daneben, Zugriff mit schlichtem JDBC (kein ORM).
  Detail-Endpunkte für Alben, Interpreten, Labels, Städte usw. fragen die DB direkt ab.

## Ziel

Das Quarkus-Backend bekommt einen Endpunkt für eine **Detailseite**. Die Daten dafür liegen heute verteilt:

| Heute                                   | Wo                                   | Inhalt                                              |
|-----------------------------------------|--------------------------------------|-----------------------------------------------------|
| `library.json`                          | Quarkus-Ordner                       | Alben, angereichert (URLs, Datum, popularity, thumbHash) |
| `albumArtists.json`, `publisher.json`   | Quarkus-Ordner                       | ein flacher Eintrag pro Künstler / Label            |
| `genres/styles/countries/cities.json`   | Quarkus-Ordner                       | Themen mit Kennzahlen, Texten, Karten-Daten         |
| `world.json`, `year.json`, `decade.json`| Quarkus-Ordner                       | Übersichten, KI-Texte pro Jahr/Jahrzehnt            |
| `export/album-texts/<jahr>/<x>/<stem>.json` | Crawler-Ordner                   | Wikipedia, Bandcamp (Tracks, Credits), Reviews pro Album |
| `export/entities/<typ>/…/entity.json`   | Crawler-Ordner                       | alle Texte, Bilder, Links, Venues pro Künstler/Label/Ort |

Für eine Detailseite müsste Quarkus also mehrere große JSONs komplett laden und Einzeldateien nachladen. Eine
SQLite-Datei bündelt das, ist indiziert abfragbar und bleibt trotzdem **eine Datei ohne Server**.

## Grundentscheidungen (Vorschlag)

1. **Der Crawler erzeugt die DB, Quarkus liest nur.** Das Schema gehört dem Python-Export, Quarkus legt nie
   Tabellen an und öffnet die Datei read-only.
2. **Die DB wird bei jedem Export komplett neu gebaut** (in eine Temp-Datei, danach atomar umbenannt). Damit ist
   der Import automatisch idempotent: kein Upsert, keine Migrationen, keine Altlasten. Bei ein paar tausend Alben
   dauert das Sekunden.
3. **Keine doppelte Logik.** Die bestehenden Exporter (`export/library.py`, `album_artists.py`, `publishers.py`,
   `topics.py`, `periods.py` …) liefern schon fertige Python-Dicts. Der DB-Schritt schreibt genau diese Dicts in
   Tabellen, statt Kennzahlen wie `popularity`, `communityRating` oder `typicalStyles` neu zu berechnen.
4. **Die DB ersetzt die JSONs** (entschieden). Die JSON-Exporter bleiben als Rechenlogik erhalten, schreiben aber
   keine Dateien mehr in den Quarkus-Ordner.
5. **Ablage im Quarkus-Projekt, Ordner neben `resources`** (entschieden): neue Config `export.database.file`,
   z. B. `/Users/za_jonas/repos/hss/Quarkus/src/main/data/music.db`. Quarkus liest den Pfad aus der Konfiguration.
6. **Python-Standardbibliothek** (`sqlite3`), keine neue Abhängigkeit.

## Schlüssel

Die internen `id`-Spalten (INTEGER) entstehen bei jedem Neubau neu und sind **nicht stabil**. Für URLs und
Verlinkung zwischen Seiten gibt es deshalb in jeder Haupttabelle einen stabilen, fachlichen Schlüssel:

| Tabelle  | Stabiler Schlüssel (`key`)                    | Beispiel                 |
|----------|-----------------------------------------------|--------------------------|
| album    | `<releaseYear>/<coverStem>` (wie bei Cover/Texten) | `1979/germs--gi`    |
| artist   | Name exakt wie in library.json (`albumArtist`) | `Germs`                 |
| label    | Name exakt wie in library.json (`publisher`)  | `Slash`                  |
| genre / style | Name in der Schreibweise der Sammlung    | `Post-Punk`              |
| country  | Code wie in library.json                      | `UK`                     |
| city     | Schlüssel wie in cities.json                  | `Manchester, UK`         |

Zusätzlich bekommt jede Tabelle `slug` (URL-tauglich, aus `core/entities.make_slug` bzw. dem Cover-Stem).

## Schema (Entwurf)

Spaltennamen in der DB in `snake_case` (SQL-üblich), in Quarkus/JSON wieder camelCase. Wahlweise geht auch
camelCase in der DB; Vorschlag ist snake_case (SQL-üblich), das Mapping macht der JDBC-Code ohnehin von Hand.

### Kern

```sql
CREATE TABLE album (
  id INTEGER PRIMARY KEY,
  key TEXT NOT NULL UNIQUE,            -- 1979/germs--gi
  title TEXT NOT NULL,
  artist_credit TEXT,                  -- "artist" aus library.json (nur Anzeige)
  release_year INTEGER, release_date TEXT, first_release_date TEXT, release_date_source TEXT,
  country_code TEXT REFERENCES country(code),
  city_key TEXT REFERENCES city(key), city_state TEXT,
  my_rating REAL, popularity INTEGER, added_date TEXT, last_played_date TEXT,
  owned INTEGER, wishlist INTEGER, favorite INTEGER, fan INTEGER, reissue INTEGER, tino INTEGER, wire INTEGER,
  url_cover TEXT, thumb_hash TEXT, url_wikipedia TEXT, url_artist TEXT, url_album TEXT, url_video TEXT,
  discogs_release_id INTEGER, musicbrainz_release_group TEXT
);

CREATE TABLE artist (
  id INTEGER PRIMARY KEY, key TEXT NOT NULL UNIQUE, slug TEXT NOT NULL,
  discogs_id INTEGER, musicbrainz_id TEXT, type TEXT, realname TEXT,
  country_code TEXT, area TEXT, founded_in TEXT, city_key TEXT REFERENCES city(key),
  founded TEXT, dissolved TEXT, born TEXT, died TEXT,
  website TEXT, bandcamp TEXT, image TEXT, image_url TEXT,
  my_rating REAL, my_rated_albums INTEGER, community_rating REAL, community_votes INTEGER, album_count INTEGER
);

CREATE TABLE label (
  id INTEGER PRIMARY KEY, key TEXT NOT NULL UNIQUE, slug TEXT NOT NULL,
  discogs_id INTEGER, type TEXT, disambiguation TEXT, label_code TEXT,
  country_code TEXT, area TEXT, city_key TEXT REFERENCES city(key),
  founded TEXT, dissolved TEXT, parent_label TEXT,
  website TEXT, bandcamp TEXT, image TEXT, image_url TEXT,
  first_year INTEGER, last_year INTEGER,
  my_rating REAL, my_rated_albums INTEGER, community_rating REAL, community_votes INTEGER, album_count INTEGER
);
```

### Themen und Orte

```sql
CREATE TABLE genre (id INTEGER PRIMARY KEY, key TEXT UNIQUE, slug TEXT, origin TEXT,
                    lastfm_reach INTEGER, discogs_releases INTEGER, image TEXT, album_count INTEGER,
                    stats TEXT);              -- JSON: topArtists, typicalStyles, decades … (fertig aus topics.py)
CREATE TABLE style (… wie genre …);

CREATE TABLE country (code TEXT PRIMARY KEY, iso TEXT, flag TEXT, lat REAL, lon REAL,
                      bounds TEXT, outline TEXT, album_count INTEGER, stats TEXT);   -- bounds/outline als JSON
CREATE TABLE city (id INTEGER PRIMARY KEY, key TEXT UNIQUE, name TEXT, state TEXT,
                   country_code TEXT REFERENCES country(code), country_iso TEXT, region TEXT,
                   lat REAL, lon REAL, bounds TEXT, bounds_source TEXT, outline TEXT,
                   album_count INTEGER, stats TEXT);
CREATE TABLE venue (id INTEGER PRIMARY KEY, city_id INTEGER REFERENCES city(id), name TEXT,
                    lat REAL, lon REAL, opened TEXT, closed TEXT, historic INTEGER, type TEXT,
                    osm TEXT, wikidata TEXT, musicbrainz TEXT);
```

`stats` enthält die vorberechneten Zusammenfassungen genau so, wie sie heute in genres.json usw. stehen. Das hält
die Rechenlogik in Python (eine Stelle) und Quarkus reicht sie nur durch. Für Abfragen kann SQLite mit
`json_extract` trotzdem hineinschauen.

### Beziehungen (n:m, mit Reihenfolge)

```sql
CREATE TABLE album_artist (album_id INTEGER REFERENCES album(id), artist_id INTEGER REFERENCES artist(id),
                           position INTEGER, PRIMARY KEY (album_id, artist_id));
CREATE TABLE album_label  (album_id …, label_id …, position …);
CREATE TABLE album_genre  (album_id …, genre_id …, position …);
CREATE TABLE album_style  (album_id …, style_id …, position …);
CREATE TABLE artist_member (group_id INTEGER REFERENCES artist(id), member_name TEXT,
                            member_id INTEGER REFERENCES artist(id));   -- NULL, wenn Mitglied nicht in der Sammlung
CREATE TABLE label_sublabel (label_id …, sublabel_name TEXT, sublabel_id …);
CREATE TABLE genre_style (genre_id …, style_id …, albums INTEGER, share REAL);  -- aus der Sammlung
```

Genres/Styles eines Künstlers oder Labels werden nicht gespeichert, sondern über die Alben abgefragt (immer
`albumArtists`, nie `artist`). Tags fremder Quellen (MusicBrainz, Last.fm), die nicht im Pool von library.json
sind, bleiben reiner Text: `artist_tag (artist_id, tag, source)`.

### Texte, Bilder, Links, Tracks

Diese Daten gibt es für fast alle Typen in gleicher Form. Vorschlag: je **eine** Tabelle mit Besitzer-Spalten.

```sql
CREATE TABLE text (id INTEGER PRIMARY KEY,
                   owner_type TEXT NOT NULL,   -- album | artist | label | genre | style | country | city | year | decade
                   owner_key TEXT NOT NULL,    -- stabiler Schlüssel des Besitzers
                   kind TEXT,                  -- article | review | description | bio | musicHistory | ai
                   source TEXT, lang TEXT, title TEXT, url TEXT, summary TEXT, text TEXT, license TEXT,
                   position INTEGER);
CREATE INDEX text_owner ON text(owner_type, owner_key);

CREATE TABLE image (id INTEGER PRIMARY KEY, owner_type TEXT, owner_key TEXT, source TEXT, url TEXT,
                    license TEXT, file TEXT, position INTEGER);
CREATE TABLE link  (id INTEGER PRIMARY KEY, owner_type TEXT, owner_key TEXT, portal TEXT, url TEXT);

CREATE TABLE track (album_id INTEGER REFERENCES album(id), position INTEGER, number TEXT, title TEXT,
                    duration TEXT, lyrics TEXT, PRIMARY KEY (album_id, position));
```

Die KI-Texte pro Jahr/Jahrzehnt landen ebenfalls in `text` (`owner_type = year|decade`, `kind = ai`), mit
Modell und Datum in einer Tabelle `period (key, kind, …, text_model, text_generated_at, stats)`.

Abwägung: `owner_type/owner_key` kann SQLite nicht per Fremdschlüssel prüfen. Dafür bleibt es bei drei Tabellen
statt 27, und Quarkus braucht nur eine Text-Klasse. Die Prüfung übernimmt ein Test (siehe unten).

### Meta

```sql
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);  -- schemaVersion, exportedAt, albumCount, crawlerCommit
```

Quarkus kann beim Start `schemaVersion` prüfen und eine klare Fehlermeldung geben, wenn Crawler und Backend
nicht zusammenpassen.

## Import-Weg im Crawler

Neues Unterpaket, Aufgaben sauber getrennt:

```
musiccrawler/export/database/
  __init__.py
  schema.sql       nur DDL (Tabellen, Indizes), SCHEMA_VERSION oben als Kommentar/Konstante
  schema.py        liest schema.sql, legt eine leere DB an, kennt die Version
  rows.py          reine Funktionen: Export-Dict -> Zeilen (album_rows, artist_rows, text_rows, …), ohne I/O
  writer.py        öffnet Temp-DB, schreibt alles in einer Transaktion, ANALYZE + VACUUM, atomar umbenennen
  checks.py        Integritätsprüfungen (PRAGMA foreign_key_check, verwaiste owner_keys, Zählvergleich mit library.json)
```

Ablauf in `export_enriched_library.py` als letzter Schritt (nach allen JSONs, die Dicts sind dann im Speicher):

1. Exporter laufen wie heute und liefern ihre Dicts, schreiben aber keine JSON-Dateien mehr in den Quarkus-Ordner.
2. `database.writer.build(path, library=…, artists=…, labels=…, topics=…, periods=…, texts_dir=…, entities_dir=…)`
   - Album-Texte und Tracks kommen aus `export/album-texts/…`, Entity-Texte/Bilder/Venues aus `export/entities/…`
     (die vollständigen Listen, nicht nur die gekürzten aus den JSONs).
3. Schreiben nach `music.db.tmp`, `checks.py` laufen lassen, bei Erfolg `os.replace` auf `<resources_dir>/music.db`.
   Schlägt etwas fehl, bleibt die alte DB unverändert.
4. Optionen: `export.database.enabled`, `export.database.file`, `--no-database`, `--database-out FILE`.

Tests: `tests/test_database.py` baut die DB aus `tests/fixtures/` und prüft Zeilenzahlen, Beziehungen,
Fremdschlüssel und dass zweimal Bauen dieselben Inhalte ergibt.

## Quarkus-Anbindung

### Heute (Stand Jonas, 2026-12-11)

Jeder Service (Alben, Interpreten, Labels, Städte …) ist `@Startup`, liest beim Start seine JSON komplett mit
Jackson (`objectMapper.readValue`) und baut Indizes im Speicher (nach Name, ID …). Die Dateien kommen über einen
konfigurierten Pfad (z. B. `library.json.path`) oder aus dem Classpath, im Native Image per
`quarkus.native.resources.includes`. Danach läuft alles aus dem RAM. Produktiv läuft Quarkus als **Native Image auf
einem Raspberry Pi**.

### Mit SQLite (entschieden)

- Die `.db` liegt **außerhalb des Native Image als normale Datei auf dem Pi**, Pfad über
  `quarkus.datasource.jdbc.url`. Neuer Crawler-Export = Datei austauschen + Neustart, kein Neubau.
  Lokal schreibt der Export sie in den Quarkus-Projektordner neben `resources` (z. B. `src/main/data/music.db`).
- **AlbumService bleibt `@Startup`**, liest aber per `SELECT` nur die Spalten für die Listen und baut daraus
  dieselben Indizes wie heute. Filter, Sortierung und Suche bleiben unverändert.
- **Detail-Endpunkte und Interpreten, Labels, Städte usw.:** keine Initialisierung mehr, jeder Aufruf macht eine
  einfache SQL-Abfrage per Schlüssel über eine Verbindung aus dem Agroal-Pool.
- **Zugriff mit schlichtem JDBC, kein ORM** (Hibernate wäre für reines Lesen Ballast, gerade im Native Image).
  Damit entfällt der Hibernate-Dialekt.

Folgen fürs Schema:

- Die Listenspalten, die AlbumService beim Start braucht, liegen direkt in `album` (keine Joins nötig), Mehrfachwerte
  für die Liste (Künstler-, Label-, Genre-, Style-Namen) zusätzlich als fertige JSON-Spalte, damit der Start mit einem
  einzigen `SELECT` auskommt. Die Verbindungstabellen bleiben für die Detail-Abfragen.
- Die vorberechneten Zusammenfassungen (`stats`) als JSON-Text lassen sich mit Jackson direkt durchreichen.

### Treiber

| Treiber | Pro | Contra |
|---------|-----|--------|
| [`quarkus-jdbc-sqlite`](https://docs.quarkiverse.io/quarkus-jdbc-sqlite/dev/index.html) (xerial `sqlite-jdbc`) | liest die Datei direkt von der Platte, nur benötigte Seiten im RAM; bringt eine native Bibliothek für Linux aarch64 mit | native Bibliothek muss im Native Image funktionieren (vor Umsetzung auf dem Pi testen) |
| [`quarkus-jdbc-sqlite4j`](https://quarkus.io/blog/sqlite4j-pure-java-sqlite/) | reines Java, laut Quarkus problemlos als Native Image | **kopiert die ganze DB beim Öffnen in den RAM**; mit allen Texten kann das auf dem Pi zu viel sein |

**Gesetzt: xerial** (Pi 4, Linux aarch64, 64-Bit; Jonas 2026-12-11). **Fallback: sqlite4j**, dann die DB-Größe im
Blick behalten (ggf. Volltexte in eine zweite DB-Datei auslagern).

Test vor der Umsetzung (Mini-Native-Build):

1. Im Quarkus-Projekt die Abhängigkeit `io.quarkiverse.jdbc:quarkus-jdbc-sqlite` hinzufügen, Datasource wie unten.
2. Ein Test-Endpunkt `GET /api/db-check`, der per JDBC `SELECT sqlite_version()` ausführt und das Ergebnis liefert.
3. Native Image für aarch64 bauen (wie bisher für den Pi), auf den Pi kopieren, starten, Endpunkt aufrufen.
4. Kommt eine Versionsnummer zurück, läuft xerial. Fehler wie `UnsatisfiedLinkError` oder „No native library found
   for os.name=Linux, os.arch=aarch64“ heißen: Fallback sqlite4j.

```properties
quarkus.datasource.db-kind=sqlite
quarkus.datasource.jdbc.url=jdbc:sqlite:/pfad/auf/dem/pi/music.db
quarkus.datasource.jdbc.min-size=1
quarkus.datasource.jdbc.max-size=4
```

Read-only öffnen (Treiber-Option `open_mode`/`readOnly`; genaue Property beim Umsetzen prüfen).
Beim Start prüft Quarkus `meta.schemaVersion` und bricht mit klarer Meldung ab, wenn Crawler und App nicht zusammenpassen.

**Endpunkt (Beispiel Album):** `GET /api/albums/{year}/{slug}` liefert

```json
{
  "key": "1979/germs--gi", "title": "(GI)", "releaseYear": 1979, "releaseDate": "1979-10",
  "albumArtists": [{"key": "Germs", "slug": "germs", "image": "…", "city": {"key": "Los Angeles, US"}}],
  "publishers": [{"key": "Slash", "slug": "slash"}],
  "genres": ["Rock"], "styles": ["Punk"],
  "country": {"code": "US", "iso": "US"}, "city": {"key": "Los Angeles, US", "lat": 34.05, "lon": -118.24},
  "myRating": 9, "popularity": 93, "urlCover": "…", "thumbHash": "…",
  "tracks": [{"number": "A1", "title": "What We Do Is Secret", "duration": "0:42"}],
  "texts": [{"kind": "article", "source": "wikipedia", "lang": "en", "title": "…", "text": "…"}],
  "reviews": [ … ],
  "moreByArtist": [{"key": "1981/germs--what_we_do_is_secret", "title": "…"}]
}
```

Analog `GET /api/artists/{slug}`, `/api/labels/{slug}`, `/api/cities/{key}` usw., je nachdem welche Detailseiten
kommen.

## Später möglich

- **Volltextsuche** über Titel und Texte mit SQLite FTS5 (`text_fts`), ohne Zusatzdienst.
- **JSONs ablösen:** z. B. `library.json` nur noch für die Übersicht, Details ausschließlich aus der DB.
- **world.json/year.json** könnten aus der DB per Endpunkt gebaut werden, statt als Datei.

## Offene Fragen

1. **Reihenfolge der Umsetzung** (Vorschlag): Phase 1 DB mit allen heutigen JSON-Daten (Quarkus kann umstellen),
   Phase 2 die neuen Albumfelder (Tracks, Credits, Format, Texte …), Phase 3 neuer Crawl-Schritt für Spotify-/Apple-Music-Links.
2. Spalten in der DB lieber `snake_case` (Vorschlag) oder camelCase wie in den JSONs?
