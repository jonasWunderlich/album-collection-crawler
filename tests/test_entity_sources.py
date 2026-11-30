from pathlib import Path

from musiccrawler.sources import bandcamp, discogs, lastfm, musicbrainz, wikidata

PAGES = Path(__file__).parent / "fixtures" / "pages"


def test_bandcamp_band_page():
    details = bandcamp.parse_band_page((PAGES / "bandcamp_band.html").read_text(), "https://feedingtuberecords.bandcamp.com")
    assert details == {
        "url": "https://feedingtuberecords.bandcamp.com",
        "name": "Feeding Tube Records",
        "location": "Florence, Massachusetts",
        "bio": "Record store & label in Western Mass.\nSince 2010.",
        "image": "https://f4.bcbits.com/img/0001234_10.jpg",
    }


def test_discogs_profile_markup_and_suffix():
    text = "LA punk band with [a=Darby Crash][a12345]. Released on [l=Slash]. [url=http://x.org]Site[/url] [b]Bold[/b]"
    assert discogs.clean_profile(text) == "LA punk band with Darby Crash. Released on Slash. Site Bold"
    assert discogs.strip_number_suffix("Slash (3)") == "Slash"
    assert discogs.strip_number_suffix("Area 51") == "Area 51"


def test_wikidata_facts():
    entity = {
        "claims": {
            "P571": [{"mainsnak": {"datavalue": {"value": {"time": "+1977-00-00T00:00:00Z", "precision": 9}}}}],
            "P576": [{"mainsnak": {"datavalue": {"value": {"time": "+1980-12-07T00:00:00Z", "precision": 11}}}}],
            "P18": [{"mainsnak": {"datavalue": {"value": "Germs band 1979.jpg"}}}],
        },
        "sitelinks": {"enwiki": {"url": "https://en.wikipedia.org/wiki/Germs_(band)"}, "frwiki": {"url": "x"}},
        "descriptions": {"en": {"value": "American punk rock band"}},
    }
    assert wikidata.facts(entity) == {
        "inception": "1977",
        "dissolved": "1980-12-07",
        "image": "https://commons.wikimedia.org/wiki/Special:FilePath/Germs_band_1979.jpg",
        "description": {"en": "American punk rock band"},
    }
    assert wikidata.sitelink_urls(entity) == {"en": "https://en.wikipedia.org/wiki/Germs_(band)"}
    assert wikidata.qid("https://www.wikidata.org/wiki/Q1507773") == "Q1507773"


def test_lastfm_artist_info(monkeypatch):
    monkeypatch.setenv("LAST_FM_API_KEY", "key")
    seen = []
    monkeypatch.setattr(lastfm, "fetch_json", lambda url, **kw: seen.append(url) or {"artist": {
        "name": "Germs", "url": "https://www.last.fm/music/Germs",
        "stats": {"listeners": "1000", "playcount": "5000"},
        "tags": {"tag": [{"name": "punk"}]}, "similar": {"artist": [{"name": "X"}]},
        "bio": {"summary": 'Short. <a href="https://www.last.fm/music/Germs">Read more on Last.fm</a>',
                "content": "Long &amp; loud. User-contributed text is available under the Creative Commons By-SA License"}}})
    info = lastfm.artist_info("Germs", mbid="abc", lang="de")
    assert "mbid=abc" in seen[0] and "lang=de" in seen[0]
    assert info["summary"] == "Short." and info["text"] == "Long & loud."
    assert info["listeners"] == 1000 and info["tags"] == ["punk"] and info["similar"] == ["X"]


def test_lastfm_without_key(monkeypatch):
    monkeypatch.delenv("LAST_FM_API_KEY", raising=False)
    assert lastfm.artist_info("Germs") is None


def test_musicbrainz_lookup_and_exact_search(monkeypatch):
    responses = {
        "url": {"relations": [{"type": "discogs", "artist": {"id": "mb-germs"}}]},
        "artist/?": {"artists": [
            {"id": "a", "name": "Germs", "score": 100},
            {"id": "b", "name": "The Germs", "score": 95},
        ]},
        "label/?": {"labels": [{"id": "l1", "name": "Slash", "score": 100}, {"id": "l2", "name": "Slash", "score": 100}]},
    }
    monkeypatch.setattr(musicbrainz, "_get", lambda url: next(v for k, v in responses.items() if f"/ws/2/{k}" in url))
    assert musicbrainz.lookup_by_url("https://www.discogs.com/artist/257157", "artist") == "mb-germs"
    assert musicbrainz.search_exact("artist", "Germs") == "a"
    assert musicbrainz.search_exact("label", "Slash") is None  # zwei gleichnamige Labels: lieber keins


def test_musicbrainz_credits_and_links():
    group = {
        "artist-credit": [{"name": "Germs", "artist": {"id": "g", "name": "Germs"}}, {"joinphrase": " & "}],
        "relations": [
            {"type": "wikidata", "url": {"resource": "https://www.wikidata.org/wiki/Q1"}},
            {"type": "myspace", "ended": True, "url": {"resource": "https://myspace.com/germs"}},
        ],
    }
    assert musicbrainz.credited_artists(group) == [{"name": "Germs", "id": "g", "artist_name": "Germs"}]
    assert musicbrainz.url_relations(group) == [{"type": "wikidata", "url": "https://www.wikidata.org/wiki/Q1"}]
