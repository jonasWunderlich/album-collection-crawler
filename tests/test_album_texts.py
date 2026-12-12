import datetime
import json

import pytest

from musiccrawler.core import album_texts as store
from musiccrawler.core.library import normalize_album
from musiccrawler.enrich import album_texts as module
from musiccrawler.enrich.album_texts import AlbumTextEnricher, AlbumTextSettings


@pytest.fixture
def album():
    return normalize_album({"albumArtist": ["Germs"], "title": "(GI)", "releaseYear": "1979"})


@pytest.fixture
def entry():
    return {
        "links": {"ALBUM_LINK": "https://example.bandcamp.com/album/gi"},
        "wikipedia": "https://en.wikipedia.org/wiki/GI_(album)",
        "musicbrainz": {"relations": [
            {"type": "wikidata", "url": {"resource": "https://www.wikidata.org/wiki/Q1"}},
            {"type": "review", "url": {"resource": "https://pitchfork.com/r"}},
            {"type": "lyrics", "url": {"resource": "https://genius.com/albums/germs/gi"}},
        ]},
        "discogs": {"raw_data": {"tracklist": [
            {"position": "A1", "type_": "track", "title": "What We Do Is Secret", "duration": "0:41"},
            {"position": "A2", "type_": "track", "title": "Communist Eyes", "duration": "2:21"},
            {"position": "", "type_": "heading", "title": "Side B"},
        ]}},
    }


@pytest.fixture
def sources(monkeypatch, tmp_path):
    monkeypatch.setattr(store, "DEFAULT_TEXTS_DIR", tmp_path)
    monkeypatch.setattr(module, "load_texts", lambda a: store.load_texts(a, tmp_path))
    monkeypatch.setattr(module, "save_texts", lambda a, t: store.save_texts(a, t, tmp_path))
    calls = []
    monkeypatch.setattr(module.wikidata, "wikipedia_urls", lambda url, langs: calls.append("wikidata") or {"en": "https://en.wikipedia.org/wiki/GI_(album)", "de": "https://de.wikipedia.org/wiki/GI"})
    monkeypatch.setattr(module.wikipedia, "fetch_article", lambda lang, title: calls.append(f"wiki-{lang}") or {
        "lang": lang, "title": title, "url": f"https://{lang}.wikipedia.org/wiki/x", "summary": "S", "license": "CC BY-SA 4.0",
        "text": "S\n\n== Critical reception ==\nLoved by critics." if lang == "en" else "S"})
    monkeypatch.setattr(module.bandcamp, "fetch_album_details", lambda link: calls.append("bandcamp") or {
        "about": "About", "credits": "", "album_id": 2497221679, "tracks": [{"position": 1, "title": "What We Do Is Secret", "duration": 41, "lyrics": "secret"}]})
    monkeypatch.setattr(module.bandcamp, "fetch_item_ids", lambda link: calls.append("bandcamp-id") or {})
    monkeypatch.setattr(module.lrclib, "fetch_lyrics", lambda artist, track, album, duration: calls.append(("lrclib", artist, track, duration)) or None)
    monkeypatch.setattr(module.reviews, "fetch_review", lambda url: calls.append("review") or {"source": "pitchfork.com", "url": url, "text": "Great"})
    return calls, tmp_path


def test_all_steps_write_texts_file_and_status(album, entry, sources):
    calls, base = sources
    assert AlbumTextEnricher(AlbumTextSettings.from_config({})).enrich(album, entry)

    assert calls == ["wikidata", "wiki-en", "wiki-de", "bandcamp", ("lrclib", "Germs", "Communist Eyes", 141), "review"]
    assert {name: s["status"] for name, s in entry["texts"].items()} == {
        "wikipedia": "found", "bandcamp": "found", "bandcampId": "found", "lyrics": "found", "reviews": "found"}

    texts = json.loads((base / "1979" / "g" / "germs--gi.json").read_text())
    assert texts["album"] == "Germs - (GI)"
    assert texts["bandcamp"]["album_id"] == 2497221679
    assert [a["lang"] for a in texts["wikipedia"]] == ["en", "de"]
    assert texts["lyrics"]["tracks"][0]["source"] == "Bandcamp"
    assert texts["lyrics"]["links"] == ["https://genius.com/albums/germs/gi"]
    assert [r["source"] for r in texts["reviews"]] == ["pitchfork.com", "en.wikipedia.org"]


