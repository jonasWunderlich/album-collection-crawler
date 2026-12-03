import json

from musiccrawler.core import album_texts
from musiccrawler.core.entities import EntityStore
from musiccrawler.core.library import normalize_album
from musiccrawler.export.album_texts import export_album_texts
from musiccrawler.export.entities import export_entities
from musiccrawler.export.library import enrich_library, visible_albums, years_and_decades

LIBRARY = [
    {"albumArtist": ["Germs"], "publisher": ["Slash"], "title": "(GI)", "releaseYear": "1979", "video": "https://youtu.be/x"},
    {"albumArtist": ["Hidden Band"], "publisher": ["Secret"], "title": "Gone", "releaseYear": "1981", "hidden": True},
]


def test_library_export_keeps_old_fields():
    albums = visible_albums([dict(a) for a in LIBRARY])
    log = {"germs___gi": {"wikipedia": "https://en.wikipedia.org/wiki/GI", "links": {"ALBUM_LINK": "not_found", "ARTIST_LINK": "https://a.bandcamp.com"},
                          "musicbrainz": {"first-release-date": "1979-10"}}}
    counts = enrich_library(albums, log, "cover")
    assert counts == {"covers": 1, "enriched": 1}
    assert albums[0]["urlCover"] == "cover/1979/germs--gi.webp"
    assert albums[0]["urlWikipedia"] == "https://en.wikipedia.org/wiki/GI" and "urlAlbum" not in albums[0]
    assert albums[0]["urlVideo"] == "https://youtu.be/x" and albums[0]["firstReleaseDate"] == "1979-10"
    assert years_and_decades(albums) == {"releaseYears": [1979], "decades": [1970]}
    assert (albums[0]["releaseDate"], albums[0]["releaseDateSource"]) == ("1979-10", "musicbrainz")


def test_release_date_prefers_precise_matching_year():
    from musiccrawler.export.library import release_date

    album = {"releaseYear": "1979"}
    discogs = lambda released: {"discogs": {"raw_data": {"released": released}}}  # noqa: E731
    mb = {"musicbrainz": {"first-release-date": "1979-10"}}
    assert release_date(album, {**mb, **discogs("1979-10-23")}) == {"releaseDate": "1979-10-23", "releaseDateSource": "discogs"}
    assert release_date(album, {**mb, **discogs("1979-00-00")}) == {"releaseDate": "1979-10", "releaseDateSource": "musicbrainz"}
    assert release_date(album, {**mb, **discogs("2012-05-01")}) == {"releaseDate": "1979-10", "releaseDateSource": "musicbrainz"}  # Reissue
    assert release_date(album, {}) == {"releaseDate": "1979", "releaseDateSource": "releaseYear"}
    assert release_date({"releaseYear": ""}, {}) == {}
    # nie später als die Erstveröffentlichung
    early = {"musicbrainz": {"first-release-date": "1979-03"}}
    assert release_date(album, {**early, **discogs("1979-10-23")}) == {"releaseDate": "1979-03", "releaseDateSource": "musicbrainz"}
    older = {"musicbrainz": {"first-release-date": "1978-12-01"}}
    assert release_date(album, {**older, **discogs("1979-02-02")}) == {"releaseDate": "1978-12-01", "releaseDateSource": "musicbrainz"}
    assert release_date(album, older) == {"releaseDate": "1978-12-01", "releaseDateSource": "musicbrainz"}
    assert release_date({"releaseYear": "1979", "firstReleaseDate": "1979-10"}, discogs("1979-10-23"))["releaseDate"] == "1979-10-23"


def test_album_texts_are_copied_and_linked(tmp_path):
    source = tmp_path / "album_texts"
    album_texts.save_texts(normalize_album(LIBRARY[0]), {"wikipedia": []}, source)
    albums = visible_albums([dict(a) for a in LIBRARY])

    assert export_album_texts(albums, tmp_path / "out" / "album-texts", "album-texts", source) == {"albums": 1, "copied": 1}
    assert albums[0]["urlTexts"] == "album-texts/1979/g/germs--gi.json"
    assert (tmp_path / "out" / "album-texts" / "1979" / "g" / "germs--gi.json").exists()
    assert export_album_texts(albums, tmp_path / "out" / "album-texts", "album-texts", source)["copied"] == 0  # unverändert


