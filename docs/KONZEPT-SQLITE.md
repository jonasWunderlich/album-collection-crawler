# Konzept: Crawl-Daten als SQLite-Datenbank für Quarkus

> Status: **Entwurf zur Abstimmung**, noch keine Umsetzung. Offene Fragen stehen am Ende.
> Welche Daten es überhaupt gibt und was genutzt wird: [DATENKATALOG.md](DATENKATALOG.md).
> Beispiel eines Albums mit allen Details: [KONZEPT-SQLITE-BEISPIEL.md](KONZEPT-SQLITE-BEISPIEL.md).

## Entscheidungen (Jonas, 2026-12-11)

- **Eine SQLite-Datei ersetzt alle exportierten JSONs** (library, albumArtists, publisher, genres, styles,
  countries, cities, world, releaseYears, year, decade). Umsetzung auf einem eigenen Branch, erst nach Abstimmung.
- **Die Albumliste gibt es nur einmal**, von Anfang an mit allen Details. Quarkus holt sich per `SELECT` nur die
  Spalten für die Liste in den Speicher und liest die Details bei Bedarf.
- **Verknüpfung wie heute über Namen**, keine ID-Verknüpfungen zwischen Tabellen (vorerst). Ein Album nennt seine
  Künstler, Labels, Genres usw. beim Namen, so wie heute in library.json.
- **Die DB-Datei kommt ins Quarkus-Projekt, in einen eigenen Ordner neben `resources`** (z. B.
  `src/main/data/music.db`, konfigurierbar). Alles unter `resources` wird ins JAR gepackt, und SQLite kann keine Datei
  im JAR öffnen. So lassen sich App und Musikdaten unabhängig voneinander aktualisieren.
- **Jahre und Jahrzehnte** (inkl. KI-Texte) kommen mit in die DB.
- **Zusätzlich pro Album** (bisher nur gesammelt, nicht exportiert): Tracklist mit Dauer und Gastmusikern, Credits,
  Format, Release-Land, Notizen, Videos (Discogs), Typ (MusicBrainz), alle Links (u. a. RateYourMusic), Wikipedia
  en + de, Reviews, Bandcamp-Text. Was davon wie detailliert rein soll, wird anhand des
  [Beispiels](KONZEPT-SQLITE-BEISPIEL.md) entschieden.
- **Neu zu crawlen:** Spotify- und Apple-Music-Links (siehe Datenkatalog 1.5).
- **Keine neuen Kennzahlen:** `communityRating`/`communityVotes` bleiben wie bisher berechnet.
- **Quarkus:** Native Image auf dem Raspberry Pi 4 (aarch64), DB als Datei daneben, schlichtes JDBC (kein ORM),
  Treiber xerial (Fallback sqlite4j). Details unten.

## Grundsätze

1. **Der Crawler baut die DB, Quarkus liest nur.** Das Schema gehört dem Python-Export.
2. **Jeder Export baut die DB komplett neu** (Temp-Datei, danach atomar umbenennen). Damit ist der Import
   automatisch idempotent: kein Upsert, keine Migrationen. Geht etwas schief, bleibt die alte Datei stehen.
3. **Keine doppelte Logik.** Die heutigen Exporter (`export/library.py`, `album_artists.py`, `publishers.py`,
   `topics.py`, `world.py`, `periods.py`) rechnen weiter wie bisher und liefern ihre Einträge. Statt in JSON-Dateien
   landen diese Einträge in Tabellen.
4. **Eine Tabelle pro heutiger JSON-Datei, eine Zeile pro heutigem Eintrag, eine Spalte pro heutigem Feld.**
   Einfache Werte (Text, Zahl, ja/nein) werden normale Spalten. Listen und Objekte (z. B. `albumArtist`, `about`,
   `venues`) werden als JSON-Text in einer Spalte gespeichert, genau so, wie sie heute in der Datei stehen.
   Quarkus kann sie mit Jackson direkt lesen, SQLite kann mit `json_each` trotzdem darin suchen.
5. **Spaltennamen in camelCase**, identisch zu den heutigen JSON-Feldern. Dann bleibt das Mapping in Quarkus 1:1.
6. **Python-Standardbibliothek** (`sqlite3`), keine neue Abhängigkeit.

## Bauanweisung: Tabellen

