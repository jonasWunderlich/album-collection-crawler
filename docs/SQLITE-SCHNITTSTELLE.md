# SQLite-Datenbank `music.db` – Schnittstelle für das Quarkus-Backend

> Übergabe-Beschreibung für das Quarkus-Projekt: Aufbau der Datenbank, Typen, Beispiel-Abfragen und was sich
> gegenüber den bisherigen JSON-Dateien ändert. Schema-Version **1**.

## 1. Überblick

- Eine SQLite-Datei `music.db` ersetzt die bisherigen JSON-Dateien (`library.json`, `albumArtists.json`,
  `publisher.json`, `genres.json`, `styles.json`, `countries.json`, `cities.json`, `world.json`, `year.json`,
  `decade.json`, `releaseYears.json`).
- **Nur lesen.** Die Datei wird beim Musik-Export jedes Mal komplett neu gebaut und als Ganzes ersetzt. Das Backend
  schreibt nie hinein und legt keine Tabellen an.
- **Ablage:** lokal im Quarkus-Projekt unter `src/main/data/music.db` (bewusst **nicht** unter `resources`, weil
  SQLite keine Datei im JAR öffnen kann). Produktiv liegt sie als normale Datei auf dem Raspberry Pi neben dem
  Native Image. Neue Musikdaten = Datei austauschen + Backend neu starten, kein Neubau.
- **Gleiche Feldnamen wie bisher:** jede frühere JSON-Datei ist eine Tabelle, jeder Eintrag eine Zeile, jedes Feld
  eine Spalte mit demselben Namen (camelCase). Listen und Objekte stehen als JSON-Text in der Spalte, mit genau der
  Struktur wie bisher in der JSON-Datei. Vorhandene DTOs/Jackson-Klassen passen also weiter.
- **Verknüpfung über Namen** wie bisher (z. B. `album.albumArtist` enthält `["Germs"]`, der Künstler steht in
  `artist` mit `name = 'Germs'`). Es gibt keine ID-Fremdschlüssel.

## 2. Anbindung

```xml
<dependency>
  <groupId>io.quarkiverse.jdbc</groupId>
  <artifactId>quarkus-jdbc-sqlite</artifactId>   <!-- xerial-Treiber; Fallback: quarkus-jdbc-sqlite4j -->
</dependency>
```

```properties
quarkus.datasource.db-kind=sqlite
# lokal
%dev.quarkus.datasource.jdbc.url=jdbc:sqlite:src/main/data/music.db
# Pi
%prod.quarkus.datasource.jdbc.url=jdbc:sqlite:/pfad/auf/dem/pi/music.db
quarkus.datasource.jdbc.min-size=1
quarkus.datasource.jdbc.max-size=4
```

- Zugriff mit schlichtem JDBC über den Agroal-Pool, **kein ORM** (kein Hibernate).
- Read-only öffnen (xerial: Verbindungs-Property `open_mode=1` bzw. `SQLiteConfig.setReadOnly(true)`; beim Einbau
  prüfen).
- Die Einträge in `quarkus.native.resources.includes` für die JSON-Dateien entfallen.
- Treiber-Test auf dem Pi: Endpunkt mit `SELECT sqlite_version()` im Native Image. Kommt eine Versionsnummer, läuft
  xerial; `UnsatisfiedLinkError` / „No native library found for os.arch=aarch64“ heißt: auf `quarkus-jdbc-sqlite4j`
  wechseln (der kopiert die ganze DB beim Öffnen in den RAM).

**Beim Start prüfen:**

```sql
SELECT value FROM meta WHERE key = 'schemaVersion';   -- muss '1' sein, sonst mit klarer Meldung abbrechen
```

## 3. Allgemeine Regeln

| Thema | Regel |
|-------|-------|
| Spaltennamen | camelCase wie die bisherigen JSON-Felder, in SQL am besten in `"…"` setzen (`"key"`, `"type"` sind Schlüsselwörter) |
| Typen | stehen pro Spalte in der Tabelle `columnInfo` (`text`, `integer`, `real`, `boolean`, `json`) |
| `boolean` | `0`/`1` (INTEGER) |
| `json` | JSON-Text, mit Jackson lesen (`objectMapper.readValue(rs.getString(col), …)`) |
| fehlende Werte | `NULL` (auch für ausgeschaltete Album-Details) |
| Zahlen als Text | wie bisher in library.json: `releaseYear` (`"1979"`), `rating` (`"9"`), `discogs_*_id` sind Text |
| neue Spalten | können später dazukommen, ohne dass sich `schemaVersion` ändert; also Spalten immer per Namen lesen, nicht per Position |