def test_entities_export_only_visible_without_status(tmp_path):
    store = EntityStore(tmp_path / "entities")
    image_dir = store.image_dir("albumArtist", "Germs")
    image_dir.mkdir(parents=True)
    (image_dir / "wikipedia-1.webp").write_bytes(b"webp")
    store.save("albumArtist", "Germs", {
        "name": "Germs", "album_count": 1, "status": {"wikipedia": {"status": "found"}},
        "wikidata": {"description": {"en": "American punk rock band"}},
        "texts": [{"source": "wikipedia", "lang": "en", "summary": "Short.", "text": "Short.\n\nLong."}],
        "images": [{"source": "wikipedia", "url": "https://x/1.jpg", "file": "images/wikipedia-1.webp"},
                   {"source": "discogs", "url": "https://x/2.jpg"}],
    })
    store.save("albumArtist", "Hidden Band", {"name": "Hidden Band"})
    store.save_index()

    out = tmp_path / "out"
    counts = export_entities(visible_albums(LIBRARY), out, "entities", types=["albumArtist"], text_mode="summary", store=EntityStore(tmp_path / "entities"))
    assert counts == {"entities": 1, "written": 1, "images": 1}

    index = json.loads((out / "albumArtist" / "index.json").read_text())
    assert index == {"Germs": {
        "path": "albumArtist/g/ge/germs/entity.json", "albums": 1,
        "image": "entities/albumArtist/g/ge/germs/images/wikipedia-1.webp",
        "description": {"en": "American punk rock band"}, "sources": ["wikipedia"]}}
    entity = json.loads((out / "albumArtist" / "g" / "ge" / "germs" / "entity.json").read_text())
    assert "status" not in entity
    assert entity["texts"] == [{"source": "wikipedia", "lang": "en", "text": "Short."}]
    assert entity["images"][0]["src"] == "entities/albumArtist/g/ge/germs/images/wikipedia-1.webp"
    assert (out / "albumArtist" / "g" / "ge" / "germs" / "images" / "wikipedia-1.webp").read_bytes() == b"webp"


