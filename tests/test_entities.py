import datetime
import io
import json

import pytest

from musiccrawler.core.entities import EntityStore, shard_path
from musiccrawler.core.library import normalize_album
from musiccrawler.enrich import entity as module
from musiccrawler.enrich.entity import EntityEnricher, EntitySettings
from musiccrawler.enrich.entity_ids import EntityRef, collect_entities


def album(artists, publisher, title="T", added="2020-01-01 00:00:00", **extra):
    return normalize_album({"albumArtist": artists, "publisher": publisher, "title": title, "releaseYear": "1979", "addedDate": added, **extra})


# ── Ablage ────────────────────────────────────────────────────────────────


def test_shard_path_ignores_leading_the():
    assert shard_path("germs") == "g/ge/germs"
    assert shard_path("the-stooges") == "s/st/the-stooges"
    assert shard_path("999") == "0-9/99/999"


def test_store_index_and_slug_collision(tmp_path):
    store = EntityStore(tmp_path)
    store.save("albumArtist", "Germs", {"name": "Germs"}, summary={"albums": 1})
    store.save("albumArtist", "GERMS", {"name": "GERMS"})
    store.save_index()

    index = json.loads((tmp_path / "albumArtist" / "index.json").read_text())
    assert index["Germs"] == {"slug": "germs", "path": "g/ge/germs", "albums": 1}
    assert index["GERMS"]["path"] == "g/ge/germs-2"
    assert EntityStore(tmp_path).load("albumArtist", "GERMS") == {"name": "GERMS"}
    assert EntityStore(tmp_path).load("albumArtist", "Unknown") == {}


# ── IDs aus Library und Logs ──────────────────────────────────────────────


def test_collect_entities_uses_ids_from_logs():
    split = album(["Germs", "Darby Crash"], ["Slash", "What? Records"], title="Split", added="2021-01-01 00:00:00")
    gi = album(["Germs"], ["Slash"], title="(GI)", discogs_artist_id="257157")
    entries = {
        split["log_key"]: {"discogs": {"raw_data": {
            "artists": [{"name": "Germs", "id": 257157}, {"name": "Darby Crash (2)", "id": 99}],
            "labels": [{"name": "Slash (3)", "id": 5}, {"name": "Not On Label", "id": 1818}, {"name": "What? Records", "id": 7}]}}},
        gi["log_key"]: {"musicbrainz": {"id": "rg-gi", "artist-credit": [{"name": "Germs", "artist": {"id": "mb-germs", "name": "Germs"}}]}},
    }
    refs = collect_entities([(a, entries.get(a["log_key"], {})) for a in (split, gi)])

    by_key = {(r.type, r.name): r for r in refs}
    assert [(r.type, r.name) for r in refs] == [
        ("albumArtist", "Germs"), ("albumArtist", "Darby Crash"), ("publisher", "Slash"), ("publisher", "What? Records")]
    germs = by_key["albumArtist", "Germs"]
    assert germs.albums == ["Germs, Darby Crash - Split", "Germs - (GI)"]
    assert germs.discogs_ids == [257157] and germs.musicbrainz_ids == ["mb-germs"] and germs.release_groups == ["rg-gi"]
    assert by_key["albumArtist", "Darby Crash"].discogs_ids == [99]
    assert by_key["publisher", "Slash"].discogs_ids == [5]


def test_collect_entities_single_match_and_ignored_names():
    various = album(["Various"], ["Wunderliche Tapes"])
    entry = {"discogs": {"raw_data": {"artists": [{"name": "Various", "id": 194}], "labels": [{"name": "Not On Label", "id": 1818}]}}}
    refs = collect_entities([(various, entry)])
    assert [(r.type, r.name, r.discogs_ids) for r in refs] == [("publisher", "Wunderliche Tapes", [])]

    one = album(["The Germs"], ["Slash"])
    entry = {"discogs": {"raw_data": {"artists": [{"name": "Germs", "id": 1}], "labels": [{"name": "Slash Records", "id": 2}]}}}
    refs = collect_entities([(one, entry)], names=["The Germs", "Slash"])
    assert [(r.name, r.discogs_ids) for r in refs] == [("The Germs", [1]), ("Slash", [2])]


# ── Anreicherung ──────────────────────────────────────────────────────────


def _png() -> bytes:
    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (40, 30), "red").save(buffer, "PNG")
    return buffer.getvalue()