```sql
SELECT tableName, columnName, kind FROM columnInfo ORDER BY tableName, position;
```

## 4. Tabellen

| Tabelle | früher | Primärschlüssel | Inhalt |
|---------|--------|-----------------|--------|
| `album` | library.json | `key` | ein Album, alle Felder wie bisher + Album-Details (Abschnitt 5) |
| `artist` | albumArtists.json | `name` | ein Künstler, Felder wie bisher |
| `label` | publisher.json | `name` | ein Label, Felder wie bisher |
| `genre` | genres.json | `name` | ein Genre, Felder wie bisher |
| `style` | styles.json | `name` | ein Style, Felder wie bisher |
| `country` | countries.json | `code` | ein Land (`code` wie in library.json, z. B. `UK`; `iso` = `GB`) |
| `city` | cities.json | `key` | eine Stadt, `key` = `"<Stadt>, <Ländercode>"`, z. B. `Manchester, UK` |
| `periodText` | `text` aus year.json/decade.json | `kind`, `period`, `lang` | KI-Text zu einem Jahr/Jahrzehnt |
| `overview` | world.json | `name` | `name = 'world'`, Spalte `content` = die komplette frühere world.json |
| `meta` | – | `key` | `schemaVersion`, `exportedAt`, `albumCount`, `artistCount`, … |
| `columnInfo` | – | `tableName`, `columnName` | Typ und Reihenfolge jeder Spalte |

### `album`

| Spalte | Typ | Bedeutung |
|--------|-----|-----------|
| `key` | text | eindeutige Adresse: `<releaseYear>/<Cover-Stamm>`, z. B. `1979/germs--gi` (wie der Cover-Pfad `cover/1979/germs--gi.webp`) |
| `artist`, `title` | text | wie bisher |
| `albumArtist`, `publisher`, `genre`, `style` | json | Listen von Namen, wie bisher |
| `releaseYear`, `releaseDate`, `firstReleaseDate`, `releaseDateSource` | text | wie bisher |
| `country`, `city`, `state` | text | wie bisher (`city` ohne Zusatz, `state` z. B. `CA`) |
| `rating`, `addedDate`, `lastPlayedDate`, `video` | text | wie bisher |
| `popularity` | integer | 0–100 oder NULL |
| `owned`, `wishlist`, `favorite`, `fan`, `reissue`, `tino`, `wire` | boolean | wie bisher |
| `urlCover`, `thumbHash`, `urlWikipedia`, `urlArtist`, `urlAlbum`, `urlVideo` | text | wie bisher |
| `discogs_artist_id`, `discogs_release_id` | text | wie bisher |
| Album-Details | | siehe Abschnitt 5 |

Weggefallen gegenüber library.json: `urlTexts` (die Texte stehen jetzt in `wikipedia`, `reviews`, `bandcamp`) und
`hidden` (versteckte Alben sind gar nicht in der Datenbank).

### `artist`, `label`, `genre`, `style`, `country`, `city`

Spalten = Felder der bisherigen Einträge (siehe `columnInfo`). Zum Beispiel `artist`: `name`, `discogsId`, `type`,
`disambiguation`, `description` (json), `realname`, `members`/`memberOf` (json), `country`, `area`, `foundedIn`,
`city` (json, `{name, key, lat, lon}`), `founded`, `dissolved`, `born`, `died`, `genres`/`styles`/`tags`/`aliases`
(json), `website`, `bandcamp`, `links`/`about` (json), `image`, `imageUrl`, `myRating`, `myRatedAlbums`,
`communityRating`, `communityVotes`, `albums`.

`country.bounds`/`outline`, `city.bounds`/`outline`/`venues`/`scene` sind json wie bisher.

### `periodText`

| Spalte | Typ | Bedeutung |
|--------|-----|-----------|
| `kind` | text | `year` oder `decade` |
| `period` | integer | `1979` bzw. `1970` (für die 1970er) |
| `lang` | text | `de` (später ggf. `en`) |
| `text` | text | der KI-Text |
| `source`, `model`, `generatedAt` | text | `ai`, Modellname, Datum |