def test_album_artists_json(tmp_path):
    from musiccrawler.export.album_artists import build_album_artists, community_ratings, portal_name

    assert portal_name("https://en.wikipedia.org/wiki/Germs") == "wikipedia"
    assert portal_name("https://germs.bandcamp.com/") == "bandcamp"
    assert portal_name("https://www.last.fm/music/Germs") == "lastfm"

    store = EntityStore(tmp_path)
    store.save("albumArtist", "Germs", {
        "ids": {"musicbrainz": "mb1", "wikidata": "Q1", "bandcamp": "https://germs.bandcamp.com/"},
        "musicbrainz": {"type": "Group", "country": "US", "area": "Los Angeles", "begin_area": "Los Angeles",
                        "life_span": {"begin": "1977", "end": "1980"}, "genres": ["punk"], "tags": ["hardcore"], "aliases": ["The Germs"],
                        "rating": {"value": 5, "votes-count": 2}},
        "discogs": [{"url": "https://www.discogs.com/artist/257157", "members": [{"name": "Darby Crash"}], "aliases": [], "namevariations": ["Germs"]}],
        "wikidata": {"wikipedia": {"en": "https://en.wikipedia.org/wiki/Germs_(band)"}, "description": {"en": "punk band"}},
        "lastfm": {"tags": ["punk", "la punk"]},
        "links": [{"source": "musicbrainz", "type": "official homepage", "url": "http://germs.example"}],
        "texts": [{"source": "wikipedia", "lang": "en", "title": "Germs", "url": "u", "text": "LA punk band.", "license": "CC BY-SA 4.0"}],
        "images": [{"source": "wikipedia", "url": "https://img/1.jpg", "file": "images/wikipedia-1.webp"}],
    })
    store.save("city", "Los Angeles, US", {"wikidata": {"lat": 34.0522, "lon": -118.2437}})
    store.save_index()
    albums = [
        {"albumArtist": ["Germs"], "title": "(GI)", "rating": "9", "genre": ["Rock"], "style": ["Punk"], "country": "US", "city": "Los Angeles, CA"},
        {"albumArtist": ["Germs", "Darby Crash"], "title": "Live", "rating": "8", "style": ["Hardcore"]},
        {"albumArtist": ["Germs"], "title": "Demo", "rating": "?"},
    ]
    logs = {
        "germs___gi": {"discogs": {"raw_data": {"community": {"rating": {"average": 4.0, "count": 300}}}},
                       "musicbrainz": {"rating": {"value": 3.0, "votes-count": 4}}},
        "germsdarbycrash___live": {"discogs": {"raw_data": {"community": {"rating": {"average": 3.0, "count": 100}},
                                                            "artists": [{"name": "Germs", "id": 1}, {"name": "Darby Crash (2)", "id": 42}]}}},
    }
    artists = build_album_artists(albums, EntityStore(tmp_path), image_prefix="entities", crawl_lookup=logs)

    assert [a["name"] for a in artists] == ["Darby Crash", "Germs"]
    darby, germs = artists
    assert darby["discogsId"] == 42 and germs["discogsId"] == 257157

    assert darby["myRating"] == 8.0 and darby["links"] == [] and darby["about"] == []
    assert darby["communityRating"] == 6.0 and darby["communityVotes"] == 100 and "communityRatings" not in darby
    assert germs["myRating"] == 8.5 and germs["myRatedAlbums"] == 2 and germs["albums"] == 3
    entries = [logs["germs___gi"], logs["germsdarbycrash___live"], {}]
    assert community_ratings(entries, EntityStore(tmp_path).load("albumArtist", "Germs")) == {
        "discogs": {"average": 3.75, "votes": 400, "albums": 2},
        "musicbrainz": {"average": 3.0, "votes": 4, "albums": 1},
        "musicbrainzArtist": {"average": 5.0, "votes": 2},
    }
    # (3.75*400 + 3*4 + 5*2) / 406 = 3.749 -> 7.5 auf der 10er-Skala
    assert germs["communityRating"] == 7.5 and germs["communityVotes"] == 406
    assert (germs["type"], germs["founded"], germs["dissolved"], germs["born"]) == ("Group", "1977", "1980", "")
    assert (germs["country"], germs["area"], germs["foundedIn"]) == ("US", "Los Angeles", "Los Angeles")
    assert germs["city"] == {"name": "Los Angeles", "key": "Los Angeles, US", "country": "US", "lat": 34.0522, "lon": -118.2437}
    assert darby["city"] is None  # keine Stadt bei seinen Alben
    assert germs["members"] == ["Darby Crash"] and germs["aliases"] == ["The Germs", "Germs"]
    assert germs["genres"] == ["Rock"] and "punk" in germs["tags"] and germs["styles"] == ["Punk", "Hardcore"]
    assert germs["tags"] == ["hardcore", "punk", "la punk"]
    assert germs["website"] == "http://germs.example" and germs["bandcamp"] == "https://germs.bandcamp.com/"
    assert [link["portal"] for link in germs["links"]] == ["musicbrainz", "discogs", "wikidata", "wikipedia", "bandcamp", "website"]
    assert germs["about"][0]["portal"] == "wikipedia" and germs["about"][0]["text"] == "LA punk band."
    assert germs["image"] == "entities/albumArtist/g/ge/germs/images/wikipedia-1.webp"


def test_discogs_id_sources():
    from musiccrawler.export.album_artists import discogs_id

    assert discogs_id("Germs", {}, [], [{"albumArtist": ["Germs"], "discogs_artist_id": "257157"}]) == 257157
    # zwei Künstler, zwei IDs: Zuordnung nach Position; eine ID für zwei Künstler ist mehrdeutig
    assert discogs_id("Arca", {}, [], [{"albumArtist": ["Björk", "Arca"], "discogs_artist_id": "1, 2"}]) == 2
    assert discogs_id("Arca", {}, [], [{"albumArtist": ["Björk", "Arca"], "discogs_artist_id": "1"}]) is None
    links = {"links": [{"type": "discogs", "url": "https://www.discogs.com/de/artist/99-Germs"}]}
    assert discogs_id("Germs", links, []) == 99
    assert discogs_id("Germs", {}, []) is None


