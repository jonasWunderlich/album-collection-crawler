# Beispiel: ein Album mit allen Details

> Zum Entscheiden, was in die Album-Details kommt. Gehört zu [KONZEPT-SQLITE.md](KONZEPT-SQLITE.md).
> **Jonas' Entscheidungen (2026-12-11) stehen in [KONZEPT-FELDKONFIGURATION.md](../KONZEPT-FELDKONFIGURATION.md)**
> (secondaryTypes, labels, format, Bandcamp-Tags, Firmen, MusicBrainz-Genres vorerst aus; Rest an).
> Das Beispiel zeigt **die Struktur**; Inhalte sind zur Veranschaulichung gewählt und gekürzt (`…`), nicht aus
> deinen echten Crawl-Daten. Felder in camelCase. Pro Block: woher es kommt, wie groß es ungefähr ist und was zu
> entscheiden ist.

## 1. Wie heute (library.json) – bleibt

```json
{
  "key": "1979/germs--gi",
  "albumArtist": ["Germs"], "artist": "Germs", "title": "(GI)",
  "genre": ["Rock"], "style": ["Punk"], "publisher": ["Slash"],
  "releaseYear": "1979", "releaseDate": "1979-10", "firstReleaseDate": "1979-10", "releaseDateSource": "musicbrainz",
  "country": "US", "city": "Los Angeles", "state": "CA",
  "rating": "9", "addedDate": "2021-04-07 09:05:45", "lastPlayedDate": null, "popularity": 93,
  "owned": true, "wishlist": false, "favorite": true, "fan": false, "reissue": false, "tino": true, "wire": false,
  "urlCover": "cover/1979/germs--gi.webp", "thumbHash": "XekJNxq4h4iAd3h7d3iIiIh3iAu4R4AE",
  "urlWikipedia": "https://en.wikipedia.org/wiki/GI_(album)",
  "urlArtist": "https://feedingtuberecords.bandcamp.com",
  "urlAlbum": "https://feedingtuberecords.bandcamp.com/track/germs-gi",
  "urlVideo": "https://youtu.be/vGitt-j0Rm8",
  "discogs_artist_id": "257157", "discogs_release_id": "374364"
}
```

## 2. Einordnung

```json
{
  "type": "Album",
  "secondaryTypes": [],
  "releaseCountry": "US",
  "format": [{"name": "Vinyl", "qty": 1, "descriptions": ["LP", "Album"]}],
  "labels": [{"name": "Slash", "catno": "SR 103"}]
}
```

- **Quelle:** `type`/`secondaryTypes` MusicBrainz (Album, EP, Single, Compilation, Live, Soundtrack …); Rest Discogs
  (gilt für die eingetragene Pressung `discogs_release_id`, nicht unbedingt die Erstpressung).
- **Größe:** < 0,3 KB.
- **Entscheiden:** `format` als Liste wie bei Discogs, oder flach als Text `"Vinyl, LP, Album"`?

## 3. Tracklist

```json
{
  "tracks": [
    {"position": "A1", "title": "What We Do Is Secret", "duration": "0:42", "credits": []},
    {"position": "A2", "title": "Communist Eyes", "duration": "2:21", "credits": []},
    {"position": "…"},
    {"position": "B8", "title": "Shut Down (Annihilation Man)", "duration": "9:40",
     "credits": [{"name": "Gast-Musiker", "role": "Backing Vocals"}]}
  ]
}
```

- **Quelle:** Discogs `tracklist` (Position, Titel, Dauer, `extraartists` = Gastmusiker pro Track); fehlt Discogs,
  die Bandcamp-Tracks.
- **Größe:** ca. 1–3 KB (Box-Sets und Compilations deutlich mehr).
- **Entscheiden:** Gastmusiker pro Track behalten, oder nur in den Album-Credits (Block 4)? Lyrics (Schritt ist
  aus, kaum Daten) weglassen?

## 4. Credits

```json
{
  "credits": [
    {"name": "Darby Crash", "role": "Vocals"},
    {"name": "Pat Smear", "role": "Guitar"},
    {"name": "Lorna Doom", "role": "Bass"},
    {"name": "Don Bolles", "role": "Drums"},
    {"name": "Joan Jett", "role": "Producer"},
    {"name": "…", "role": "Engineer"},
    {"name": "…", "role": "Photography By"}
  ]
}
```

- **Quelle:** Discogs `extraartists` des Release. Rollen sind Discogs-Text („Producer“, „Mastered By“,
  „Design [Sleeve]“ …).
- **Größe:** 0,5–2 KB, bei großen Produktionen 5 KB+.
- **Entscheiden:** alle Rollen, oder nur Musiker + Produktion (Producer, Engineer, Mixed By, Mastered By) und Design/
  Foto weglassen? Discogs schreibt gleichnamige Künstler als „Name (2)“: Zusatz entfernen (Vorschlag: ja).

## 5. Notizen

```json
{
  "notes": "Recorded at … Studios, Los Angeles. Original pressing with printed inner sleeve …"
}
```

- **Quelle:** Discogs `notes`, Freitext der Discogs-Community, oft technisch (Pressungsdetails, Matrix, Rechte).
- **Größe:** 0–3 KB.
- **Entscheiden:** ganz, gekürzt (z. B. erste 500 Zeichen) oder weg?

## 6. Videos

