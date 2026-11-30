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
    assert albums[0]["urlVideo"] == "https://youtu.be/x" and albums[0]["first_release_date"] == "1979-10"
    assert years_and_decades(albums) == {"releaseYears": [1979], "decades": [1970]}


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
