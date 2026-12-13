# Konzept: Feld-Konfiguration für die Album-Details

> Status: **Feld-Konfiguration umgesetzt in #48** (`export_fields.json`, `musiccrawler/export/fields/`). Zusätzlich
> zu den Regeln unten gibt es `pick: "merge"` (Links). Der Analysebericht ist noch nicht gebaut. Gehört zu [KONZEPT-SQLITE.md](archiv/KONZEPT-SQLITE.md) und
> [KONZEPT-SQLITE-BEISPIEL.md](archiv/KONZEPT-SQLITE-BEISPIEL.md).

## Ziel

Eine übersichtliche Datei, in der pro Attribut steht:

- **an oder aus** (und warum, mit Datum: die Entscheidung bleibt sichtbar, auch wenn etwas aus ist),
- **woher** es kommt (Quelle im Crawl),
- **Regeln**, wie es umgeformt oder begrenzt wird (z. B. höchstens 50 Einträge, nur bestimmte Unterfelder,
  Liste zu Text, welche Quelle gewinnt).

Dazu ein **Analysebericht**, der die echten Crawl-Daten durchgeht und zeigt, wie groß jedes Attribut werden kann,
welche Alben die Ausreißer sind und was die aktuelle Auswahl an Größe ausmacht.

## Datei `export_fields.json` (im Crawler-Ordner, neben `config.json`)

Eigene Datei statt eines weiteren Abschnitts in config.json, damit sie für sich lesbar bleibt. JSON kennt keine
Kommentare, deshalb trägt jeder Eintrag ein Feld `note`.

Mit deinen Entscheidungen vom 2026-12-11 befüllt:

```json
{
  "album": {
    "type": {
      "enabled": true, "source": "musicbrainz.primary-type",
      "note": "Album, EP, Single, Compilation, Live, Soundtrack"
    },
    "secondaryTypes": {
      "enabled": false, "source": "musicbrainz.secondary-types",
      "note": "Jonas 2026-12-11: raus"
    },
    "releaseCountry": {
      "enabled": true, "source": "discogs.country"
    },
    "labels": {
      "enabled": false, "source": "discogs.labels",
      "rules": {"fields": ["name", "catno"], "maxItems": 5},
      "note": "Jonas 2026-12-11: vorerst raus, kann bei großen Releases viel werden"
    },
    "format": {
      "enabled": false, "source": "discogs.formats",
      "rules": {"joinAsText": ", "},
      "note": "Jonas 2026-12-11: vorerst raus. Mit joinAsText wird daraus \"Vinyl, LP, Album\""
    },
    "tracks": {
      "enabled": true, "source": "discogs.tracklist", "fallback": "bandcamp.tracks",
      "rules": {"fields": ["position", "title", "duration", "credits"], "maxItems": 0},
      "note": "Jonas 2026-12-11: testweise drin, ggf. später reduzieren (maxItems, credits weglassen)"
    },
    "credits": {
      "enabled": true, "source": "discogs.extraartists",
      "rules": {"fields": ["name", "role"], "stripDiscogsNumber": true, "maxItems": 0},
      "note": "Discogs-Credits als Liste [{name, role}]"
    },
    "bandcampCredits": {
      "enabled": true, "source": "albumTexts.bandcamp.credits",
      "note": "Jonas 2026-12-11: getrennt von den Discogs-Credits, Freitext; das Frontend stellt beide Formen dar"
    },
    "notes": {
      "enabled": true, "source": "discogs.notes",
      "rules": {"maxChars": 0}
    },
    "videos": {
      "enabled": true, "source": "discogs.videos",
      "rules": {"fields": ["url", "title", "duration"], "maxItems": 0}
    },
    "links": {
      "enabled": true, "source": ["musicbrainz.relations", "ids"],
      "note": "Spotify, Apple Music usw. erscheinen hier automatisch, sobald sie gecrawlt sind"
    },
    "wikipedia": {
      "enabled": true, "source": "albumTexts.wikipedia",
      "rules": {"fields": ["lang", "title", "url", "summary", "text", "license"]}
    },
    "reviews": {
      "enabled": true, "source": "albumTexts.reviews"
    },
    "bandcamp": {
      "enabled": true, "source": "albumTexts.bandcamp",
      "rules": {"fields": ["about"]},
      "note": "Credits und Tags sind eigene Attribute (bandcampCredits, bandcampTags)"
    },
    "bandcampTags": {
      "enabled": false, "source": "albumTexts.bandcamp.tags",
      "note": "Jonas 2026-12-11: erst mal raus, später testweise"
    },
    "companies": {
      "enabled": false, "source": "discogs.companies",
      "note": "Jonas 2026-12-11: raus (Studio, Presswerk …)"
    },
    "musicbrainzGenres": {
      "enabled": false, "source": "musicbrainz.genres",
      "note": "Jonas 2026-12-11: raus, nur eigene Genres/Styles aus library.json"
    },
    "annotation": {
      "enabled": false, "source": "musicbrainz.annotation"
    }
  }
}
```