```json
{
  "videos": [
    {"url": "https://www.youtube.com/watch?v=…", "title": "Germs - Lexicon Devil", "duration": 104},
    {"url": "https://www.youtube.com/watch?v=…", "title": "Germs - Media Blitz", "duration": 63}
  ]
}
```

- **Quelle:** Discogs `videos` (meist YouTube, Titel wie hochgeladen). `urlVideo` aus Block 1 bleibt das Hauptvideo.
- **Größe:** 0,1–1 KB; manche Alben haben 20+ Videos.
- **Entscheiden:** alle oder höchstens z. B. 10?

## 7. Links

```json
{
  "links": [
    {"portal": "rateyourmusic", "url": "https://rateyourmusic.com/release/album/germs/gi/"},
    {"portal": "allmusic", "url": "https://www.allmusic.com/album/…"},
    {"portal": "wikidata", "url": "https://www.wikidata.org/wiki/Q…"},
    {"portal": "wikipedia", "lang": "de", "url": "https://de.wikipedia.org/wiki/…"},
    {"portal": "discogs", "url": "https://www.discogs.com/release/374364"},
    {"portal": "discogsMaster", "url": "https://www.discogs.com/master/…"},
    {"portal": "musicbrainz", "url": "https://musicbrainz.org/release-group/…"},
    {"portal": "bandcamp", "url": "https://feedingtuberecords.bandcamp.com/track/germs-gi"},
    {"portal": "spotify", "url": "https://open.spotify.com/album/…"},
    {"portal": "appleMusic", "url": "https://music.apple.com/album/…"}
  ]
}
```

- **Quelle:** MusicBrainz-Links der Release-Group (RateYourMusic, AllMusic, Wikidata …), dazu die bekannten IDs.
  `spotify`/`appleMusic` erst nach dem neuen Crawl-Schritt.
- **Größe:** < 1 KB.
- **Entscheiden:** `portal` als feste Liste von Namen (Vorschlag: wie bei Künstlern/Labels), unbekannte Seiten als
  `"other"` behalten oder weglassen?

## 8. Wikipedia

```json
{
  "wikipedia": [
    {"lang": "en", "title": "(GI)", "url": "https://en.wikipedia.org/wiki/GI_(album)",
     "summary": "(GI) is the only studio album by American punk rock band the Germs …",
     "text": "… vollständiger Artikel …", "license": "CC BY-SA 4.0"},
    {"lang": "de", "title": "(GI)", "url": "https://de.wikipedia.org/wiki/…", "summary": "…", "text": "…", "license": "CC BY-SA 4.0"}
  ]
}
```

- **Quelle:** Album-Texte, Schritt `wikipedia` (vollständige Artikel en + de).
- **Größe:** 2–40 KB pro Sprache, **der größte Block**.
- **Entscheiden:** ganzer Artikel oder nur `summary` (Einleitung) plus Link? Der Abschnitt „Reception“ steckt
  zusätzlich schon in den Reviews (Block 9): dort doppelt?

## 9. Reviews

```json
{
  "reviews": [
    {"source": "Pitchfork", "url": "https://pitchfork.com/reviews/albums/…", "title": "(GI)", "author": "…",
     "date": "…", "rating": "9.0", "ratingMax": "10", "text": "… vollständiger Text …"},
    {"source": "en.wikipedia.org", "url": "…", "title": "Reception", "text": "…", "license": "CC BY-SA 4.0"}
  ]
}
```

- **Quelle:** Review-Seiten aus den MusicBrainz-Links + Abschnitt „Reception“ der Wikipedia.
- **Größe:** 2–20 KB pro Review.
- **Entscheiden:** voller Text, Auszug (z. B. 600 Zeichen) oder nur Quelle, Wertung und Link? Hinweis: fremde
  Review-Texte sind urheberrechtlich geschützt; für eine öffentliche Seite wären Auszug + Link der sichere Weg.

## 10. Bandcamp

```json
{
  "bandcamp": {
    "about": "Remastered reissue of the classic 1979 album …",
    "credits": "Darby Crash – vocals, Pat Smear – guitar …",
    "tags": ["punk", "hardcore", "los angeles"]
  }
}
```

- **Quelle:** Album-Texte, Schritt `bandcamp`. Gilt oft für eine Neuauflage, nicht das Original.
- **Größe:** 0,5–3 KB.
- **Entscheiden:** `credits` behalten (doppelt sich oft mit Block 4)? `tags` behalten (sind freie Bandcamp-Tags,
  nicht deine Styles)?

## Größe insgesamt

| Variante | pro Album | bei 2.000 Alben |
|----------|-----------|-----------------|
| alles vollständig | ca. 10–80 KB | ca. 40–100 MB |
| Wikipedia nur Einleitung, Reviews als Auszug | ca. 3–10 KB | ca. 10–20 MB |

Mit xerial liest Quarkus nur, was abgefragt wird; die Größe betrifft vor allem den Speicherplatz auf dem Pi und die
Dauer beim Kopieren. Mit dem Fallback sqlite4j läge die ganze Datei im RAM.

## Noch nicht im Beispiel, gäbe es aber

- **Firmen** (Discogs `companies`): aufgenommen in, gemastert bei, gepresst von – z. B. das Studio.
- **MusicBrainz-Community-Genres** (nur verlinkt, wenn in deiner Sammlung, sonst Text).
- **MusicBrainz-Annotation** (Freitext).
- **Barcode / Katalognummern** aller Pressungen.
