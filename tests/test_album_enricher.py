import pytest

from musiccrawler.core.library import normalize_album
from musiccrawler.enrich import album as album_module
from musiccrawler.enrich.album import AlbumCrawlSettings, AlbumEnricher


@pytest.fixture
def calls(monkeypatch):
    calls = []
    monkeypatch.setattr(album_module.bandcamp, "find_links", lambda a, t: calls.append("bandcamp") or {"ALBUM_LINK": "https://x.bandcamp.com/album/t", "ARTIST_LINK": "https://x.bandcamp.com"})
    monkeypatch.setattr(album_module.discogs, "fetch_release", lambda rid: calls.append("discogs") or {"id": rid, "barcodes": ["123"]})
    monkeypatch.setattr(album_module.musicbrainz, "find_release_group", lambda a, t, barcodes: calls.append(("mb", tuple(barcodes))) or {"id": "rg"})
    monkeypatch.setattr(album_module.wikidata, "wikipedia_url", lambda url: "")
    return calls


def settings(**overrides):
    cfg = {"urlCrawler": {name: {"enabled": True, "missing_only": True} for name in ("bandcamp", "discogs", "musicbrainz")}}
    for name, values in overrides.items():
        cfg["urlCrawler"][name].update(values)
    return AlbumCrawlSettings.from_config(cfg)


def test_new_album_gets_all_sources(calls):
    album = normalize_album({"albumArtist": ["A"], "title": "T", "discogs_release_id": "1", "video": "https://youtu.be/x"})
    entry = {}
    assert AlbumEnricher(settings()).enrich(album, entry, on_year_page=True)
    assert calls == ["bandcamp", "discogs", ("mb", ("123",))]
    assert entry["links"]["VIDEO_LINK"] == "https://youtu.be/x"
    assert entry["musicbrainz"] == {"id": "rg"}


def test_musicbrainz_only_on_year_pages(calls):
    album = normalize_album({"albumArtist": ["A"], "title": "T"})
    entry = {"links": {"ALBUM_LINK": "not_found"}}
    AlbumEnricher(settings(bandcamp={"missing_only": False})).enrich(album, entry, on_year_page=False)
    assert calls == []
    assert entry["wikipedia"] == ""


def test_crawlers_disabled_makes_no_requests(calls):
    album = normalize_album({"albumArtist": ["A"], "title": "T", "discogs_release_id": "1"})
    enricher = AlbumEnricher(AlbumCrawlSettings.from_config({}, crawlers_enabled=False))
    assert not enricher.enrich(album, {}, on_year_page=True)
    assert calls == []


def test_bandcamp_searched_once_per_run(calls):
    album = normalize_album({"albumArtist": ["A"], "title": "T"})
    enricher = AlbumEnricher(settings(bandcamp={"full": True}, discogs={"enabled": False}, musicbrainz={"enabled": False}))
    enricher.enrich(album, {}, on_year_page=True)
    enricher.enrich(album, {}, on_year_page=True)
    assert calls == ["bandcamp"]


def _days_ago(days):
    import datetime

    return (datetime.date.today() - datetime.timedelta(days=days)).isoformat()


def test_not_found_waits_for_retry_after_days(calls):
    album = normalize_album({"albumArtist": ["A"], "title": "T"})
    only_bandcamp = dict(discogs={"enabled": False}, musicbrainz={"enabled": False})

    recent = {"links": {"ALBUM_LINK": "not_found"}, "status": {"bandcamp": {"status": "not_found", "checked": _days_ago(10)}}}
    assert not AlbumEnricher(settings(**only_bandcamp)).enrich(album, recent, on_year_page=True)
    assert calls == []

    old = {"links": {"ALBUM_LINK": "not_found"}, "status": {"bandcamp": {"status": "not_found", "checked": _days_ago(46)}}}
    assert AlbumEnricher(settings(**only_bandcamp)).enrich(album, old, on_year_page=True)
    assert calls == ["bandcamp"] and old["status"]["bandcamp"]["status"] == "found"


def test_old_not_found_without_date_gets_todays_date(calls):
    import datetime

    album = normalize_album({"albumArtist": ["A"], "title": "T"})
    entry = {"links": {"ALBUM_LINK": "not_found"}, "musicbrainz": {"not_found": True}, "wikipedia": ""}
    assert AlbumEnricher(settings()).enrich(album, entry, on_year_page=True)  # geändert: Datum nachgetragen
    assert calls == []
    today = datetime.date.today().isoformat()
    assert entry["status"]["bandcamp"] == {"status": "not_found", "checked": today}
    assert entry["status"]["musicbrainz"] == {"status": "not_found", "checked": today}


def test_full_ignores_retry_after_days(calls):
    album = normalize_album({"albumArtist": ["A"], "title": "T"})
    entry = {"links": {"ALBUM_LINK": "not_found"}, "status": {"bandcamp": {"status": "not_found", "checked": _days_ago(1)}}}
    AlbumEnricher(settings(bandcamp={"full": True}, discogs={"enabled": False}, musicbrainz={"enabled": False})).enrich(album, entry, on_year_page=True)
    assert calls == ["bandcamp"]


def test_retry_after_days_from_config():
    assert AlbumCrawlSettings.from_config({}).retry_after_days == 45
    assert AlbumCrawlSettings.from_config({"retryAfterDays": 10}).retry_after_days == 10


@pytest.mark.parametrize("legacy", ["done", "not_found", 1])
def test_legacy_status_string_is_migrated(calls, legacy):
    album = normalize_album({"albumArtist": ["A"], "title": "T"})
    entry = {"links": {"ALBUM_LINK": "not_found"}, "musicbrainz": {"not_found": True}, "status": legacy}
    AlbumEnricher(settings()).enrich(album, entry, on_year_page=True)
    assert entry["status_legacy"] == legacy
    assert entry["status"]["bandcamp"]["status"] == "not_found"


def test_step_status_tolerates_old_formats():
    from musiccrawler.enrich.step_status import StepSwitch, is_due, not_found_recently

    assert is_due(StepSwitch(), "found")
    assert is_due(StepSwitch(), {"status": "not_found", "checked": "kaputt"})
    assert not not_found_recently("not_found", 45)
