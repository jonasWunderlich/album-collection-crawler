# Datenkatalog

Welche Daten der Crawler sammelt, wo sie liegen und was davon heute im Export landet.
**Pflegen:** Wer einen Crawl-Schritt oder ein Exportfeld hinzufügt oder entfernt, trägt das hier ein.

Seit #48 schreibt der Export eine SQLite-Datenbank statt der JSON-Dateien: alles mit ✅ steht dort in der Tabelle
der früheren Datei (library.json → `album`, albumArtists.json → `artist` …), siehe [SQLITE-SCHNITTSTELLE.md](SQLITE-SCHNITTSTELLE.md).

Legende für die Spalte „Genutzt“:

- ✅ wird heute exportiert (in welcher Datei)
- 🟡 fließt nur in eine berechnete Zahl ein (z. B. `popularity`), der Wert selbst wird nicht exportiert
- 🆕 neu in der SQLite-DB als Album-Detail (Auswahl Jonas, 2026-12-11, an/aus in [`export_fields.json`](../export_fields.json))
- ⏸ in `export_fields.json` eingetragen, aber vorerst ausgeschaltet
- ⬜ gesammelt, aber ungenutzt
- ❌ wird (noch) nicht gesammelt

## 1. Alben

### 1.1 library.json (eigene Pflege, Eingang)

| Feld | Genutzt |
|------|---------|
| `albumArtist[]`, `artist`, `title`, `releaseYear`, `genre[]`, `style[]`, `publisher[]`, `country`, `city`, `rating`, `addedDate`, `lastPlayedDate`, `video` | ✅ library.json (ohne `hidden`-Alben); Stadt wird in `city` + `state` getrennt |
| Flags `owned`, `wishlist`, `favorite`, `fan`, `reissue`, `tino`, `wire`, `hidden` | ✅ library.json (`hidden` filtert nur) |
| `discogs_artist_id`, `discogs_release_id` | ✅ library.json; steuert außerdem den Discogs-Schritt und `discogsId` in albumArtists.json |

### 1.2 Album-Log `log/<jahr>.json` (ein Eintrag pro Album)