def test_found_steps_are_not_repeated(album, entry, sources):
    calls, _ = sources
    enricher = AlbumTextEnricher(AlbumTextSettings.from_config({}))
    enricher.enrich(album, entry)
    calls.clear()
    assert not enricher.enrich(album, entry)
    assert calls == []


def test_not_found_is_retried_after_waiting(album, entry, sources):
    calls, _ = sources
    old = (datetime.date.today() - datetime.timedelta(days=46)).isoformat()
    recent = datetime.date.today().isoformat()
    entry["texts"] = {
        "wikipedia": {"status": "not_found", "checked": old},
        "bandcamp": {"status": "not_found", "checked": recent},
        "lyrics": {"status": "found", "checked": recent},
        "reviews": {"status": "error", "checked": recent},
    }
    AlbumTextEnricher(AlbumTextSettings.from_config({})).enrich(album, entry)
    assert "bandcamp" not in calls and "wikidata" in calls and "review" in calls


def test_step_without_basis_is_skipped(album, sources):
    calls, _ = sources
    entry = {"links": {"ALBUM_LINK": "not_found"}}
    cfg = {"albumTexts": {"wikipedia": {"enabled": False}, "lyrics": {"enabled": False}, "reviews": {"enabled": False}}}
    assert not AlbumTextEnricher(AlbumTextSettings.from_config(cfg)).enrich(album, entry)
    assert "texts" not in entry and calls == []


def test_errors_are_recorded(album, entry, sources, monkeypatch):
    def boom(link):
        raise OSError("offline")
    monkeypatch.setattr(module.bandcamp, "fetch_album_details", boom)
    cfg = {"albumTexts": {"wikipedia": {"enabled": False}, "lyrics": {"enabled": False}, "reviews": {"enabled": False}}}
    AlbumTextEnricher(AlbumTextSettings.from_config(cfg)).enrich(album, entry)
    assert entry["texts"]["bandcamp"]["status"] == "error"


def test_texts_path_is_sharded():
    album = normalize_album({"albumArtist": ["!!!"], "title": "Louden Up Now", "releaseYear": "2004"})
    path = store.texts_path(album)
    assert path.parts[-3:-1] == ("2004", "c") or path.parts[-3:-1] == ("2004", "0-9")


def test_http_404_counts_as_not_found(album, entry, sources, monkeypatch):
    import urllib.error

    def gone(link):
        raise urllib.error.HTTPError(link, 404, "Not Found", {}, None)
    monkeypatch.setattr(module.bandcamp, "fetch_album_details", gone)
    cfg = {"albumTexts": {"wikipedia": {"enabled": False}, "lyrics": {"enabled": False}, "reviews": {"enabled": False}}}
    AlbumTextEnricher(AlbumTextSettings.from_config(cfg)).enrich(album, entry)
    assert entry["texts"]["bandcamp"]["status"] == "not_found"


ONLY_BANDCAMP_ID = {"albumTexts": {s: {"enabled": False} for s in ("wikipedia", "bandcamp", "lyrics", "reviews")}}


def test_bandcamp_id_is_backfilled_without_touching_texts(album, entry, sources, monkeypatch):
    calls, base = sources
    old = {"about": "Altes About", "credits": "C", "tracks": []}
    store.save_texts(album, {"bandcamp": old, "wikipedia": [{"lang": "en", "text": "W"}]}, base)
    entry["texts"] = {"bandcamp": {"status": "found", "checked": "2026-12-01"}}
    monkeypatch.setattr(module.bandcamp, "fetch_item_ids", lambda link: calls.append("ids") or {"track_id": 42})

    assert AlbumTextEnricher(AlbumTextSettings.from_config(ONLY_BANDCAMP_ID)).enrich(album, entry)
    texts = json.loads((base / "1979" / "g" / "germs--gi.json").read_text())
    assert calls == ["ids"]
    assert texts["bandcamp"] == {**old, "track_id": 42}
    assert texts["wikipedia"] == [{"lang": "en", "text": "W"}]
    assert entry["texts"]["bandcampId"]["status"] == "found"


def test_bandcamp_id_not_fetched_when_known(album, entry, sources, monkeypatch):
    calls, base = sources
    store.save_texts(album, {"bandcamp": {"about": "A", "album_id": 1}}, base)
    monkeypatch.setattr(module.bandcamp, "fetch_item_ids", lambda link: calls.append("ids") or {})
    AlbumTextEnricher(AlbumTextSettings.from_config(ONLY_BANDCAMP_ID)).enrich(album, entry)
    assert calls == [] and entry["texts"]["bandcampId"]["status"] == "found"