**Die Zusammenfassungen aus year.json/decade.json gibt es nicht mehr**, das Backend berechnet sie beim Start aus
`album` (siehe Abschnitt 6). Bisher enthielten sie pro Jahr/Jahrzehnt: `totals` (Alben, Anteil an der Sammlung,
Zahl der Künstler/Labels/Länder/Städte, Ø `rating`, Ø `popularity`), `genres`/`styles`/`countries`/`cities`/
`labels`/`artists` mit Anzahl und Anteil, `typicalStyles` (Styles, deren Anteil im Zeitraum mindestens 1,5-mal so
hoch ist wie in der ganzen Sammlung, `lift`), `highlights` (Alben mit bester eigener Wertung und Popularität),
beim Jahrzehnt zusätzlich `years`. Künstler immer über `albumArtist`, nicht `artist`.

`releaseYears.json` entfällt ebenfalls: `SELECT DISTINCT releaseYear FROM album`.

## 5. Album-Details (neu)

Alle json-Spalten; `NULL`, wenn es nichts gibt oder das Detail im Export ausgeschaltet ist. Welche an sind, kann
sich ändern, ohne dass sich das Schema ändert: das Frontend sollte jede dieser Spalten als optional behandeln.

| Spalte | Typ | Form | Stand |
|--------|-----|------|-------|
| `type` | text | `"Album"`, `"EP"`, `"Single"`, `"Compilation"`, `"Live"`, `"Soundtrack"` … | an |
| `releaseCountry` | text | Land der eingetragenen Pressung, z. B. `"US"`, `"UK"`, `"Europe"` | an |
| `tracks` | json | `[{"position": "A1", "title": "…", "duration": "0:42", "credits": [{"name": "…", "role": "Backing Vocals"}]}]` | an |
| `credits` | json | `[{"name": "Joan Jett", "role": "Producer"}, …]` (Discogs) | an |
| `bandcampCredits` | text | Freitext der Bandcamp-Seite, mehrzeilig | an |
| `notes` | text | Freitext-Notizen zur Pressung (Discogs), mehrzeilig | an |
| `videos` | json | `[{"url": "https://www.youtube.com/watch?v=…", "title": "…", "duration": 104}]` (Sekunden) | an |
| `links` | json | `[{"portal": "rateyourmusic", "url": "…"}, {"portal": "wikipedia", "lang": "de", "url": "…"}, …]` | an |
| `wikipedia` | json | `[{"lang": "en", "title": "…", "url": "…", "summary": "Einleitung", "text": "ganzer Artikel", "license": "CC BY-SA 4.0"}]` | an |
| `reviews` | json | `[{"source": "Pitchfork", "url": "…", "title": "…", "author": "…", "date": "…", "rating": "9.0", "ratingMax": "10", "text": "…", "license": "…"}]` | an |
| `bandcamp` | json | `{"about": "Beschreibungstext", "albumId": 2497221679}` | an |
| `secondaryTypes` | json | `["Live", "Compilation"]` | aus |
| `labels` | json | `[{"name": "Slash", "catno": "SR 103"}]` | aus |
| `format` | text | `"Vinyl, LP, Album"` | aus |
| `bandcampTags` | json | `["punk", "los angeles"]` | aus |
| `companies` | json | `[{"name": "…", "role": "Recorded At"}]` | aus |
| `musicbrainzGenres` | json | `[{"name": "punk rock", "count": 5}]` | aus |
| `annotation` | text | Freitext | aus |

Hinweise:

- `credits` (Liste aus Name + Rolle) und `bandcampCredits` (Freitext) sind zwei getrennte Quellen; es können beide,
  eine oder keine da sein. Das Frontend stellt jede in ihrer Form dar.
- `links.portal` ist ein kurzer Name: `rateyourmusic`, `allmusic`, `wikidata`, `wikipedia` (mit `lang`), `discogs`
  (Release), `discogsMaster`, `musicbrainz`, `bandcamp`, `youtube`, später `spotify`, `applemusic` …; unbekannte
  Seiten heißen nach ihrer Domain.
- `bandcamp.albumId` (Zahl) ist die Bandcamp-ID des Albums, z. B. für den Embedded Player
  (`https://bandcamp.com/EmbeddedPlayer/album=2497221679/…`). Ist die verlinkte Seite (`urlAlbum`) eine Track-Seite,
  steht dort stattdessen `trackId` (Player-URL mit `track=…`). Ohne bekannte ID fehlt das Feld; `about` kann
  ebenfalls fehlen, `bandcamp` ist dann z. B. nur `{"albumId": …}`.
- `tracks[].duration` ist Text (`"2:21"`, kann leer sein). `position` ist bei Vinyl `A1`/`B2`, sonst `1`, `2`, …
- `reviews[].text` ist fremder Text; für die öffentliche Seite besser kürzen und auf `url` verlinken.
- Texte (`wikipedia[].text`, `reviews[].text`) können groß sein (bis ca. 100 KB): in der Liste nie mitladen.