@pytest.fixture
def sources(monkeypatch):
    calls = []
    monkeypatch.setenv("LAST_FM_API_KEY", "key")
    monkeypatch.setattr(module.musicbrainz, "lookup_by_url", lambda url, kind: calls.append(("mb-url", url)) or "mb-germs")
    monkeypatch.setattr(module.musicbrainz, "search_exact", lambda kind, name: calls.append(("mb-search", name)) or None)
    monkeypatch.setattr(module.musicbrainz, "fetch_entity", lambda kind, mbid: calls.append(("mb", mbid)) or {
        "name": "Germs", "type": "Group", "country": "US", "area": {"name": "United States"}, "begin-area": {"name": "Los Angeles"},
        "life-span": {"begin": "1977", "end": "1980"}, "genres": [{"name": "punk", "count": 3}], "annotation": "",
        "relations": [
            {"type": "wikidata", "url": {"resource": "https://www.wikidata.org/wiki/Q1"}},
            {"type": "discogs", "url": {"resource": "https://www.discogs.com/artist/257157-Germs"}},
            {"type": "bandcamp", "url": {"resource": "https://germs.bandcamp.com/"}},
        ]})
    monkeypatch.setattr(module.discogs, "fetch_entity", lambda kind, did: calls.append(("discogs", did)) or {
        "id": did, "name": "Germs", "profile": "Punk band from [l=Slash].", "uri": "https://www.discogs.com/artist/257157",
        "urls": ["http://germs.example"], "members": [{"name": "Darby Crash", "id": 9, "active": False}],
        "images": [{"type": "secondary", "uri": "https://i.discogs.com/2.jpg"}, {"type": "primary", "uri": "https://i.discogs.com/1.jpg"}]})
    monkeypatch.setattr(module.wikidata, "fetch_entity", lambda qid: calls.append(("wikidata", qid)) or {
        "claims": {"P571": [{"mainsnak": {"datavalue": {"value": {"time": "+1977-00-00T00:00:00Z", "precision": 9}}}}]},
        "sitelinks": {"enwiki": {"url": "https://en.wikipedia.org/wiki/Germs_(band)"}, "dewiki": {"url": "https://de.wikipedia.org/wiki/The_Germs"}}})
    monkeypatch.setattr(module.wikipedia, "fetch_article", lambda lang, title: calls.append(("wiki", lang)) or {
        "lang": lang, "title": title, "url": f"https://{lang}.wikipedia.org/wiki/{title}", "summary": "S", "text": "S\nmore",
        "image": "https://upload.wikimedia.org/germs.jpg" if lang == "en" else "", "license": "CC BY-SA 4.0"})
    monkeypatch.setattr(module.lastfm, "artist_info", lambda name, mbid, lang: calls.append(("lastfm", lang)) or {
        "name": "Germs", "url": "https://www.last.fm/music/Germs", "listeners": 1, "playcount": 2, "tags": ["punk"], "similar": [],
        "summary": "Bio", "text": "Bio text", "lang": lang, "license": "CC BY-SA"})
    monkeypatch.setattr(module.bandcamp, "fetch_band_details", lambda url: calls.append(("bandcamp", url)) or {
        "url": url, "name": "Germs", "location": "LA", "bio": "", "image": ""})
    monkeypatch.setattr(module, "fetch_bytes_or_none", lambda url, timeout=15: calls.append(("image", url)) or _png())
    return calls


def test_artist_all_steps(tmp_path, sources):
    store = EntityStore(tmp_path)
    enricher = EntityEnricher(EntitySettings.from_config({}), store)
    ref = EntityRef("albumArtist", "Germs", albums=["Germs - (GI)"], discogs_ids=[257157])

    assert enricher.enrich(ref)
    store.save_index()

    assert sources[:3] == [("mb-url", "https://www.discogs.com/artist/257157"), ("mb", "mb-germs"), ("discogs", 257157)]
    data = json.loads((tmp_path / "albumArtist" / "g" / "ge" / "germs" / "entity.json").read_text())
    assert {k: v["status"] for k, v in data["status"].items()} == {
        "musicbrainz": "found", "discogs": "found", "wikidata": "found", "wikipedia": "found",
        "lastfm": "found", "bandcamp": "not_found", "images": "found"}
    assert data["ids"] == {"discogs": [257157], "musicbrainz": "mb-germs", "wikidata": "Q1",
                           "bandcamp": "https://germs.bandcamp.com/", "lastfm": "https://www.last.fm/music/Germs"}
    assert data["musicbrainz"]["matched_by"] == "discogs_id" and data["musicbrainz"]["begin_area"] == "Los Angeles"
    assert data["wikidata"]["inception"] == "1977"
    assert [(t["source"], t["lang"]) for t in data["texts"]] == [
        ("discogs", "en"), ("wikipedia", "en"), ("wikipedia", "de"), ("lastfm", "en")]  # gleicher Last.fm-Text nur einmal
    assert data["texts"][0]["text"] == "Punk band from Slash."
    # Bilder: Wikipedia vor Discogs, Discogs-Primärbild vor dem zweiten, höchstens 3
    files = [(img["source"], img["url"], img.get("file")) for img in data["images"]]
    assert files == [
        ("discogs", "https://i.discogs.com/1.jpg", "images/discogs-2.webp"),
        ("discogs", "https://i.discogs.com/2.jpg", "images/discogs-3.webp"),
        ("wikipedia", "https://upload.wikimedia.org/germs.jpg", "images/wikipedia-1.webp"),
    ]
    assert (tmp_path / "albumArtist" / "g" / "ge" / "germs" / "images" / "wikipedia-1.webp").exists()
    index = json.loads((tmp_path / "albumArtist" / "index.json").read_text())
    assert index["Germs"]["albums"] == 1 and "wikipedia" in index["Germs"]["found"]

    # Zweiter Lauf: nichts fällig außer bandcamp (nicht gefunden, erst nach 60 Tagen) -> keine Anfrage
    sources.clear()
    assert not enricher.enrich(ref)
    assert sources == []