| Quelle / Feld | Inhalt | Genutzt |
|---------------|--------|---------|
| `links.ARTIST_LINK`, `links.ALBUM_LINK` | Bandcamp-Künstler- und Albumseite | ✅ `urlArtist`, `urlAlbum` |
| `links.VIDEO_LINK` | Video (falls in library.json keins) | ✅ `urlVideo` |
| `album_art` | Status der Cover-Suche, Quelle | ⬜ (intern) |
| `wikipedia` | URL des Wikipedia-Artikels | ✅ `urlWikipedia` |
| `texts.<schritt>` | Status der Text-Schritte | ⬜ (intern) |
| **Discogs** `discogs.*` (parsed) | `id`, `master_id`, `master_url`, `barcodes`, `catnos`, `country`, `genres`, `styles` | ⬜ |
| Discogs `raw_data.released` | Datum dieser Pressung | ✅ `releaseDate` (wenn passend zum Jahr) |
| Discogs `raw_data.community` | have, want, Bewertung + Stimmen | 🟡 `popularity`; Bewertung 🟡 `communityRating` der Künstler/Labels |
| Discogs `raw_data.tracklist` | Position (A1 …), Titel, Dauer, Gastmusiker pro Track (`extraartists`) | 🆕 Tracks (heute nur indirekt über den Lyrics-Schritt) |
| Discogs `raw_data.extraartists` | Credits: Produzent, Toningenieur, Musiker mit Rolle | 🆕 Credits |
| Discogs `raw_data.formats` | Format, Anzahl, Beschreibungen (LP, 7", Album, Reissue, Limited …) | ⏸ `format` |
| Discogs `raw_data.labels` | Label + Katalognummer | ⏸ `labels` |
| Discogs `raw_data.country` | Release-Land dieser Pressung | 🆕 Release-Land |
| Discogs `raw_data.notes` | Freitext-Notizen zum Release | 🆕 Notizen |
| Discogs `raw_data.videos` | verlinkte Videos (URL, Titel, Dauer) | 🆕 Videos |
| Discogs `raw_data.companies` | aufgenommen in, gepresst von, gemastert bei | ⏸ `companies` |
| Discogs `raw_data.identifiers` | Barcode, Matrix, Rechte-Codes | ⬜ |
| Discogs `raw_data.artists`, `.labels[].id` | Discogs-IDs | ✅ indirekt: Auflösung der Künstler/Labels |
| Discogs `raw_data.images` | Bild-URLs (nur mit Login abrufbar) | ⬜ |
| **MusicBrainz** `musicbrainz.*` (Release-Group) | `id`, `title`, `disambiguation` | ⬜ |
| MusicBrainz `first-release-date` | Erstveröffentlichung | ✅ `firstReleaseDate`, `releaseDate` |
| MusicBrainz `primary-type`, `secondary-types` | Album, EP, Single, Compilation, Live, Soundtrack … | 🆕 `type`; ⏸ `secondaryTypes` |
| MusicBrainz `relations` (URL) | Wikidata, Wikipedia, AllMusic, Discogs-Master, weitere Datenbanken, Reviews, Lyrics | 🆕 Links (Wikidata/Wikipedia/Reviews werden schon intern genutzt) |
| MusicBrainz `rating` | Wert + Stimmen | 🟡 `popularity`, `communityRating` der Künstler |
| MusicBrainz `genres` | Community-Genres mit Zählung | ⏸ `musicbrainzGenres` |
| MusicBrainz `annotation` | Freitext | ⏸ `annotation` |
| MusicBrainz `artist-credit` | beteiligte Künstler mit MBID | ✅ indirekt: Auflösung der Künstler |

### 1.3 Album-Texte `album_texts/<jahr>/<x>/<stem>.json`

| Schritt | Inhalt | Genutzt |
|---------|--------|---------|
| `wikipedia` | vollständige Artikel en + de (Titel, URL, Text, Lizenz) | ✅ als Datei in `export/album-texts`, `urlTexts`; 🟡 `popularity`; 🆕 in die DB |
| `bandcamp` | Beschreibung, Credits, Tags, Veröffentlichungsdatum, Tracks mit Dauer und Lyrics, Bandcamp-ID (`album_id` bzw. `track_id`) | ✅ Datei; 🆕 `bandcamp.about`, `bandcamp.albumId`/`trackId` (Embedded Player), `bandcampCredits`, Tracks als Ersatz; ⏸ `bandcampTags` |
| `bandcampId` | holt nur die Bandcamp-ID für Alben nach, deren Bandcamp-Details schon vorher gespeichert waren (Seite wird nur bei fehlender ID geladen, übrige Texte bleiben unverändert) | ✅ füllt `bandcamp.albumId`/`trackId` |
| `reviews` | Quelle, URL, Titel, Autor, Datum, Wertung, Text | ✅ Datei; 🟡 `popularity`; 🆕 in die DB |
| `lyrics` | Lyrics pro Track (Bandcamp, LRCLIB) | ✅ Datei; Schritt ist abgeschaltet (zu langsam) |

### 1.4 Cover

| Was | Genutzt |
|-----|---------|
| Original + webp-Thumbnail (`album_covers/`, `export/thumb/`) | ✅ `urlCover` |
| ThumbHash (`export/thumbhash-cache.json`) | ✅ `thumbHash` |
| iTunes-Suche (nur zum Cover-Download) | ⬜ die Apple-Music-URL des Treffers wird nicht gespeichert |

### 1.5 Noch nicht gesammelt

| Was | Mögliche Quelle | Status |
|-----|-----------------|--------|
| Spotify-Link | MusicBrainz-**Releases** (nicht Release-Group) mit `url-rels` „streaming“; Wikidata-Eigenschaft „Spotify album ID“ | ❌ gewünscht |
| Apple-Music-Link | MusicBrainz-Releases „streaming“; Wikidata „Apple Music album ID“; iTunes-Suche (`collectionViewUrl`) | ❌ gewünscht |
| RateYourMusic-Link | MusicBrainz-Release-Group-Links („other databases“), sonst Wikidata | 🆕 teils vorhanden, ❌ sonst |
| Last.fm-Hörzahlen | Last.fm `album.getInfo` | ❌ steht in ANFORDERUNGEN.md |

## 2. Künstler und Labels `entities/<albumArtist|publisher>/…/entity.json`

| Quelle | Inhalt | Genutzt |
|--------|--------|---------|
| MusicBrainz | Typ, Area, Lebensdaten, Genres, Aliase, Links, IDs (Wikidata/Discogs/Bandcamp), Bewertung | ✅ albumArtists.json / publisher.json (`type`, `area`, `aliases`, `links`, `communityRating` …) |
| Discogs | Profiltext, Mitglieder/Gruppen, Sublabels/Mutterlabel, Bilder, Links, Labelcode | ✅ `members`, `memberOf`, `sublabels`, `parentLabel`, `about`, `labelCode`, `discogsId` |
| Wikidata | Gründung/Auflösung, Geburt/Tod, Bild, Logo, Wikipedia-Links | ✅ `founded`, `dissolved`, `born`, `died`, `image` |
| Wikipedia | vollständige Artikel en + de | ✅ `about` |
| Last.fm | Bio en + de, Tags, Hörer, ähnliche Künstler | ✅ `about`, `tags`; ⬜ Hörer, ähnliche Künstler |
| Bandcamp | Bio, Ort, Bild | ✅ `about`, `bandcamp` |
| Bilder | bis zu 3 webp-Dateien | ✅ `image` (erstes), alle in `export/entities` |
| aus der Sammlung | Alben, Styles, Genres, Stadt, eigene Wertung | ✅ `albums`, `styles`, `city`, `myRating`, `firstYear`/`lastYear` |

## 3. Genres, Styles, Länder, Städte `entities/<genre|style|country|city>/…`

| Quelle | Inhalt | Genutzt |
|--------|--------|---------|
| Wikidata | Beschreibung, Koordinaten, Herkunft, Eltern-/Subgenres, Region, Bild | ✅ genres/styles/countries/cities.json |
| Wikipedia | Hauptartikel en + de, für Orte die Musikgeschichte | ✅ `about` (`musicHistory`) |
| Wikidata-Szene | bekannte Bands, Genres, Labels, Venues eines Orts | ✅ `scene` |
| Natural Earth / Nominatim | Ländergrenzen, Stadtgrenzen | ✅ `bounds`, `outline` |
| OpenStreetMap + MusicBrainz | Venues mit Koordinaten, offen/geschlossen | ✅ `venues` (max. 150 pro Stadt im Export, alle in entity.json) |
| Last.fm | Tag-Beschreibung, Reichweite | ✅ `lastfmReach`, `description` |
| Discogs | Link, Anzahl Releases | ✅ `discogsReleases`, `links` |
| aus der Sammlung | Kennzahlen, Top-Listen, typicalStyles | ✅ alle Topic-Dateien, world.json |

## 4. Jahre und Jahrzehnte

| Was | Genutzt |
|-----|---------|
| Kennzahlen, Listen, Highlights aus der Sammlung | ✅ year.json, decade.json, releaseYears.json |
| KI-Texte (Claude, Cache `export/period-texts`) | ✅ `text` in year.json/decade.json |
