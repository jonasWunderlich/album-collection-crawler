# Technische Referenz

> Ausführliche Detail-Dokumentation (englisch) zu allen Schritten, Feldern und Optionen. Den Überblick mit Diagrammen gibt es in der [README](../README.md); Anforderungen und Backlog stehen in [ANFORDERUNGEN.md](ANFORDERUNGEN.md).

## Project Structure

    generate_site.py            CLI: plan pages -> enrich albums -> download missing covers (--no-covers) -> render HTML (config.json website.enabled or --website)
                                -> artists & labels -> genres, styles, countries, cities (--no-entities)
    crawl_entities.py           CLI: targeted runs for artists, labels, genres, styles, countries, cities (--name, --step, --force, --older-than, --dry-run, ...)
    download_covers.py          CLI: interactive cover download for lists in lists/*.txt
    export_enriched_library.py  CLI: export library.json, album texts, artists & labels, genres/styles/countries/cities for the Quarkus app

    musiccrawler/
      core/       shared basics, no network and no HTML
                  config.py, library.py (load + normalize library.json), album_log.py (log/<year>.json),
                  album_texts.py (album_texts/...), entities.py (entities/...), images.py, naming.py (slugs, cover file names), run_control.py (skippable phases, keys, progress bar),
                  workers.py (run_parallel: several entries at once, results saved in the main thread), geo.py (distances, map bounds, simplified outlines),
                  console.py, logging_setup.py
      sources/    one module per external source, only "fetch and parse"
                  http.py (shared client: user agent, retries), rate_limit.py (limits per host for all workers, 429/Retry-After pauses),
                  musicbrainz.py, discogs.py, bandcamp.py, wikidata.py, wikidata_places.py (scene of a place), overpass.py (venues, OpenStreetMap), natural_earth.py (country borders), nominatim.py (city outlines, OpenStreetMap), wikipedia.py, lrclib.py, reviews.py,
                  coverart.py, lastfm.py, itunes.py, claude.py (Claude API, only for the AI texts of the export)
      enrich/     uses the sources to fill the logs
                  album.py (one method per step), album_texts.py (Wikipedia, Bandcamp details, lyrics, reviews),
                  album_phase.py (runs all albums, saves regularly),
                  entity_ids.py (which artists/labels, known IDs), entity.py (one method per step), entity_phase.py,
                  topic_ids.py (which genres/styles/countries/cities, keys and country codes), topic.py (one method per step),
                  topic_places.py (scene and venues of a place), topic_area.py (real extent and outline of a place), topic_phase.py,
                  step_status.py (found / not_found / error and when to retry)
      covers/     find, download and store cover art (originals + webp thumbnails)
      export/     what the Quarkus app gets (only reads, never crawls): library.py, album_texts.py, entities.py,
                  topics.py (genres/styles/countries/cities.json), topic_stats.py (numbers from the collection), topic_places.py (map data),
                  world.py (world.json, compact overview for the globe),
                  periods.py (year.json/decade.json), period_texts.py (AI texts per year/decade, prompt + cache)
      website/    builds the HTML pages from library + logs, never touches the network
                  page_plan.py (which pages, which albums), page.py, album_card.py, page_script.js
    tests/        unit tests + snapshot test (fixed data, simulated network)

Rules that keep it readable:

- `website/` only reads data, `enrich/` uses `sources/`, `sources/` knows nothing about logs or config.
- Every enrichment step has the same shape: decide whether it has to run, fetch, write into the log entry.
- All HTTP requests go through `sources/http.py` and `sources/rate_limit.py`, so limits and retries live in one place,
  however many workers run.
- Phases (`*_phase.py`) only loop and save; parallelism is `core/workers.py`, the steps themselves stay in `album.py`,
  `entity.py`, `topic.py`.

### Album texts (Wikipedia, Bandcamp, lyrics, reviews)

After the link steps (Bandcamp, Discogs, MusicBrainz) the album enrichment collects texts. It reuses what the
link steps found and does not search again:

| Step        | Source                                                                 | Needs                         |
|-------------|------------------------------------------------------------------------|-------------------------------|
| `wikipedia` | full articles in every language of `albumTexts.languages` (via Wikidata) | MusicBrainz entry           |
| `bandcamp`  | description, credits, tags, tracks incl. lyrics, Bandcamp ID            | `links.ALBUM_LINK`           |
| `bandcampId` | only the Bandcamp ID (`album_id`/`track_id`) for albums crawled before it existed | `links.ALBUM_LINK`        |
| `lyrics`    | per track: Bandcamp first, then LRCLIB (one request per track, off by default) | tracklist (Discogs or Bandcamp) |
| `reviews`   | review pages linked in MusicBrainz + "Reception" section of Wikipedia  | MusicBrainz entry           |

The texts are large, so they are not stored in the year logs but in one file per album, sharded so no folder gets
too big: `album_texts/<year>/<first letter of cover name or 0-9>/<cover name>.json`.
The log entry only keeps the status per step:

    "texts": {"wikipedia": {"status": "found", "checked": "2026-11-30"}, "lyrics": {"status": "not_found", ...}}

`not_found` is retried after `retryAfterDays` (see below), `error` on the next run, `full: true` refetches every run.
Every text carries `source`, `url` and, where known, `license` / `lang`.

Albums are processed newest first (`"crawlOrder": "addedDate"`; `"pages"` keeps the old page order).

### Artists and labels (entities)

The last phase of `generate_site.py` (or `crawl_entities.py` for targeted runs) collects information for every
`albumArtist` entry and every `publisher` of the albums, newest albums first.

IDs come from what the album enrichment already found, so a name search is the last resort:

1. MusicBrainz artist credit of the album's release group
2. Discogs artist/label ID from the album log (`discogs.raw_data.artists/labels`) -> MusicBrainz URL lookup
3. MusicBrainz release group of the album -> its artist credits
4. MusicBrainz search, but only if exactly one result has exactly this name

| Step          | What                                                                          |
|---------------|-------------------------------------------------------------------------------|
| `musicbrainz` | type, area, life span, genres, aliases, links; Wikidata/Discogs/Bandcamp IDs |
| `discogs`     | profile text, members/groups, sublabels/parent label, images, links          |
| `wikidata`    | founded/dissolved, born/died, image, logo, Wikipedia links (en + de)          |
| `wikipedia`   | full articles in every language of `entities.languages`                       |
| `lastfm`      | bio (en + de), tags, listeners, similar artists (artists only, needs `LAST_FM_API_KEY`) |
| `bandcamp`    | bio, location, image from the Bandcamp page linked in MusicBrainz            |
| `images`      | downloads up to `max_images` images as webp                                   |

Storage, two letter levels so no folder gets too big (a leading "the-" is ignored):

    entities/albumArtist/index.json                       name from library.json -> folder, album count, found steps
    entities/albumArtist/g/ge/germs/entity.json
    entities/albumArtist/g/ge/germs/images/wikipedia-1.webp
    entities/publisher/s/sl/slash/entity.json

`entity.json` holds `ids`, `musicbrainz`, `discogs`, `wikidata`, `lastfm`, `bandcamp`, `albums`, plus the lists
`texts` (`source`, `lang`, `title`, `url`, `summary`, `text`, `license`), `images` (`source`, `url`, `license`, `file`)
and `links`, and `status` per step (same retry rules as the album texts, see `retryAfterDays` below).

    python crawl_entities.py --dry-run --limit 20              # what would run
    python crawl_entities.py --name "Germs" --force           # one artist, everything again
    python crawl_entities.py --type publisher --limit 500
    python crawl_entities.py --step wikipedia --older-than 180 # refresh old Wikipedia texts
    python crawl_entities.py --retry-not-found --no-images
    python crawl_entities.py --type city --step venues         # catch up on cities whose venues failed (status error)

### Genres, styles, countries and cities (topics)

After artists and labels, `generate_site.py` (two phases: "Genres & Styles", then "Länder & Städte", each skippable with [s]) and `crawl_entities.py` collect information
for every genre, style, country and city of the albums. Cities are keyed `"<city>, <country code>"`
(`"Manchester, UK"`), so Manchester UK and Manchester NH stay apart; spellings like "Los Angeles, CA" are merged.

| Step        | What                                                                                          | For          |
|-------------|-----------------------------------------------------------------------------------------------|--------------|
| `wikidata`  | Wikidata item (genres via the MusicBrainz genre list, countries via ISO code, cities via search: exact name or alias with coordinates, the best known place wins (Wikipedia language versions), a place in the albums' country counts double, because the country in library.json is usually the artist's origin and the city where they live or recorded; cities matched by the older logic are re-matched once): description, coordinates, origin year/countries, parent genres, subgenres, region, image | all |
| `wikipedia` | main article en + de, and for places the music history article ("Music of the United Kingdom", "Musik in Manchester") in full | all |
| `scene`     | from Wikidata: best known bands founded there, genres, labels and venues of the place          | country, city |
| `area`      | real extent and outline for maps. Countries: Natural Earth 1:50m borders (downloaded once, ~3 MB, cached in `entities/_cache/` for a year), keyed by ISO code. Cities: OpenStreetMap via Nominatim, by the OSM relation from Wikidata (P402), else a name + country search that only accepts a hit with the same Wikidata ID; without a hit a square with the Wikidata area (P2046). Nominatim gets at most 1 request per second for all workers | country, city |
| `venues`    | concert venues with coordinates, open and closed ones, from OpenStreetMap (Overpass API: `amenity=music_venue`, `nightclub`, `concert_hall`, theatres with a music programme, and the same tags with `disused:`/`was:`/`abandoned:` for closed places) inside the city boundary from the `area` step (else a box of at most ±15 km around the city), merged with the MusicBrainz places of the city's area (closing years, closed venues); hits more than 40 km away are dropped. Overpass gets one query at a time with 2 s between queries for all workers, a 60 s server limit (client gives up after 80 s), one retry on 502/504, a pause on 429 and a 30 min break after 3 failures in a row; then the step is marked `error` and the run continues. Overpass always gets its own descriptive User-Agent (not `USER_AGENT` from `.env`; override with `OVERPASS_USER_AGENT`), because overpass-api.de answers stock and browser User-Agents with 406 and then bans the IP. Only one Overpass query runs at a time across all workers and both servers, each preceded by a look at `/api/status` (waits for a free slot, max 60 s); at most 1,000 queries per day (`OVERPASS_DAILY_LIMIT`, counted across runs in `entities/_cache/overpass_usage.json`). A server that refuses (403/406/connection refused) is not asked again: the block is stored in `entities/_cache/overpass_blocks.json` for later runs (6 h, then 12 h, 24 h, max 48 h), after that a single `/api/status` probe decides; meanwhile the fallback server overpass.private.coffee is used. While all are paused the step is skipped quietly. Cities whose venues still come from the old Wikidata query are fetched again once | city |
| `lastfm`    | tag description (en + de) and reach                                                           | genre, style |
| `discogs`   | link to the Discogs genre/style page and the number of releases (API, needs `DISCOGS_TOKEN`)  | genre, style |
| `images`    | downloads `max_images` image(s) as webp                                                       | all |

Stored like artists in `entities/<genre|style|country|city>/...`, same `status` and `retryAfterDays` rules.
Switch on/off in `config.json -> topics` (also per step). If a name is matched to the wrong Wikidata item, fix it in
`topic_overrides.json` (`{"city": {"Manchester, UK": "Q18125"}, "style": {"Oi": ""}}`, `""` = nothing to search).

    python crawl_entities.py --type city --dry-run
    python crawl_entities.py --type style --name "Post-Punk" --force

### Adding a new source

1. Add `musiccrawler/sources/<name>.py` with functions that call `http.fetch_json()` / `http.fetch()` and return parsed data.
2. If the host has a rate limit, add it to `HOST_MIN_INTERVAL` / `HOST_MAX_PARALLEL` in `sources/rate_limit.py` (the most specific host wins, e.g. `query.wikidata.org` before `wikidata.org`); pass a `RetryPolicy` for temporary errors.
3. Add a step method in `musiccrawler/enrich/album.py` and call it from `AlbumEnricher.enrich()`; add a switch under `urlCrawler` in config.json.
4. Add a test with a saved sample response (see `tests/test_album_enricher.py`).

### Searches that found nothing: retryAfterDays

Every search remembers when it ran and whether it found something, so a new run does not repeat
the searches of the last run:

| What                          | Where it is stored                                              |
|-------------------------------|-----------------------------------------------------------------|
| Bandcamp, Discogs, MusicBrainz | album log entry `status.<source>` = `{"status": "found"/"not_found", "checked": "2026-11-30"}` |
| Cover                         | album log entry `album_art` (`status`, `checked`)              |
| Album texts                   | album log entry `texts.<step>`                                  |
| Artists & labels              | `entity.json` -> `status.<step>`                                |

A search that found nothing is repeated only after `retryAfterDays` days (config.json, default 45).
Errors (timeouts, ...) are retried on the next run. Old entries without a date get today's date on the next run,
so they are not all searched again at once. Per source, `full: true` ignores the threshold;
a single step can override it with its own `retry_after_days`.

    python generate_site.py --retry-after 0      # this run: search again everything that found nothing
    python crawl_entities.py --retry-after 90

### Parallel crawling (workers)

Albums, artists/labels, genres/styles/places and cover downloads run several entries at the same time:
`"workers": 4` in config.json, or `--workers N` for `generate_site.py`, `crawl_entities.py` and `download_covers.py`.
`1` runs one after the other as before. The limits per source still hold for the whole process, however many workers
run (`sources/http.py`):

| Source | Gap between requests | At the same time |
|--------|----------------------|------------------|
| MusicBrainz | 1.2 s | 1 |
| Discogs | 1.1 s, plus a pause when `X-Discogs-Ratelimit-Remaining` gets low | 1 |
| Bandcamp | 1 s | 1 |
| Last.fm | 0.25 s | 4 |
| Wikipedia, Wikidata, Wikimedia, Cover Art Archive | 0.2 s | 4 |

On HTTP 429 (and 503 with `Retry-After`, or from MusicBrainz) the whole host pauses for all workers, as long as the
server asks in `Retry-After` (otherwise 15 s, 30 s, 60 s, ...), and the request is repeated up to 4 times.
Set `USER_AGENT` in `.env` with a contact (e.g. `MusicCrawler/1.0 (you@example.com)`), as MusicBrainz and Wikimedia ask.

Each worker works on a copy of the album's log entry; results are taken over and saved only in the main thread.
After `s`, `q` or `Ctrl+C` no new entry starts; the running ones (at most `workers`) finish and are saved.

### Long runs: skip, quit, resume

Every phase (album enrichment, cover download) shows its progress and can be controlled while it runs:

- `s` skips the rest of the phase (e.g. go straight to rendering): waiting requests are cancelled right away,
  the running entries are saved with what they found so far
- `q` or `Ctrl+C` saves everything and ends the run, a second `Ctrl+C` aborts immediately

Logs are saved regularly during the phase, so the next run continues where the last one stopped.

A run never hangs on a source (`core/cancel.py`, `sources/breaker.py`):
- each entry gets at most 10 minutes of requests (`ENTRY_DEADLINE_SECONDS` in `core/workers.py`), then its remaining steps are marked `error`
- after 3 timeouts/server errors in a row, Wikidata SPARQL is not asked for 30 minutes (`BREAKER_HOSTS`); affected steps are marked `error`
- steps marked `error` run again on the next run

![Console output](konsole.png)

In a terminal the output uses [rich](https://github.com/Textualize/rich): colored log levels, a header per phase and a
progress bar that stays at the bottom with the count, percentage, remaining time, the current entry and the keys
(`s überspringen`, `q beenden`); it changes to "überspringe …", "übersprungen" or "fertig" as the phase goes on.
When the output is not a terminal (file, pipe, cron), rich is not installed, or `NO_COLOR` / `MUSICCRAWLER_PLAIN`
is set, the plain `time  LEVEL  message` lines with a progress line every few seconds are used as before.
When started from a terminal but the output is plain, the first line says why (e.g. rich missing).
A start script that passes the output through can set `MUSICCRAWLER_FANCY=1` (or `FORCE_COLOR=1`) to force colors and bars.

With several workers each worker gets its own line under the bar (what it works on right now), and log lines from a
worker start with its number (`[3] → Discogs: ...`). The plain output shows `· 4 Worker` and the running entries,
and every phase ends with its speed (`fertig in 12:30 min · 85/min, 4 Worker`).

![Parallel console output](konsole-parallel.png)

### Tests

    pip install -r requirements.txt
    python -m pytest

`tests/test_snapshot.py` runs `generate_site.py` with the data in `tests/fixtures/` and a simulated network and
compares every HTML page and log file with the expected output.

## Scripts

### generate_site.py

This reads the imported ***library.json***, crawls for metadata and saves it in ***log/{{releaseYear}}.json***.

Furthermore it saves the found cover artwork first in ***album_covers/org/{{releaseYear}}/{{generatedCoverFilename}}.jpg/png/webp***.
It is save in the original format but in a smaller size (1200px/1200px).

A smaller variant (400px/400px) in the webp format for the actually usage is put at ***export/thumb/{{releaseYear}}/{{generatedCoverFilename}}.webp***.

For the album detail view, `export_cover_hd.py` converts the high-resolution covers (`album_covers/org`, up to 1400px)
to AVIF at ***export/cover-hd/{{releaseYear}}/{{generatedCoverFilename}}.avif*** (`export.cover_hd`: quality 65, all CPU
cores). Existing AVIFs are only rebuilt when the source is newer or with `--force`. On the server they live in
`cover/hd/`, so the frontend loads `/cover/hd/<album key>.avif`.

Then the original json with the additional metadata and the cover file ist used to build the static page.

***Pages***

A Page is rendered for every releaseYear
A Page is rendered for every decade
A Page is rendered for every special page:
- owned records
- some favorite records
- some personal samplers
- my wishlist

***Navigation***

The navigation contains all the rendered pages

***Album Tiles***

For every record render a tile with (linked) metadata

- My ***rating***
- Linked ***wikipedia*** icon
- ***albumArtist*** linked with ARTIST_LINK
- ***title*** of album linked with ALBUM_LINK
- ***label***
- ***country*** / ***city***
- ***genre*** / ***style***
- filter status ***tino*** / ***wire***

***More Featers on page***
- ***search field*** for: artist, album, label, country, city, genre and style
- ***sort by***: rating, artist, added
- ***filter by***: tino, wire
- ***scroll up button*** helps to navigate back up
- ***hide metadata*** when pressing key 'h' for showing pure artwork wall
- ***copy to clipboard*** string {{albumArtis[1] - album}} by clicking on tile


### crawl_entities.py

Collects information about artists and labels, see "Artists and labels (entities)" above.

### export_enriched_library.py

Builds everything the Quarkus app needs as **one SQLite database** (`config.json -> export.database.file`, e.g.
`<Quarkus>/src/main/data/music.db`; with `--out DIR` it goes to `DIR/music.db`, or `--database-out FILE`).
The structure for the app is described in [SQLITE-SCHNITTSTELLE.md](SQLITE-SCHNITTSTELLE.md), the concept in
[KONZEPT-SQLITE.md](KONZEPT-SQLITE.md).

- One table per former JSON file, one row per entry, one column per field (camelCase as in the JSON). Lists and
  objects are stored as JSON text; `columnInfo` lists every column with its kind (`text`, `integer`, `real`,
  `boolean`, `json`). Known columns and their kinds are fixed in `musiccrawler/export/database/schema.py`; a field an
  exporter adds later still gets a column.
- Tables: `album` (library.json + album details, key `<releaseYear>/<cover stem>`), `artist`, `label`, `genre`,
  `style`, `country`, `city`, `periodText` (only the AI texts of year/decade; the summaries are computed by the app),
  `overview` (world.json as a whole), `meta` (`schemaVersion`, `exportedAt`, counts), `columnInfo`.
- Linked by name as in the JSON files (`album.albumArtist` -> `artist.name`, …), no ID links.
- The database is rebuilt from scratch on every export into `music.db.tmp`, checked (integrity, album count, valid
  JSON) and then renamed over the old file. If anything fails, the old file stays.
- **Album details** (tracks, credits, Bandcamp credits, notes, videos, links, Wikipedia, reviews, Bandcamp text,
  type, release country …) are controlled by [`export_fields.json`](../export_fields.json): per attribute `enabled`,
  `source`, optional `pick` (`first`, `richest`, `merge`), `fallback`, `rules` (`fields`, `rename`, `filter`,
  `stripDiscogsNumber`, `maxItems`, `maxChars`, `joinAsText`) and a free `note`. Switched-off attributes keep their
  column (empty). Typos stop the export with a clear message. Code: `musiccrawler/export/fields/` (sources, rules,
  config, album), `musiccrawler/export/database/` (schema, rows, tables, writer, checks).

Size report of a finished database (read only): `python analyze_database.py [music.db] [--top 40] [--albums 30]`
lists size per table, the largest columns, the long texts inside json columns and the largest albums.

Options: `--no-database` (only JSON files as before), `--json` or `export.database.json: true` (database and JSON
files), `--database-out FILE`, `--fields FILE` (instead of `export.database.fields_file`).

With `--json` (or without database) the former JSON files are written to `config.json -> export.resources_dir`
(or `--out DIR`). Files are only written when their content changed.

    library.json                              visible albums (hidden: true removed), enriched as below
    releaseYears.json                         all release years and decades
    albumArtists.json                         one entry per albumArtist (see below)
    publisher.json                            one entry per label (publisher), see below

Album texts and artists/labels do not go into the Quarkus project but into their own folders (relative to the crawler folder):

    export/album-texts/1979/g/germs--gi.json             Wikipedia, Bandcamp, reviews of one album (copied from album_texts/)
    export/entities/albumArtist/index.json               artist name from library.json -> path, album count, image, description, sources
    export/entities/albumArtist/g/ge/germs/entity.json
    export/entities/albumArtist/g/ge/germs/images/wikipedia-1.webp
    export/entities/publisher/...

The folders are set in `config.json -> export.album_texts.out_dir` and `export.entities.out_dir` (or `--texts-out DIR`,
`--entities-out DIR`). Paths in the exported JSON (`urlTexts`, index.json, `image` in albumArtists.json) start with
`url_prefix` (default `album-texts` and `entities`), so the app can serve or read those folders under any path.

Each album in library.json gets:

    {
        ... (original attributes)
        "urlCover": "cover/1979/germs--gi.webp",
        "urlWikipedia": "https://en.wikipedia.org/wiki/GI_(album)",
        "urlArtist": "https://feedingtuberecords.bandcamp.com",
        "urlAlbum": "https://feedingtuberecords.bandcamp.com/track/germs-gi",
        "urlVideo": "https://youtu.be/vGitt-j0Rm8",
        "firstReleaseDate": "1979-10",
        "releaseDate": "1979-10",
        "releaseDateSource": "musicbrainz",
        "urlTexts": "album-texts/1979/g/germs--gi.json",
        "popularity": 93,
        "thumbHash": "XekJNxq4h4iAd3h7d3iIiIh3iAu4R4AE"
    },

`releaseDate` is the most precise date that matches the album's `releaseYear`: MusicBrainz `first-release-date`
or Discogs `released` (a reissue from another year is ignored). Without a matching date it is the `releaseYear`.
It is never later than `firstReleaseDate`: if the chosen date is after the first release, `firstReleaseDate` is used.

`popularity` (0-100) is the album's rank within your library (90 = more popular than 90 % of your albums), from
data already crawled: Discogs have + want and rating votes, MusicBrainz rating votes (all `log10(1 + x)`), a Wikipedia
article (+ languages) and the number of reviews (see `musiccrawler/export/popularity.py` for the weights).
Albums without Discogs and MusicBrainz data get `null`. Discogs numbers are for the specific release, not the master.

`thumbHash` is a [ThumbHash](https://evanw.github.io/thumbhash/) of the cover (Base64, about 25 bytes): the frontend
turns it into a blurred preview right away (`thumbHashToDataURL` from the npm package `thumbhash`) and fades to the
real cover once it has loaded. It is computed from the local cover files (`export/thumb/<year>/<name>.webp`, else
`album_covers/org/...`), so no extra requests. Hashes are cached in `export/thumbhash-cache.json`
(`export.thumb_hash.cache_file`, saved every 500 new hashes) and only recomputed when the cover file changes.
New hashes run as a phase with a progress bar (`s` skips, `q` stops; skipped covers follow in the next export) on all
CPU cores (`export.thumb_hash.workers` or `--thumb-hash-workers N`, 0 = all), about 15 ms per cover and core. Albums without a local cover have
no `thumbHash`. Turn off with `--no-thumb-hash` or `export.thumb_hash.enabled: false`.

`albumArtists.json` has one flat entry per artist, built from `entities/albumArtist/` and the artist's albums:

    {
      "name": "Germs", "discogsId": 257157, "type": "Group", "realname": "", "members": ["Darby Crash", ...], "memberOf": [],
      "country": "US", "area": "Los Angeles", "foundedIn": "Los Angeles",
      "city": {"name": "Los Angeles", "key": "Los Angeles, US", "lat": 34.0522, "lon": -118.2437},
      "founded": "1977", "dissolved": "1980", "born": "", "died": "",
      "genres": [...], "styles": [...], "tags": [...], "aliases": [...],
      "website": "...", "bandcamp": "https://germs.bandcamp.com/",
      "links": [{"portal": "discogs", "url": "..."}, ...],
      "about": [{"portal": "wikipedia", "lang": "en", "title": "...", "url": "...", "text": "...", "license": "..."}, ...],
      "image": "entities/albumArtist/g/ge/germs/images/wikipedia-1.webp", "imageUrl": "...",
      "myRating": 8.5, "myRatedAlbums": 2,
      "communityRating": 7.5, "communityVotes": 406,
      "albums": 3
    }

`discogsId` is the Discogs artist ID: from `discogs_artist_id` in library.json, else from the crawled artist data or any Discogs link of the artist, else from the Discogs data of the artist's
albums (credited artist with the same name); `null` if none was found.
`city` is the most frequent city of the artist's albums (library.json) with its coordinates; `key` is the key in
cities.json (for the link), `lat`/`lon` are `null` while the city is not crawled yet, `city` is `null` without any city.
`myRating` is the average of your own album ratings (1-10, albums without a rating don't count).
`communityRating` is the community average on the same 1-10 scale, weighted by votes, from the Discogs and
MusicBrainz ratings of the artist's albums (album logs) and the MusicBrainz rating of the artist
(each source's 0-5 scale is converted). Styles and the
library genres come from the albums, everything else from the crawled sources. Artists without crawled data
are still listed. Switch off with `--no-album-artists` or `export.album_artists.enabled`.

`publisher.json` works the same way for labels (from `entities/publisher/` and the label's albums):

    {
      "name": "Slash", "discogsId": 10418, "type": "Original Production", "disambiguation": "",
      "description": {"en": "American record label"}, "labelCode": "LC 00123",
      "country": "US", "area": "Los Angeles", "founded": "1978", "dissolved": "2000",
      "city": {"name": "Los Angeles", "key": "Los Angeles, US", "lat": 34.0522, "lon": -118.2437},
      "parentLabel": "Warner Bros. Records", "sublabels": ["Ruby Records"],
      "genres": ["punk"], "styles": ["Punk"], "aliases": ["Slash Records"],
      "website": "", "bandcamp": "", "links": [...], "about": [...], "image": "entities/publisher/...", "imageUrl": "...",
      "firstYear": "1979", "lastYear": "1981",
      "myRating": 8.0, "myRatedAlbums": 2, "communityRating": 8.0, "communityVotes": 50
    }

`firstYear`/`lastYear` span your albums on the label. `city` as for artists: the most frequent city of the label's albums. `discogsId` comes from the crawled label data, any Discogs
label link, or else the labels in the Discogs data of the albums. Switch off with `--no-publishers` or `export.publishers.enabled`.

`genres.json`, `styles.json`, `countries.json` and `cities.json` (Quarkus folder, switch off with `--no-topics` or
`export.topics.enabled`) have one entry per value, sorted by album count. From the own collection:
`albums`, `artists`, `firstYear`, `lastYear`, `decades`, `myRating`, `popularity` (average), `topArtists`, `topLabels`,
weighted `genres`/`styles`/`countries`/`cities` (`{"name": "Post-Punk", "albums": 42, "share": 0.31}`) and
`typicalStyles` (styles at least 1.5 times as frequent as in the whole collection, `lift`). Cities in these lists
have `name`, `key`, `country`, `lat`, `lon`. List lengths per type under `export.topics.limits` (`max_styles`,
`max_typical_styles`, `max_artists`, `max_labels`, `max_countries`, `max_cities`, `0` = all); genres get longer lists
by default (100 styles, 25 typical styles, 50 artists, 50 labels, all countries and cities), the others 15 styles and 10
of the rest. From outside:
`description` (en/de), `about` (texts, for places the music history first, `musicHistory: true`), `links`, `image`;
genre/style also `origin`, `parentGenres`, `subgenres`, `lastfmReach`, `discogsReleases`; country `code` (as in
library.json, e.g. "UK"), `iso` ("GB"), `flag`, `name`, `lat`/`lon`, `scene`; city `name`, `key`, `country`, `region`,
`lat`/`lon`, `scene` (`artists`, `genres`, `labels`, `venues`).

Prepared for maps: every city reference (`country.cities`, `genre.cities`, ...) has `name`, `key` (= `key` in
cities.json, for the link), `lat`, `lon`, `albums` and `share`. `country.cities` lists all cities of the country and
`country.bounds` is the map section (`[[south, west], [north, east]]`, e.g. Leaflet `fitBounds`): the country's core
area from Natural Earth (Germany `[[47.28, 5.86], [55.06, 15.02]]`; far away parts like French Guiana or Alaska are left
out). `country.outline` is the full outline as a simplified GeoJSON `MultiPolygon` (`[lon, lat]`, e.g. Leaflet
`L.geoJSON`) to colour the country, about 2-8 KB per country.
A city has `countryIso`, `share` (part of the whole collection, for the world map), `venues` (`name`, `lat`, `lon`,
`opened`, `closed`, `historic`, `type`, `osm` (OSM element, e.g. `N123`, `W45`), `wikidata`, `musicbrainz`; best known first, at most 150 per city, all of them stay in `entities/city/.../entity.json`), `bounds` (the city's extent from OpenStreetMap,
widened to include its venues) and `outline` (city boundary from OpenStreetMap, or `null`).
`boundsSource` says where `bounds` comes from: `naturalEarth`, `openStreetMap`, `wikidataArea` or `collection`
(no data from the `area` step yet: as before, around the cities of the country, or ±0.02° around city and venues).

`world.json` (Quarkus folder, switch off with `--no-world` or `export.world.enabled`) is the compact overview for the
world view / globe, written without indentation because the endpoint delivers it in one piece (about 125 bytes per city,
so 2000 cities are roughly 250 KB, 40-50 KB gzipped). No texts, images, outlines or venues; the keys link to the other files:

    {
      "totals":    {"albums": 2140, "artists": 1310, "labels": 640, "countries": 38, "cities": 210,
                    "firstYear": "1956", "lastYear": "2026", "myRating": 7.9, "popularity": 50, "decades": {"1970s": 120}},
      "countries": [{"code": "UK", "iso": "GB", "name": {"en": "United Kingdom"}, "lat": 54.0, "lon": -2.0,
                     "bounds": [[50.0, -8.2], [58.6, 1.8]], "albums": 512, "share": 0.239, "artists": 300, "cities": 25}],
      "cities":    [{"key": "Manchester, UK", "name": "Manchester", "country": "UK", "lat": 53.48, "lon": -2.24, "albums": 61, "share": 0.0285}],
      "genres":    [{"name": "Rock", "albums": 900, "share": 0.42}],
      "styles":    [...], "labels": [...], "artists": [...]
    }

`share` is always the part of the whole collection. All countries and genres are included; cities (only those with
coordinates, sorted by album count), styles, labels and artists are limited by `export.world.max_cities` (default 2000),
`max_styles` (50), `max_labels` (25) and `max_artists` (25); `0` means all. `--max-cities N` overrides the city limit.

`year.json` and `decade.json` (Quarkus folder, switch off with `--no-periods` or `export.periods.enabled`) hold one
summary per release year / decade of the collection, sorted ascending, written without indentation:

    [{"year": 1979, "decade": 1970,
      "totals":   {"albums": 34, "share": 0.016, "artists": 31, "labels": 25, "countries": 6, "cities": 14,
                   "myRating": 8.1, "popularity": 58},
      "genres":   [{"name": "Rock", "albums": 30, "share": 0.882}], "styles": [...], "typicalStyles": [{"name": "Post-Punk", "albums": 9, "lift": 3.2}],
      "countries": [{"code": "UK", "albums": 15, "share": 0.441}], "cities": [{"key": "Manchester, UK", "name": "Manchester", "country": "UK", "albums": 4, "share": 0.118}],
      "labels": [...], "artists": [...],
      "highlights": [{"albumArtists": ["Joy Division"], "title": "Unknown Pleasures", "releaseYear": 1979, "myRating": 10, "popularity": 92}],
      "text": {"de": "1979 ..."}, "textSource": {"type": "ai", "model": "claude-opus-5-5", "generatedAt": "2026-12-02"}}]

A decade also has `totals.firstYear`/`lastYear` and `years` (`year`, `albums`, `share` of the decade). `share` in
`totals` is the part of the whole collection, in the lists the part of the year/decade. `highlights` are the albums with
the best own rating and popularity. Limits for years: `export.periods.max_styles` (15), `max_typical_styles` (8),
`max_labels`, `max_artists`, `max_highlights` (10 each), `max_countries`, `max_cities` (0, all). Decades have longer lists under
`export.periods.decade` (defaults: 50 styles, 20 typical styles, 25 countries, 30 cities, 30 labels, 30 artists,
10 highlights). `0` means all.

`text` is written by an AI model (Claude API), not crawled: what the year or decade means in music history, with
references to your favourite albums of the period (best own rating; 25 per year, 40 per decade). The model sees only this excerpt, so it is told never to claim something is missing from the collection. Set `ANTHROPIC_API_KEY` in `.env` (the variable name is
`export.periods.texts.api_key_env`). The API is called directly over HTTP (`sources/claude.py`), no extra package needed. Settings in `export.periods.texts`: `model`
(default `claude-opus-5-5`), `effort`, `languages` (`["de"]`, add `"en"` for English), `min_albums` (3, fewer albums get
no text), `max_per_run` (0 = all). Texts are cached in the crawler folder (`cache_dir`, default `export/period-texts`,
one file per period and language). A cached text is never written again on its own (every text costs money), not even
when the data behind it, the model or the lists in year.json/decade.json change; only missing texts are requested.
The export log says how many cached texts are based on older data. To write texts again on purpose:
`--refresh-period-texts` (all) or `--refresh-period-texts 1979 1980s` (single years / decades). To touch up cached texts for free (no API calls), `python clean_period_texts.py` shows and
`--apply` writes: sentences claiming something is missing from the collection are removed, "Nebenweg" becomes "Sonderweg".
To have single texts reworked by Opus (costs money, a few cents per text), `python revise_period_texts.py` lets you pick
the texts, shows the estimated cost and asks before calling the API; the old text stays in the cache file under `previousTexts`. Without a key, or when the
API fails, the cached texts are used and the export goes on. Requests run one after another, 429 pauses the host
(Retry-After), 5xx is retried with backoff; a lasting rate limit or 3 errors in a row stop new texts for this run. While new texts are written, a progress bar shows the phase like in the crawler: `s` skips the remaining texts
(the text being written is finished first, cached texts stay in the files), `q` ends it as well. `--no-period-texts` uses the cache only, `--max-period-texts N`
limits new texts.

A filter page for an artist or label looks up the value in `entities/<attribute>/index.json` and loads the file in `path`.
Only artists and labels of exported albums are exported; internal fields (`status`) are left out, downloaded images
get a `src` path.

Options (config.json -> export, or on the command line):

    python export_enriched_library.py --no-texts --no-entities   # only library.json + releaseYears.json, like before
    python export_enriched_library.py --entity-texts summary     # artists/labels with summaries only (full | summary | none)
    python export_enriched_library.py --no-images

This script uses the same implementation for normalizing cover file names as the rest of the project.