def test_label_skips_lastfm_and_waits_for_ids(tmp_path, sources, monkeypatch):
    monkeypatch.setattr(module.musicbrainz, "lookup_by_url", lambda url, kind: None)
    store = EntityStore(tmp_path)
    enricher = EntityEnricher(EntitySettings.from_config({}), store)
    ref = EntityRef("publisher", "Wunderliche Tapes", albums=["A - B"])

    assert enricher.enrich(ref)
    data = store.load("publisher", "Wunderliche Tapes")
    assert ("mb-search", "Wunderliche Tapes") in sources
    # MusicBrainz nichts gefunden -> die abhängigen Schritte sind "nicht gefunden", Bilder ohne Grundlage, kein Last.fm
    assert {k: v["status"] for k, v in data["status"].items()} == {
        "musicbrainz": "not_found", "discogs": "not_found", "wikidata": "not_found", "wikipedia": "not_found", "bandcamp": "not_found"}


def test_error_is_retried_and_cli_overrides(tmp_path, sources, monkeypatch):
    def broken(qid):
        raise TimeoutError("timeout")

    monkeypatch.setattr(module.wikidata, "fetch_entity", broken)
    store = EntityStore(tmp_path)
    ref = EntityRef("albumArtist", "Germs", discogs_ids=[1])
    EntityEnricher(EntitySettings.from_config({}), store).enrich(ref)
    assert store.load("albumArtist", "Germs")["status"]["wikidata"]["status"] == "error"

    settings = EntitySettings.from_config({}).adjusted(only_steps=["wikidata", "wikipedia"])
    enricher = EntityEnricher(settings, store)
    data = store.load("albumArtist", "Germs")
    assert enricher.due_steps(ref, data) == ["wikidata", "wikipedia"]  # wikipedia: noch ohne Grundlage

    old = (datetime.date.today() - datetime.timedelta(days=200)).isoformat()
    data["status"]["musicbrainz"]["checked"] = old
    refreshed = EntityEnricher(EntitySettings.from_config({}).adjusted(only_steps=["musicbrainz"], refresh_after_days=180), store)
    assert refreshed.due_steps(ref, data) == ["musicbrainz"]
    forced = EntityEnricher(EntitySettings.from_config({}).adjusted(full=True), store)
    assert "discogs" in forced.due_steps(ref, data)


def test_missing_pillow_is_an_error_not_not_found(tmp_path, sources, monkeypatch):
    import builtins

    real_import = builtins.__import__

    def no_pil(name, *args, **kwargs):
        if name == "PIL":
            raise ImportError("No module named 'PIL'")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(module, "fetch_bytes_or_none", lambda url, timeout=15: b"image bytes")
    monkeypatch.setattr(builtins, "__import__", no_pil)
    store = EntityStore(tmp_path)
    EntityEnricher(EntitySettings.from_config({}), store).enrich(EntityRef("albumArtist", "Germs", discogs_ids=[1]))
    status = store.load("albumArtist", "Germs")["status"]["images"]
    assert status["status"] == "error" and "Pillow" in status["error"]  # beim nächsten Lauf erneut


def test_image_download_url_renders_vector_files():
    from musiccrawler.core.images import image_download_url

    assert image_download_url("https://upload.wikimedia.org/wikipedia/commons/a/ab/Slash_Records_logo.svg") == \
        "https://commons.wikimedia.org/wiki/Special:FilePath/Slash_Records_logo.svg?width=1200"
    assert image_download_url("https://upload.wikimedia.org/wikipedia/en/1/12/Germs_logo.svg") == \
        "https://en.wikipedia.org/wiki/Special:FilePath/Germs_logo.svg?width=1200"
    thumb = "https://upload.wikimedia.org/wikipedia/commons/thumb/a/ab/X.svg/1200px-X.svg.png"
    assert image_download_url(thumb) == thumb
    assert image_download_url("https://upload.wikimedia.org/wikipedia/commons/a/ab/Band.jpg").endswith("Band.jpg")
    assert image_download_url("http://commons.wikimedia.org/wiki/Special:FilePath/X.svg") == \
        "http://commons.wikimedia.org/wiki/Special:FilePath/X.svg?width=1200"


def test_save_webp_reports_svg(tmp_path, caplog):
    import logging

    pytest.importorskip("PIL")
    from musiccrawler.core.images import save_webp

    with caplog.at_level(logging.INFO):
        assert not save_webp(b'<?xml version="1.0"?><svg xmlns="http://www.w3.org/2000/svg"/>', tmp_path / "a.webp", source_url="https://x/logo.svg")
    assert "SVG statt Rasterbild" in caplog.text and "https://x/logo.svg" in caplog.text
