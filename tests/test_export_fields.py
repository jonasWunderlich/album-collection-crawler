import json
from pathlib import Path

import pytest

from musiccrawler.export.fields.album import build_details, resolve
from musiccrawler.export.fields.config import FieldsConfigError, load_fields, parse_field, parse_fields
from musiccrawler.export.fields.rules import apply_rules, join_as_text, shorten
from musiccrawler.export.fields.sources import Context

REPO = Path(__file__).resolve().parent.parent

ENTRY = {
    "discogs": {
        "id": 374364, "master_id": 33061,
        "raw_data": {
            "country": "US",
            "notes": "Recorded at the studio.",
            "labels": [{"name": "Slash", "catno": "SR 103", "id": 1}],
            "formats": [{"name": "Vinyl", "qty": "1", "descriptions": ["LP", "Album"]}],
            "tracklist": [
                {"type_": "heading", "title": "Side A"},
                {"type_": "track", "position": "A1", "title": "What We Do Is Secret", "duration": "0:42",
                 "extraartists": [{"name": "Somebody (2)", "role": "Backing Vocals"}]},
                {"type_": "index", "title": "Medley", "sub_tracks": [{"type_": "track", "position": "B1a", "title": "Part 1", "duration": "1:00"}]},
            ],
            "extraartists": [{"name": "Joan Jett", "role": "Producer"}, {"name": "Darby Crash", "role": "Vocals"}],
            "videos": [{"uri": "https://www.youtube.com/watch?v=x", "title": "Lexicon Devil", "duration": 104, "description": "long"}],
            "companies": [{"name": "Some Studio", "entity_type_name": "Recorded At"}],
        },
    },
    "musicbrainz": {
        "id": "rg-1", "primary-type": "Album", "secondary-types": ["Live"],
        "relations": [
            {"type": "other databases", "url": {"resource": "https://rateyourmusic.com/release/album/germs/gi/"}},
            {"type": "discogs", "url": {"resource": "https://www.discogs.com/master/33061"}},
            {"type": "old", "url": {"resource": "https://example.com/old"}, "ended": True},
        ],
    },
}
TEXTS = {
    "wikipedia": [{"lang": "en", "title": "(GI)", "url": "https://en.wikipedia.org/wiki/GI_(album)", "summary": "S", "text": "T", "image": "i", "license": "CC"}],
    "reviews": [{"source": "Pitchfork", "rating": "9", "rating_max": "10", "text": "Great."}],
    "bandcamp": {"about": "About", "credits": "Darby Crash - vocals", "tags": ["punk"], "album_id": 2497221679, "tracks": [{"position": 1, "title": "Track", "duration": 125}]},
}
ALBUM = {"title": "(GI)", "albumArtist": ["Germs"], "discogs_release_id": "374364",
         "urlAlbum": "https://feedingtuberecords.bandcamp.com/track/germs-gi"}


def details():
    specs = load_fields(REPO / "export_fields.json")
    return build_details(specs, ALBUM, ENTRY, TEXTS)


def test_repo_config_is_valid_and_decisions_hold():
    result = details()
    assert result["type"] == "Album"
    assert result["releaseCountry"] == "US"
    for off in ("secondaryTypes", "labels", "format", "bandcampTags", "companies", "musicbrainzGenres", "annotation"):
        assert result[off] is None, off


def test_tracks_flatten_index_and_strip_numbers():
    tracks = details()["tracks"]
    assert [t["position"] for t in tracks] == ["A1", "B1a"]
    assert tracks[0]["credits"] == [{"name": "Somebody", "role": "Backing Vocals"}]


def test_credits_separate_from_bandcamp():
    result = details()
    assert result["credits"] == [{"name": "Joan Jett", "role": "Producer"}, {"name": "Darby Crash", "role": "Vocals"}]
    assert result["bandcampCredits"] == "Darby Crash - vocals"


def test_links_merge_relations_and_ids():
    portals = [l["portal"] for l in details()["links"]]
    assert portals[0] == "rateyourmusic"
    assert "discogsMaster" in portals and "discogs" in portals and "musicbrainz" in portals and "bandcamp" in portals
    assert portals.count("discogsMaster") == 1  # gleiche URL aus Relation und ID nur einmal
    assert all("example.com" not in l["url"] for l in details()["links"])


def test_texts_rules():
    result = details()
    assert "image" not in result["wikipedia"][0]
    assert result["reviews"][0]["ratingMax"] == "10" and "rating_max" not in result["reviews"][0]
    assert result["bandcamp"] == {"about": "About", "albumId": 2497221679}
    assert result["videos"] == [{"url": "https://www.youtube.com/watch?v=x", "title": "Lexicon Devil", "duration": 104}]


def test_tracks_fallback_to_bandcamp():
    specs = load_fields(REPO / "export_fields.json")
    result = build_details(specs, ALBUM, {}, TEXTS)
    assert result["tracks"] == [{"position": "1", "title": "Track", "duration": "2:05", "credits": []}]
    assert result["type"] is None and result["credits"] is None


def test_format_join_as_text_when_switched_on():
    spec = parse_field("format", {"source": "discogs.formats", "rules": {"fields": ["name", "descriptions"], "joinAsText": ", "}})
    assert resolve(spec, Context(album=ALBUM, entry=ENTRY)) == "Vinyl, LP, Album"
    assert spec.kind == "text"


def test_rules():
    assert apply_rules([1, 2, 3], {"maxItems": 2}) == [1, 2]
    assert apply_rules([1, 2, 3], {"maxItems": 0}) == [1, 2, 3]
    assert apply_rules([{"role": "Producer"}, {"role": "Design"}], {"filter": {"role": ["producer"]}}) == [{"role": "Producer"}]
    assert shorten("Erster Satz. Zweiter Satz ist lang.", 20) == "Erster Satz."
    assert join_as_text(["a", "a", "b"], "/") == "a/b"
    assert apply_rules({"text": "x" * 50}, {"maxChars": 10})["text"].endswith("…")


def test_pick_richest():
    spec = parse_field("x", {"source": ["discogs.extraartists", "albumTexts.bandcamp.tracks"], "pick": "richest"})
    assert resolve(spec, Context(album=ALBUM, entry=ENTRY, texts=TEXTS))[0]["name"] == "Joan Jett"


@pytest.mark.parametrize("raw, message", [
    ({"source": "discogs.nope"}, "unbekannte Quelle"),
    ({"source": "discogs.notes", "rules": {"maxChar": 3}}, "unbekannte Regel"),
    ({"source": "discogs.notes", "rules": {"maxChars": "3"}}, "erwartet int"),
    ({"source": "discogs.notes", "enable": True}, "unbekannte Einstellung"),
    ({"source": "discogs.notes", "pick": "best"}, "pick"),
    ({"enabled": True}, "source fehlt"),
])
def test_config_errors(raw, message):
    with pytest.raises(FieldsConfigError, match=message):
        parse_field("x", raw)


def test_missing_file_means_no_details(tmp_path):
    assert load_fields(tmp_path / "nope.json") == []
    with pytest.raises(FieldsConfigError):
        parse_fields({})