| Tabelle | Heute | Schlüssel (Primary Key) | Eine Zeile = |
|---------|-------|-------------------------|--------------|
| `album` | library.json + neue Details | `key` = `<releaseYear>/<coverStem>`, z. B. `1979/germs--gi` | ein Album |
| `artist` | albumArtists.json | `name` (wie in `albumArtist` der Alben) | ein Künstler |
| `label` | publisher.json | `name` (wie in `publisher` der Alben) | ein Label |
| `genre` | genres.json | `name` | ein Genre |
| `style` | styles.json | `name` | ein Style |
| `country` | countries.json | `code` (wie in library.json, z. B. `UK`) | ein Land |
| `city` | cities.json | `key` (z. B. `Manchester, UK`) | eine Stadt |
| `year` | year.json | `year` | ein Jahr |
| `decade` | decade.json | `decade` | ein Jahrzehnt |
| `overview` | world.json, releaseYears.json | `name` (`world`, `releaseYears`) | ganze Datei als JSON in Spalte `content` |
| `meta` | – | `key` | `schemaVersion`, `exportedAt`, `albumCount` |

Der Album-`key` ist keine Verknüpfungs-ID, sondern nur die eindeutige Adresse für den Detail-Endpunkt
(`/api/albums/1979/germs--gi`). Er entspricht dem Pfad, den Cover und Album-Texte heute schon haben.

### Tabelle `album`

```sql
CREATE TABLE album (
  key TEXT PRIMARY KEY,                    -- 1979/germs--gi
  -- wie heute in library.json
  artist TEXT, title TEXT NOT NULL,
  albumArtist TEXT,                        -- JSON ["Germs"]
  genre TEXT, style TEXT, publisher TEXT,  -- JSON-Listen
  releaseYear TEXT, releaseDate TEXT, firstReleaseDate TEXT, releaseDateSource TEXT,
  country TEXT, city TEXT, state TEXT,
  rating TEXT, addedDate TEXT, lastPlayedDate TEXT, popularity INTEGER,
  owned INTEGER, wishlist INTEGER, favorite INTEGER, fan INTEGER, reissue INTEGER, tino INTEGER, wire INTEGER,
  video TEXT, urlCover TEXT, thumbHash TEXT, urlWikipedia TEXT, urlArtist TEXT, urlAlbum TEXT, urlVideo TEXT,
  discogs_artist_id TEXT, discogs_release_id TEXT,
  -- neu: Details (Inhalt siehe KONZEPT-SQLITE-BEISPIEL.md)
  type TEXT, secondaryTypes TEXT,          -- "Album", JSON ["Live"]
  format TEXT,                             -- JSON
  labels TEXT,                             -- JSON [{"name","catno"}]
  releaseCountry TEXT, notes TEXT,
  tracks TEXT, credits TEXT, videos TEXT, links TEXT,
  wikipedia TEXT, reviews TEXT, bandcamp TEXT
);
CREATE INDEX album_year ON album(releaseYear);
```

`urlTexts` fällt weg: die Texte stehen jetzt direkt in `wikipedia`, `reviews`, `bandcamp`. Bisherige Feldnamen aus
library.json (inkl. `discogs_artist_id`) bleiben unverändert, damit Quarkus nichts umbenennen muss.

Quarkus beim Start (Liste):

```sql
SELECT key, artist, title, albumArtist, genre, style, publisher, releaseYear, releaseDate, country, city, state,
       rating, addedDate, popularity, owned, wishlist, favorite, urlCover, thumbHash
FROM album
```

Detailseite: `SELECT * FROM album WHERE key = ?`. „Mehr von diesem Künstler“ geht wie heute über den Namen:

```sql
SELECT a.key, a.title, a.releaseYear FROM album a, json_each(a.albumArtist) n WHERE n.value = 'Germs'
```

### Übrige Tabellen

Gleiches Muster: Spalten = Felder der heutigen Einträge, Listen/Objekte als JSON. Beispiel `artist`:

```sql
CREATE TABLE artist (
  name TEXT PRIMARY KEY,
  discogsId INTEGER, type TEXT, realname TEXT, country TEXT, area TEXT, foundedIn TEXT,
  founded TEXT, dissolved TEXT, born TEXT, died TEXT, website TEXT, bandcamp TEXT, image TEXT, imageUrl TEXT,
  myRating REAL, myRatedAlbums INTEGER, communityRating REAL, communityVotes INTEGER, albums INTEGER,
  members TEXT, memberOf TEXT, city TEXT, genres TEXT, styles TEXT, tags TEXT, aliases TEXT, links TEXT, about TEXT  -- JSON
);
```

Die genauen Spalten werden aus den heutigen Exportern abgeleitet (eine Liste pro Tabelle in `schema.py`). Ein Test
prüft, dass jedes Feld, das ein Exporter liefert, eine Spalte hat, damit beim Erweitern nichts still verloren geht.

## Bauanweisung: Ablauf im Crawler

Neue Module, Aufgaben getrennt:

```
musiccrawler/export/album_details.py   NEU: baut die neuen Album-Details aus Log-Eintrag + Album-Texten
                                        (tracks, credits, format, labels, videos, links, wikipedia, reviews, bandcamp …)
                                        reine Funktionen, kein Schreiben
musiccrawler/export/database/
  schema.py        Tabellen und Spalten (eine Liste pro Tabelle), Schema-Version, CREATE-Anweisungen
  rows.py          Eintrag (dict) -> Zeile: einfache Werte direkt, Listen/Objekte als JSON-Text
  writer.py        Temp-DB anlegen, alle Tabellen in einer Transaktion füllen, ANALYZE, VACUUM, atomar umbenennen
  checks.py        Prüfungen vor dem Umbenennen: Zeilenzahl = Albenzahl, jeder key eindeutig, JSON gültig
```

`export_enriched_library.py`:

1. Wie heute: Library laden, anreichern (Cover, Datum, popularity, thumbHash), Künstler, Labels, Themen, Welt,
   Jahre/Jahrzehnte berechnen. **Neu:** pro Album `album_details.build(...)` dazu.
2. Statt der JSON-Dateien: `database.writer.build(file, albums=…, artists=…, labels=…, genres=…, …)`.
3. Schreiben nach `music.db.tmp`, `checks.py`, bei Erfolg `os.replace` auf `export.database.file`.
4. Optionen: `export.database.file`, `--database-out FILE`. Übergangsweise `--json` für die alten JSON-Dateien,
   solange Quarkus noch umstellt.

Bilder und Cover bleiben Dateien, in der DB steht nur der Pfad.

Tests: `tests/test_database.py` baut die DB aus `tests/fixtures/` und prüft Zeilenzahlen, Spalten gegen
Exporter-Felder und dass zweimal Bauen dieselben Inhalte ergibt; `tests/test_album_details.py` prüft das Umformen
der Discogs-/MusicBrainz-Daten.

## Quarkus-Anbindung

### Heute (Stand Jonas, 2026-12-11)

Jeder Service (Alben, Interpreten, Labels, Städte …) ist `@Startup`, liest beim Start seine JSON komplett mit
Jackson und baut Indizes im Speicher. Produktiv läuft Quarkus als **Native Image auf einem Raspberry Pi 4**.

### Mit SQLite

- Die `.db` liegt als normale Datei auf dem Pi, Pfad über `quarkus.datasource.jdbc.url`. Neuer Export = Datei
  austauschen + Neustart, kein Neubau.
- **AlbumService bleibt `@Startup`**, liest per `SELECT` nur die Listenspalten und baut dieselben Indizes wie heute.
- **Detail-Endpunkte, Interpreten, Labels, Städte usw.** fragen bei jedem Aufruf per Schlüssel ab (Agroal-Pool).
- **Schlichtes JDBC, kein ORM.** JSON-Spalten liest Jackson direkt.

### Treiber

**Gesetzt: xerial** ([`quarkus-jdbc-sqlite`](https://docs.quarkiverse.io/quarkus-jdbc-sqlite/dev/index.html)), liest
die Datei direkt von der Platte. **Fallback: sqlite4j**
([Quarkus-Blog](https://quarkus.io/blog/sqlite4j-pure-java-sqlite/)), reines Java, kopiert aber die ganze DB beim
Öffnen in den RAM.

Test vor der Umsetzung: Mini-Native-Build mit Endpunkt, der `SELECT sqlite_version()` liefert, auf den Pi kopieren
und aufrufen. Kommt eine Versionsnummer, läuft xerial; `UnsatisfiedLinkError` oder „No native library found for
os.name=Linux, os.arch=aarch64“ heißt: Fallback sqlite4j.

```properties
quarkus.datasource.db-kind=sqlite
quarkus.datasource.jdbc.url=jdbc:sqlite:/pfad/auf/dem/pi/music.db
quarkus.datasource.jdbc.min-size=1
quarkus.datasource.jdbc.max-size=4
```

Beim Start prüft Quarkus `meta.schemaVersion` und bricht mit klarer Meldung ab, wenn Crawler und App nicht
zusammenpassen.

## Später möglich

- **ID-Verknüpfungen** zwischen Tabellen (Verbindungstabellen Album–Künstler usw.), wenn die Namensverknüpfung an
  Grenzen stößt.
- **Volltextsuche** über Titel und Texte mit SQLite FTS5, ohne Zusatzdienst.

## Offene Fragen

1. Welche Album-Details wie ausführlich? Siehe [Beispiel](KONZEPT-SQLITE-BEISPIEL.md), dort steht pro Block die Frage.
2. Reihenfolge: zuerst die DB mit allen heutigen Daten (Quarkus kann umstellen), dann die neuen Album-Details, dann
   der Crawl für Spotify/Apple Music?