## 6. Beispiel-Abfragen

**Albumliste beim Start (nur Listenspalten, in den Speicher):**

```sql
SELECT "key", artist, title, albumArtist, genre, style, publisher, releaseYear, releaseDate, country, city, state,
       rating, addedDate, lastPlayedDate, popularity, owned, wishlist, favorite, fan, reissue, tino, wire,
       urlCover, thumbHash
FROM album
```

**Album-Detailseite** (`GET /api/albums/{year}/{stem}` → `key = year + '/' + stem`):

```sql
SELECT * FROM album WHERE "key" = ?
```

**Alben eines Künstlers / Labels / Genres / Styles** (Namensverknüpfung über `json_each`):

```sql
SELECT a."key", a.title, a.releaseYear, a.urlCover
FROM album a, json_each(a.albumArtist) n
WHERE n.value = ?                       -- 'Germs'; für Labels a.publisher, Genres a.genre, Styles a.style
ORDER BY a.releaseYear
```

**Künstler-, Label-, Genre-, Style-Detail:**

```sql
SELECT * FROM artist WHERE name = ?
SELECT * FROM label  WHERE name = ?
SELECT * FROM genre  WHERE name = ?
SELECT * FROM style  WHERE name = ?
```

**Land und Stadt:**

```sql
SELECT * FROM country WHERE code = ?                    -- 'UK'
SELECT * FROM city WHERE "key" = ?                      -- 'Manchester, UK'
SELECT * FROM album WHERE country = ? AND city = ?      -- Alben einer Stadt: city.key = album.city || ', ' || album.country
```

**Weltansicht:** `SELECT content FROM overview WHERE name = 'world'` liefert die frühere world.json unverändert.

**KI-Text zu einem Jahr / Jahrzehnt:**

```sql
SELECT text, model, generatedAt FROM periodText WHERE kind = 'year' AND period = 1979 AND lang = 'de'
SELECT text FROM periodText WHERE kind = 'decade' AND period = 1970 AND lang = 'de'
```

**Zusammenfassung eines Jahres berechnen (Beispiele):**

```sql
-- Alben und Ø Wertung pro Jahr
SELECT releaseYear, COUNT(*) AS albums, AVG(CAST(rating AS REAL)) AS myRating, AVG(popularity) AS popularity
FROM album GROUP BY releaseYear

-- Styles eines Jahres mit Anzahl
SELECT s.value AS style, COUNT(*) AS albums
FROM album a, json_each(a.style) s WHERE a.releaseYear = ? GROUP BY s.value ORDER BY albums DESC

-- Highlights eines Jahres
SELECT "key", albumArtist, title, rating, popularity FROM album
WHERE releaseYear = ? ORDER BY CAST(rating AS REAL) DESC, popularity DESC LIMIT 10
```

Alternativ rechnet das Backend diese Zahlen in Java aus der Albumliste im Speicher, die es ohnehin beim Start lädt.

## 7. Vorschlag für den Umbau im Backend

1. Datasource wie in Abschnitt 2, Treiber-Test auf dem Pi.
2. Beim Start `meta.schemaVersion` prüfen.
3. **AlbumService** bleibt `@Startup`: statt `library.json` die Listen-Abfrage aus Abschnitt 6, daraus dieselben
   Indizes wie bisher. Filter, Sortierung und Suche bleiben unverändert.
4. **Jahre/Jahrzehnte:** Zusammenfassungen beim Start aus der Albumliste berechnen, KI-Texte aus `periodText`.
5. **Album-Detail-Endpunkt** neu: `SELECT * FROM album WHERE "key" = ?`, json-Spalten mit Jackson in DTOs.
6. **Künstler, Labels, Genres, Styles, Länder, Städte, Welt:** keine Initialisierung mehr; jeder Aufruf fragt die
   Zeile per Schlüssel ab und liest die json-Spalten mit den bisherigen DTO-Klassen.
7. JSON-Ladecode, Pfad-Properties (`library.json.path` …) und `quarkus.native.resources.includes` für die JSONs
   entfernen.

## Änderungen

| Datum | Änderung | `schemaVersion` |
|-------|----------|-----------------|
| 2026-12-12 | `album.bandcamp` bekommt `albumId` bzw. `trackId` (Zahl) für den Bandcamp Embedded Player | bleibt 1 |
