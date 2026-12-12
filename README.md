<div align="center">

# 🎧 MusicCrawler

**Aus einer Liste gehörter Alben wird eine vernetzte Musik-Enzyklopädie.**

Der Crawler nimmt eine `library.json` mit Tausenden Alben, sucht für jedes Album, jeden Künstler, jedes Label,
jedes Genre und jeden Ort Daten in einem Dutzend offener Quellen zusammen und baut daraus
eine statische Website und kompakte JSON-Dateien für eine Quarkus-App mit Karten, Globus und Zeitreisen.

![Python](https://img.shields.io/badge/Python-3.13+-3776AB?logo=python&logoColor=white)
![Quellen](https://img.shields.io/badge/Quellen-14-8A2BE2)
![Tests](https://img.shields.io/badge/Tests-pytest-0A9EDC?logo=pytest&logoColor=white)
![Konsole](https://img.shields.io/badge/Konsole-rich-FF6F00)
![KI-Texte](https://img.shields.io/badge/KI--Texte-Claude%20API-D97757)
![Daten](https://img.shields.io/badge/Daten-MusicBrainz%20·%20Discogs%20·%20Wikidata%20·%20OSM-555)

</div>

---

## Inhalt

- [Was der Crawler macht](#-was-der-crawler-macht)
- [Der große Überblick](#️-der-große-überblick)
- [Ein Lauf in sieben Phasen](#-ein-lauf-in-sieben-phasen)
- [Die Quellen](#-die-quellen)
- [Der Export](#-der-export)
- [Höflich und robust crawlen](#️-höflich-und-robust-crawlen)
- [Installation und Nutzung](#-installation-und-nutzung)
- [Projektstruktur](#-projektstruktur)
- [Weiterführende Doku](#-weiterführende-doku)

---

## ✨ Was der Crawler macht

| | |
|---|---|
| 💿 **Alben anreichern** | Findet zu jedem Album Bandcamp-, Discogs- und MusicBrainz-Einträge, Erscheinungsdaten, Wikipedia-Artikel, Kritiken, Bandcamp-Texte und auf Wunsch Lyrics. |
| 🖼️ **Cover besorgen** | Lädt fehlende Cover aus fünf Quellen, speichert Originale (1200 px) und webp-Vorschaubilder (400 px) und rechnet für jedes Cover einen winzigen **ThumbHash** als unscharfe Vorschau. |
| 🧑‍🎤 **Künstler und Labels** | Biografien, Mitglieder, Lebensdaten, Mutter- und Sublabels, Bilder und Links aus MusicBrainz, Discogs, Wikidata, Wikipedia, Last.fm und Bandcamp. |
| 🏷️ **Genres und Styles** | Herkunft, Über- und Untergenres, Last.fm-Reichweite und Discogs-Zahlen. Genres sind nur die 15 Discogs-Hauptgenres, alles andere ist Style. |
| 🗺️ **Länder und Städte** | Musikgeschichte des Ortes, Szene (Bands, Labels, Genres), echte Umrisse für Karten (Natural Earth, OpenStreetMap) und Konzertorte aus OpenStreetMap. |
| 📊 **Auswertungen** | Popularität jedes Albums innerhalb der Sammlung, Zusammenfassungen pro Genre, Ort, Jahr und Jahrzehnt, eine kompakte Weltübersicht für den Globus. |
| 🤖 **KI-Texte** | Ein Text pro Jahr und Jahrzehnt über dessen Bedeutung in der Musikgeschichte, mit Bezug auf die Lieblingsalben der Sammlung (Claude API, einmal erzeugt und dann gecacht). |
| 🌐 **Website** | Statische HTML-Seiten pro Jahr, Jahrzehnt und Sonderliste mit Suche, Sortierung, Filtern und Cover-Wand. |

---

## 🗺️ Der große Überblick

Drei Ebenen, sauber getrennt: **Quellen** liefern Rohdaten, der **Crawler** speichert alles in eigenen
Datenablagen, und der **Export** liest nur diese Ablagen, ohne selbst ins Netz zu gehen.

```mermaid
flowchart TB
    LIB[("<b>📄 library.json</b><br/>Alben der Sammlung")]
    SRC["<b>🌍 Quellen</b><br/>MusicBrainz · Discogs<br/>Bandcamp · Last.fm<br/>Wikidata · Wikipedia<br/>Cover Art Archive<br/>iTunes · LRCLIB<br/>OpenStreetMap<br/>Natural Earth"]

    CRAWL{{"<b>⚙️ Crawler</b><br/>generate_site.py<br/>crawl_entities.py<br/>7 Phasen, parallel, fortsetzbar"}}

    STORE[("<b>💾 Datenablagen</b><br/>log/ · album_covers/<br/>album_texts/ · entities/")]

    HTML["<b>🌐 Website</b><br/>statische HTML-Seiten"]
    EXP{{"<b>📦 Export</b><br/>export_enriched_library.py<br/>zusammenführen<br/>auswerten"}}
    AI["<b>🤖 Claude API</b><br/>KI-Texte"]

    Q[("<b>☕ Quarkus-App</b><br/>11 JSON-Dateien")]
    F[("<b>📁 Crawler-Ordner</b><br/>Texte, Entitäten, Bilder")]

    LIB --> CRAWL
    SRC <--> CRAWL
    CRAWL --> STORE
    STORE --> HTML
    STORE --> EXP
    AI -.-> EXP
    EXP --> Q
    EXP --> F
```

### Die Eingabe

Die `library.json` erzeugt ein externes Skript, das Hörgewohnheiten aus Streamingdiensten, Text- und JSON-Dateien,
Discogs und Musikdateien zusammenträgt. Ein Album sieht so aus:

```json
{
  "albumArtist": ["Germs"],
  "artist": "Germs",
  "title": "(GI)",
  "genre": ["Rock"],
  "style": ["Punk"],
  "publisher": ["Slash"],
  "releaseYear": "1979",
  "country": "US",
  "city": "Los Angeles, CA",
  "rating": "9",
  "addedDate": "2021-04-07 10:05:45",
  "discogs_artist_id": "257157",
  "discogs_release_id": "374364",
  "hidden": false, "owned": false, "favorite": false, "wishlist": false
}
```

> [!NOTE]
> `country` ist meist das Herkunftsland des Künstlers, `city` sein aktueller Ort oder der Aufnahmeort. Beides muss
> nicht zusammenpassen. Steht im Stadtfeld ein Komma, wird geteilt: `"Chicago, IL"` → `city: "Chicago"`, `state: "IL"`.

---

## 🔄 Ein Lauf in sieben Phasen

`generate_site.py` arbeitet die Sammlung in festen Phasen ab, die neuesten Alben zuerst. Jede Phase zeigt einen
Fortschrittsbalken, lässt sich mit <kbd>s</kbd> überspringen oder mit <kbd>q</kbd> beenden und speichert
zwischendurch, sodass der nächste Lauf genau dort weitermacht.

```mermaid
flowchart TD
    A["📋 1 · Seiten planen<br/><sub>Jahre, Jahrzehnte, Sonderseiten</sub>"]
    B["💿 2 · Alben anreichern<br/><sub>Bandcamp → Discogs → MusicBrainz → Texte</sub>"]
    C["🖼️ 3 · Cover laden<br/><sub>Bandcamp, Cover Art Archive, Last.fm, iTunes</sub>"]
    D["🌐 4 · HTML rendern<br/><sub>nur lokal, kein Netz</sub>"]
    E["🧑‍🎤 5 · Künstler & Labels"]
    F["🏷️ 6 · Genres & Styles"]
    G["🗺️ 7 · Länder & Städte"]
    X(["✅ Fertig"])

    A --> B --> C --> D --> E --> F --> G --> X

    B -. "q" .-> S(["💾 gespeichert,<br/>nächster Lauf macht weiter"])
    C -. "q" .-> S
    E -. "q" .-> S
```

### 💿 Alben

Jedes Album durchläuft dieselben Schritte. Spätere Schritte nutzen, was frühere gefunden haben, und suchen nicht neu.

| Schritt | Quelle | Ergebnis |
|---|---|---|
| `bandcamp` | Bandcamp-Suche | Album- und Künstlerlink |
| `discogs` | Discogs API | Release, Master, Tracklist, Credits, Community-Werte, Videos |
| `musicbrainz` | MusicBrainz | Release-Group, Erstveröffentlichung, Bewertungen, Links zu Wikidata, AllMusic, Pitchfork … |
| `wikipedia` | Wikipedia über Wikidata | ganze Artikel in allen eingestellten Sprachen |
| `bandcamp` (Texte) | Bandcamp-Seite | Beschreibung, Credits, Tags, Tracks |
| `reviews` | in MusicBrainz verlinkte Kritiken + „Reception“ aus Wikipedia | Kritiken mit Quelle und Lizenz |
| `lyrics` | Bandcamp, dann LRCLIB | Songtexte pro Track (standardmäßig aus) |

### 🧑‍🎤 Künstler, Labels und Themen

Für Künstler (`albumArtist`) und Labels (`publisher`) kommen die IDs zuerst aus den Albumdaten, eine Namenssuche ist
der letzte Ausweg. Genres, Styles, Länder und Städte bekommen eigene Schritte:

| Schritt | Künstler / Labels | Genres / Styles | Länder / Städte |
|---|:---:|:---:|:---:|
| `musicbrainz` – Typ, Ort, Lebensdaten, Aliase, Links | ✅ | | |
| `discogs` – Profil, Mitglieder, Sublabels / Link und Releasezahl | ✅ | ✅ | |
| `wikidata` – Gründung, Herkunft, Über-/Untergenres, Koordinaten | ✅ | ✅ | ✅ |
| `wikipedia` – Artikel, bei Orten zuerst die Musikgeschichte | ✅ | ✅ | ✅ |
| `lastfm` – Bio, Tags, Reichweite | ✅ | ✅ | |
| `bandcamp` – Bio, Ort, Bild | ✅ | | |
| `scene` – bekannte Bands, Genres, Labels des Ortes | | | ✅ |
| `area` – echte Ausdehnung und Umriss für Karten | | | ✅ |
| `venues` – Konzertorte, offene und geschlossene | | | 🏙️ |
| `images` – Bilder als webp | ✅ | ✅ | ✅ |

```mermaid
flowchart TB
    subgraph AREA["area"]
        direction TB
        L["Land"] --> NE["Natural Earth 1:50m<br/>Kerngebiet ohne Übersee"]
        C["Stadt"] --> WD["Wikidata<br/>OSM-Relation P402"] --> NOM["Nominatim<br/>Stadtumriss"]
        WD -. "kein Treffer" .-> SQ["Quadrat aus<br/>Wikidata-Fläche"]
    end
    subgraph VEN["venues"]
        direction TB
        OV["Overpass API<br/>music_venue, nightclub,<br/>concert_hall …"]
        MB["MusicBrainz<br/>Places"]
        OV --> M["zusammenführen,<br/>bekannteste zuerst"]
        MB --> M
    end
    NOM -- "Stadtgrenze" --> OV
```

> [!TIP]
> Städte werden nach Bekanntheit zugeordnet (Sydney in Australien, nicht in Nova Scotia), das Land der Alben zählt
> nur doppelt, und nur Orte auf der Erde gelten. Falsche Treffer lassen sich in `topic_overrides.json` korrigieren.

---

## 🌍 Die Quellen

Jede Quelle ist ein eigenes Modul in `musiccrawler/sources/`, das nur abfragt und auswertet.

| Quelle | Wofür | Zugang |
|---|---|---|
| [MusicBrainz](https://musicbrainz.org) | Alben, Künstler, Labels, Bewertungen, Places | frei |
| [Discogs](https://www.discogs.com) | Releases, Credits, Community, Künstler, Labels, Genres | `DISCOGS_TOKEN` |
| [Bandcamp](https://bandcamp.com) | Links, Cover, Albumtexte, Bios | frei |
| [Wikidata](https://www.wikidata.org) | IDs, Daten, Szene eines Ortes, Genre-Stammbaum | frei |
| [Wikipedia](https://www.wikipedia.org) | Artikel in mehreren Sprachen | frei |
| [Last.fm](https://www.last.fm) | Bios, Tags, Reichweite, Cover | `LAST_FM_API_KEY` |
| [Cover Art Archive](https://coverartarchive.org) | Cover | frei |
| [iTunes Search](https://performance-partners.apple.com/search-api) | Cover | frei |
| [LRCLIB](https://lrclib.net) | Lyrics (optional) | frei |
| Kritiken | Rezensionsseiten aus MusicBrainz-Links | frei |
| [OpenStreetMap Overpass](https://overpass-api.de) | Konzertorte | frei, eigener User-Agent |
| [Nominatim](https://nominatim.openstreetmap.org) | Stadtumrisse | frei |
| [Natural Earth](https://www.naturalearthdata.com) | Ländergrenzen | einmaliger Download |
| [Claude API](https://www.anthropic.com/api) | KI-Texte zu Jahren und Jahrzehnten | `ANTHROPIC_API_KEY` |

---

## 📦 Der Export

`export_enriched_library.py` liest Sammlung und Ablagen, wertet aus und schreibt **eine SQLite-Datenbank** für die
Quarkus-App (`export.database.file`, z. B. `<Quarkus>/src/main/data/music.db`). Er crawlt nicht selbst (bis auf die
optionalen KI-Texte). Die Datenbank enthält alles, was früher in den JSON-Dateien unten stand, und pro Album
zusätzlich Details wie Tracklist, Credits, Notizen, Videos, Links, Wikipedia, Reviews und Bandcamp-Text. Welche
Details mit welchen Begrenzungen hineinkommen, steht in [`export_fields.json`](export_fields.json). Aufbau der
Datenbank für die App: [docs/SQLITE-SCHNITTSTELLE.md](docs/SQLITE-SCHNITTSTELLE.md). Mit `--json` entstehen
zusätzlich die alten JSON-Dateien (nur geschrieben, wenn sich ihr Inhalt geändert hat).

```mermaid
flowchart TB
    IN[("<b>💾 Ablagen des Crawlers</b><br/>log/ · Cover<br/>album_texts/ · entities/")]

    EXP{{"<b>📦 Export</b><br/>export_enriched_library.py"}}

    Q["<b>☕ Quarkus-Projekt</b><br/><sub>export.database.file</sub><br/><br/>music.db (SQLite)<br/><sub>mit --json zusätzlich die JSON-Dateien in export.resources_dir</sub>"]

    CF["<b>📁 Crawler-Ordner</b><br/><sub>export/</sub><br/><br/>album-texts/<br/>entities/<br/>period-texts/ (KI-Cache)<br/>thumbhash-cache.json"]

    IN --> EXP
    EXP --> Q
    EXP --> CF
```

Bilder bleiben Dateien im Crawler-Ordner, in der Datenbank steht nur der Pfad. Jede frühere JSON-Datei ist eine
Tabelle (`library.json` → `album`, `albumArtists.json` → `artist`, `publisher.json` → `label`, …); von `year.json` /
`decade.json` bleiben nur die KI-Texte (`periodText`), die Zusammenfassungen rechnet die App selbst.

| Datei (mit `--json`) | Inhalt |
|---|---|
| `library.json` | alle sichtbaren Alben, ergänzt um Links (`urlCover`, `urlWikipedia`, `urlArtist`, `urlAlbum`, `urlVideo`, `urlTexts`), Daten (`firstReleaseDate`, `releaseDate`), `popularity` und `thumbHash` |
| `albumArtists.json` | ein Eintrag pro Künstler: Typ, Mitglieder, Orte, Lebensdaten, Genres, Texte, Bild, `myRating`, `communityRating`, Stadt mit Koordinaten |
| `publisher.json` | ein Eintrag pro Label: Labelcode, Mutter- und Sublabels, Ort, Gründung, Texte, `firstYear`/`lastYear` |
| `genres.json` / `styles.json` | Zahlen aus der Sammlung, typische Styles, Top-Künstler und -Labels, Herkunft, Stammbaum, Texte |
| `countries.json` / `cities.json` | Szene, Musikgeschichte, Koordinaten, Kartenausschnitt (`bounds`), Umriss (`outline`), Konzertorte |
| `world.json` | kompakte Weltübersicht für den Globus: Kennzahlen, alle Länder, die wichtigsten Städte, Genres, Labels, Künstler |
| `year.json` / `decade.json` | Zusammenfassung pro Jahr und Jahrzehnt mit Highlights und KI-Text |
| `releaseYears.json` | alle Erscheinungsjahre und Jahrzehnte |

<details>
<summary><b>Beispiel: ein Album in library.json</b></summary>

```json
{
  "albumArtist": ["Germs"],
  "title": "(GI)",
  "releaseYear": "1979",
  "urlCover": "cover/1979/germs--gi.webp",
  "urlWikipedia": "https://en.wikipedia.org/wiki/GI_(album)",
  "urlArtist": "https://feedingtuberecords.bandcamp.com",
  "urlAlbum": "https://feedingtuberecords.bandcamp.com/track/germs-gi",
  "urlVideo": "https://youtu.be/vGitt-j0Rm8",
  "urlTexts": "album-texts/1979/g/germs--gi.json",
  "firstReleaseDate": "1979-10",
  "releaseDate": "1979-10",
  "releaseDateSource": "musicbrainz",
  "popularity": 93,
  "thumbHash": "XekJNxq4h4iAd3h7d3iIiIh3iAu4R4AE"
}
```

</details>

<details>
<summary><b>Beispiel: ein Jahr in year.json</b></summary>

```json
{
  "year": 1979, "decade": 1970,
  "totals": {"albums": 34, "share": 0.016, "artists": 31, "labels": 25, "countries": 6, "cities": 14, "myRating": 8.1, "popularity": 58},
  "genres": [{"name": "Rock", "albums": 30, "share": 0.882}],
  "typicalStyles": [{"name": "Post-Punk", "albums": 9, "lift": 3.2}],
  "cities": [{"key": "Manchester, UK", "name": "Manchester", "country": "UK", "albums": 4, "share": 0.118}],
  "highlights": [{"albumArtists": ["Joy Division"], "title": "Unknown Pleasures", "myRating": 10, "popularity": 92}],
  "text": {"de": "1979 …"},
  "textSource": {"type": "ai", "model": "claude-opus-5-5", "generatedAt": "2026-12-02"}
}
```

</details>

### 📈 Popularität

`popularity` (0–100) ist der Rang eines Albums **innerhalb der eigenen Sammlung**: 90 heißt beliebter als 90 % der
eigenen Alben. Eingerechnet werden nur bereits gecrawlte Daten, ausgegeben wird nur der Gesamtwert.

```mermaid
flowchart LR
    A["Discogs have + want<br/><b>× 1,0</b>"] --> S(("Score"))
    B["Discogs-Stimmen<br/><b>× 0,5</b>"] --> S
    C["MusicBrainz-Stimmen<br/><b>× 0,5</b>"] --> S
    D["Wikipedia-Artikel<br/><b>+ 0,5</b> · je Sprache <b>+ 0,1</b>"] --> S
    E["Kritiken<br/><b>je + 0,3</b>"] --> S
    S --> R["Rang in der Sammlung<br/><b>popularity 0–100</b>"]
```

Zahlen werden logarithmisch gedämpft (`log10(1 + x)`), damit Klassiker nicht alles überstrahlen.

### 🤖 KI-Texte zu Jahren und Jahrzehnten

Für `year.json` und `decade.json` schreibt die Claude API einen Text über die Bedeutung des Zeitraums in der
Musikgeschichte, mit Bezug auf die bestbewerteten Alben der Sammlung. Weil jeder Text Geld kostet, gilt eine
strenge Regel: **Ein einmal erzeugter Text wird nie automatisch neu geschrieben.**

```mermaid
flowchart TD
    P["Jahr / Jahrzehnt"] --> Q{"Text im Cache?"}
    Q -- ja --> U["✅ Cache verwenden<br/><sub>auch wenn sich Daten oder Modell geändert haben</sub>"]
    Q -- nein --> M{"genug Alben<br/>und API-Key?"}
    M -- nein --> N["ohne Text weiter"]
    M -- ja --> API["🤖 Claude API"] --> C[("export/period-texts/")] --> U
    R["--refresh-period-texts 1979 1980s"] -. "nur ausdrücklich" .-> API
```

Kostenlos nachbessern lässt sich der Cache mit `clean_period_texts.py`, gezielt überarbeiten (mit Kostenschätzung und
Rückfrage) mit `revise_period_texts.py`.

### 🌫️ ThumbHash

Jedes Album mit lokalem Cover bekommt einen [ThumbHash](https://evanw.github.io/thumbhash/): etwa 25 Byte, aus denen
das Frontend sofort eine unscharfe Vorschau malt und dann weich auf das echte Cover überblendet. Gerechnet wird
lokal auf allen CPU-Kernen, gecacht und nur bei geänderter Cover-Datei neu.

---

## 🛡️ Höflich und robust crawlen

Der Crawler läuft über Tausende Einträge und darf dabei **nie von einer Quelle blockiert werden** und **nie hängen
bleiben**. Alle Anfragen gehen deshalb durch denselben Weg:

```mermaid
flowchart TB
    W1["Worker 1"] & W2["Worker 2"] & W3["Worker …"] --> RL
    RL["⏱️ rate_limit.py<br/>Abstand und Parallelität<br/>pro Host, für alle Worker"] --> BR
    BR["🔌 breaker.py<br/>Pause nach Fehlerserien"] --> HTTP
    HTTP["🌐 http.py<br/>User-Agent, Retries,<br/>Retry-After"] --> SRC[("Quelle")]
    SRC -- "429" --> P["⏸️ Host pausiert<br/>für alle Worker"]
```

| Quelle | Abstand | gleichzeitig |
|---|---|:---:|
| MusicBrainz | 1,2 s | 1 |
| Discogs | 1,1 s, dazu Pause bei knappem Restkontingent | 1 |
| Bandcamp | 1 s | 1 |
| Last.fm | 0,25 s | 4 |
| Wikipedia, Wikidata, Cover Art Archive | 0,2 s | 4 |
| Wikidata SPARQL | 1 s, Pause nach 3 Timeouts in Folge | 1 |
| Nominatim | 1,1 s | 1 |
| Overpass | 2 s, Statusprüfung, Tageslimit, Ausweichserver | 1 |

- **Nicht gefunden** wird erst nach `retryAfterDays` (Standard 45 Tage) erneut gesucht, **Fehler** beim nächsten Lauf.
- **Jeder Eintrag** bekommt höchstens 10 Minuten, danach werden die restlichen Schritte als `error` markiert.
- **Sperren** (403/406, abgelehnte Verbindung) merkt sich der Crawler über Läufe hinweg und fragt dort nicht mehr an.
- **Parallel:** `"workers": 4` in `config.json` oder `--workers N`, die Limits gelten trotzdem für den ganzen Prozess.

<p align="center">
  <img src="docs/konsole-parallel.png" alt="Konsole mit Fortschrittsbalken und mehreren Workern" width="85%">
</p>

---

## 🚀 Installation und Nutzung

```bash
pip install -r requirements.txt
```

Schlüssel und Kontakt kommen in eine `.env`:

```dotenv
USER_AGENT="MusicCrawler/1.0 (du@example.com)"   # MusicBrainz und Wikimedia bitten darum
DISCOGS_TOKEN=...
LAST_FM_API_KEY=...
ANTHROPIC_API_KEY=...                            # nur für die KI-Texte
```

| Befehl | Was passiert |
|---|---|
| `python generate_site.py` | kompletter Lauf: alle sieben Phasen |
| `python generate_site.py --year 1979` | nur ein Jahr (`--decade 1980s`, `--specials-only`) |
| `python generate_site.py --no-crawler --no-covers` | nur aus vorhandenen Daten rendern |
| `python crawl_entities.py --type city --step venues` | gezielt Künstler, Labels oder Themen nachholen |
| `python crawl_entities.py --name "Germs" --force` | einen Eintrag komplett neu abfragen |
| `python export_enriched_library.py` | die SQLite-Datenbank für die Quarkus-App (`--json`: zusätzlich die JSON-Dateien) |
| `python analyze_database.py` | was in der music.db wie viel Platz braucht (Tabellen, Spalten, größte Alben) |
| `python export_enriched_library.py --refresh-period-texts 1979` | einen KI-Text bewusst neu schreiben |
| `python export_cover_hd.py` | hochaufgelöste Cover für die Detailansicht als AVIF nach `export/cover-hd/` (nur neue; `--force` alle) |
| `python download_covers.py` | interaktiver Cover-Download für Listen in `lists/*.txt` |
| `python summarize_missing_metadata.py` | Übersicht, wo Discogs- oder MusicBrainz-Daten fehlen |
| `python -m pytest` | Unit-Tests und Snapshot-Test mit simuliertem Netz |

Alle Einstellungen (Quellen, Schritte, Listenlängen, Ordner) stehen in `config.json`.

### 🌐 Die Website

Pro Erscheinungsjahr, Jahrzehnt und Sonderliste (eigene Platten, Favoriten, Sampler, Wunschliste) entsteht eine
HTML-Seite. Jede Album-Kachel zeigt Cover, Bewertung, Künstler, Titel, Label, Ort und Genre mit Links. Dazu gibt es
eine Suche über alle Felder, Sortierung nach Bewertung, Künstler oder Datum, Filter und mit <kbd>h</kbd> eine reine
Cover-Wand.

---

## 🧩 Projektstruktur

Jede Aufgabe hat ihr eigenes Modul, und die Abhängigkeiten zeigen nur in eine Richtung:

```mermaid
flowchart TB
    CLI["🖥️ Skripte<br/>generate_site · crawl_entities · export_enriched_library · download_covers"]

    subgraph PKG["musiccrawler/"]
        direction TB
        ENR["enrich/<br/><sub>Phasen und Schritte für<br/>Alben, Entitäten, Themen</sub>"]
        COV["covers/<br/><sub>finden, laden,<br/>skalieren, ThumbHash</sub>"]
        WEB["website/<br/><sub>HTML aus Daten,<br/>nie Netz</sub>"]
        EXP["export/<br/><sub>JSON für Quarkus,<br/>liest nur</sub>"]
        SRC["sources/<br/><sub>ein Modul pro Quelle,<br/>nur abfragen und parsen</sub>"]
        CORE["core/<br/><sub>Konfiguration, Logs, Ablagen,<br/>Genres, Städte, Geo, Worker, Konsole</sub>"]
    end

    CLI --> ENR & COV & WEB & EXP
    ENR --> SRC
    COV --> SRC
    EXP -. "nur KI-Texte" .-> SRC
    ENR & COV & WEB & EXP --> CORE
```

```
musiccrawler/
├── core/      gemeinsame Grundlagen, ohne Netz und ohne HTML
├── sources/   musicbrainz, discogs, bandcamp, wikidata, wikipedia, lastfm, overpass, nominatim, …
├── enrich/    album · entity · topic (je ein Schritt pro Methode) und *_phase.py (Schleifen, Speichern)
├── covers/    Cover finden, laden, ablegen, ThumbHash
├── export/    library, albumArtists, publisher, topics, world, periods, popularity, KI-Texte
└── website/   Seitenplan, Album-Kacheln, Navigation, page_script.js
tests/         Unit-Tests und Snapshot-Test (feste Daten, simuliertes Netz)
```

---

## 📚 Weiterführende Doku

| Dokument | Inhalt |
|---|---|
| [docs/ANFORDERUNGEN.md](docs/ANFORDERUNGEN.md) | Was Crawler und Export leisten sollen, offene Wünsche und Umgesetztes mit PR-Nummern |
| [docs/REFERENZ.md](docs/REFERENZ.md) | Technische Referenz (englisch): jedes Feld, jeder Schritt, jede Option, neue Quelle hinzufügen |