Später lässt sich dasselbe für `artist`, `label`, `city` usw. ergänzen.

### Regeln (feste, kleine Auswahl)

Bewusst kein frei programmierbares Regelwerk, sondern wenige Bausteine, die der Export versteht:

| Regel | Wirkung | Beispiel |
|-------|---------|----------|
| `fields` | nur diese Unterfelder behalten | Videos ohne Beschreibung |
| `rename` | Unterfeld umbenennen | `{"rating_max": "ratingMax"}` |
| `maxItems` | Liste kürzen (0 = alle) | höchstens 50 Credits |
| `maxChars` | Text kürzen, an Satzende (0 = alles) | Notizen auf 1.000 Zeichen |
| `joinAsText` | Liste zu einem Text verbinden | Format `"Vinyl, LP, Album"` |
| `pick` | bei mehreren Quellen: `first`, `richest` oder eine feste Quelle | Credits Discogs oder Bandcamp |
| `fallback` | zweite Quelle, wenn die erste leer ist | Tracks von Bandcamp |
| `stripDiscogsNumber` | `"Slash (3)"` → `"Slash"` | Credits |
| `filter` | nur Einträge mit bestimmtem Wert | Credits nur mit Rolle Producer/Vocals/… |

Ein unbekannter Regelname oder ein Tippfehler im Attributnamen bricht den Export mit klarer Meldung ab, damit
nichts still falsch läuft.

**Credits (Jonas, 2026-12-11):** zwei getrennte Attribute. `credits` sind die Discogs-Credits als Liste
(`name`, `role`), `bandcampCredits` der Freitext von Bandcamp. Beide kommen mit, wenn vorhanden; das Frontend zeigt
die jeweilige Form passend an. `pick` bleibt als Regel für spätere Fälle verfügbar.

## Analysebericht

Ein Skript `python analyze_export_fields.py` liest alle Album-Logs und Album-Texte (nur lesen, keine Abfragen an
Quellen, ändert nichts) und schreibt `export/field-report.md`:

```
Alben gesamt: 2.140

Attribut        an   vorhanden  Ø Größe   95 %     Max      größtes Album               Summe (aktuelle Regeln)
--------------  ---  ---------  --------  -------  -------  --------------------------  -----------------------
tracks          an   1.910      1,8 KB    4,2 KB   61 KB    The Beatles – … (Box)       3,9 MB
credits         an   1.650      1,1 KB    3,5 KB   48 KB    …                           2,0 MB
notes           an   1.320      0,6 KB    2,1 KB   12 KB    …                           0,8 MB
videos          an     980      0,4 KB    1,2 KB    9 KB    …                           0,4 MB
wikipedia       an   1.100     14,0 KB   38,0 KB  95 KB    …                          15,4 MB
reviews         an     700      6,5 KB   21,0 KB   70 KB    …                           4,6 MB
labels          aus  1.890      0,2 KB    0,5 KB    3 KB    …                     (0,4 MB, wenn an)
format          aus  1.890      0,1 KB    0,2 KB    1 KB    …                     (0,2 MB, wenn an)
…
Datenbank geschätzt: 29 MB (alles an: 34 MB)

Größte Alben insgesamt (aktuelle Regeln):
  1. The Beatles – …        180 KB  (wikipedia 95 KB, tracks 61 KB, …)
  2. …
```

*(Zahlen frei erfunden, nur um das Format zu zeigen.)*

So siehst du, welche Attribute bei Ausreißern explodieren, und kannst gezielt mit `maxItems`/`maxChars` begrenzen,
statt ganze Attribute auszuschalten. Der Bericht nutzt dieselbe Umform-Logik wie der Export (ein Modul), damit die
Zahlen stimmen.

## Module

```
musiccrawler/export/fields/
  config.py      export_fields.json laden und prüfen (unbekannte Attribute/Regeln -> Fehler)
  sources.py     Rohwerte aus Log-Eintrag und Album-Texten holen ("discogs.tracklist" -> Liste)
  rules.py       die Regeln oben, je eine kleine Funktion
  album.py       Album-Details bauen: Quelle holen -> Regeln anwenden -> Feld
  report.py      Analysebericht
analyze_export_fields.py  CLI für den Bericht
```

`album_details.py` aus dem SQLite-Konzept wird damit zu `export/fields/album.py`.