def test_publishers(tmp_path):
    from musiccrawler.export.publishers import build_publishers

    store = EntityStore(tmp_path)
    store.save("publisher", "Slash", {
        "ids": {"musicbrainz": "mb2"},
        "musicbrainz": {"type": "Original Production", "country": "US", "area": "Los Angeles", "label_code": 123,
                        "life_span": {"begin": "1978", "end": "2000"}, "genres": ["punk"]},
        "discogs": [{"url": "https://www.discogs.com/label/10418-Slash", "parent_label": "Warner Bros. Records",
                     "sublabels": ["Ruby Records"], "aliases": [], "namevariations": ["Slash Records"]}],
        "images": [{"source": "discogs", "url": "https://img/logo.jpg", "file": "images/discogs-1.webp"}],
    })
    store.save("city", "Los Angeles, US", {"wikidata": {"lat": 34.0522, "lon": -118.2437}})
    store.save_index()
    albums = [
        {"albumArtist": ["Germs"], "title": "(GI)", "publisher": ["Slash"], "releaseYear": "1979", "rating": "9", "style": ["Punk"], "country": "US", "city": "Los Angeles"},
        {"albumArtist": ["X"], "title": "Wild Gift", "publisher": ["Slash", "Ruby Records"], "releaseYear": "1981", "rating": "7"},
    ]
    logs = {"x___wildgift": {"discogs": {"raw_data": {"community": {"rating": {"average": 4.0, "count": 50}},
                                                      "labels": [{"name": "Ruby Records (2)", "id": 77}]}}}}
    ruby, slash = build_publishers(albums, EntityStore(tmp_path), image_prefix="entities", crawl_lookup=logs)

    assert ruby["name"] == "Ruby Records" and ruby["discogsId"] == 77 and ruby["firstYear"] == ruby["lastYear"] == "1981"
    assert ruby["communityRating"] == 8.0 and ruby["communityVotes"] == 50 and ruby["myRating"] == 7.0
    assert slash["discogsId"] == 10418 and slash["labelCode"] == "LC 00123" and slash["type"] == "Original Production"
    assert (slash["founded"], slash["dissolved"], slash["firstYear"], slash["lastYear"]) == ("1978", "2000", "1979", "1981")
    assert slash["parentLabel"] == "Warner Bros. Records" and slash["sublabels"] == ["Ruby Records"]
    assert slash["genres"] == [] and slash["tags"] == [] and slash["styles"] == ["Punk"] and slash["aliases"] == ["Slash Records"]
    assert slash["myRating"] == 8.0 and slash["myRatedAlbums"] == 2
    assert slash["image"] == "entities/publisher/" + EntityStore(tmp_path).index("publisher")["Slash"]["path"] + "/images/discogs-1.webp"
    assert "artists" not in slash and "albums" not in slash
    assert slash["city"] == {"name": "Los Angeles", "key": "Los Angeles, US", "country": "US", "lat": 34.0522, "lon": -118.2437} and ruby["city"] is None


def test_popularity():
    from musiccrawler.export.popularity import add_popularity, percentiles, raw_score

    big = {"discogs": {"raw_data": {"community": {"have": 40000, "want": 9999, "rating": {"count": 2000}}}},
           "musicbrainz": {"rating": {"votes-count": 12}}, "wikipedia": "https://en.wikipedia.org/wiki/X"}
    small = {"discogs": {"raw_data": {"community": {"have": 10, "want": 2}}}}
    only_mb = {"musicbrainz": {"rating": {"votes-count": 0}}}
    assert raw_score({}, {}) is None and raw_score({"discogs": {"not_found": True}}, {}) is None
    assert raw_score(only_mb, {}) == 0
    assert raw_score(big, {"wikipedia": [{}, {}], "reviews": [{}]}) > raw_score(big, {}) > raw_score(small, {})

    assert percentiles([3.0, None, 1.0, 2.0, 2.0]) == [100, None, 0, 33, 33]
    assert percentiles([None]) == [None] and percentiles([5.0]) == [100]

    albums = [{"albumArtist": ["A"], "title": "Big"}, {"albumArtist": ["B"], "title": "Small"}, {"albumArtist": ["C"], "title": "None"}]
    logs = {"a___big": big, "b___small": small}
    assert add_popularity(albums, logs, texts_loader=lambda item: {}) == 2
    assert [a["popularity"] for a in albums] == [100, 0, None]


def test_links_skip_invalid_urls(caplog):
    """Kaputte URLs (z. B. '[' im Host) dürfen den Export nicht abbrechen."""
    from musiccrawler.export.album_artists import _links, portal_name

    broken = "http://[label.example/"
    assert portal_name(broken) == ""
    data = {"links": [
        {"source": "musicbrainz", "type": "official homepage", "url": broken},
        {"source": "discogs", "type": "discogs", "url": "https://www.discogs.com/label/123"},
    ]}
    with caplog.at_level("WARNING"):
        links = _links(data)
    assert links == [{"portal": "discogs", "url": "https://www.discogs.com/label/123"}]
    assert "Ungültige URL" in caplog.text
