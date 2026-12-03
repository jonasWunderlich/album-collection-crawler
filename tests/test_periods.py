import pytest

from musiccrawler.export.period_texts import TextCache, TextSettings, add_period_texts, build_prompt, facts
from musiccrawler.export.periods import PeriodSettings, build_periods
from musiccrawler.sources.claude import ClaudeUnavailable, RateLimited

ALBUMS = [
    {"albumArtist": ["Joy Division"], "title": "Closer", "publisher": ["Factory"], "genre": ["Rock"], "style": ["Post-Punk"],
     "country": "UK", "city": "Manchester", "releaseYear": "1980", "rating": "10", "popularity": 90},
    {"albumArtist": ["The Fall"], "title": "Grotesque", "publisher": ["Rough Trade"], "genre": ["Rock"], "style": ["Post-Punk"],
     "country": "UK", "city": "Manchester", "releaseYear": "1980", "rating": "8", "popularity": 50},
    {"albumArtist": ["Happy Mondays"], "title": "Pills", "publisher": ["Factory"], "genre": ["Rock", "Electronic"], "style": ["Madchester", "Post-Punk"],
     "country": "UK", "city": "Manchester", "releaseYear": "1990", "rating": "7", "popularity": 70},
    {"albumArtist": ["Germs"], "title": "(GI)", "publisher": ["Slash"], "genre": ["Rock"], "style": ["Punk"],
     "country": "US", "city": "Los Angeles, CA", "releaseYear": "1979", "rating": "9", "popularity": None},
    {"albumArtist": ["X"], "title": "Los Angeles", "publisher": ["Slash"], "genre": ["Rock"], "style": ["Punk"],
     "country": "US", "city": "Los Angeles", "releaseYear": "1980", "rating": ""},
    {"albumArtist": ["Nobody"], "title": "No Year", "genre": ["Pop"], "releaseYear": ""},
]


class FakeWriter:
    model = "test-model"

    def __init__(self, fail=None):
        self.prompts = []
        self.fail = fail

    def generate(self, system, prompt):
        if self.fail:
            raise self.fail
        self.prompts.append(prompt)
        return f"Text {len(self.prompts)}"


def test_build_periods():
    years, decades, items = build_periods(ALBUMS)
    assert [y["year"] for y in years] == [1979, 1980, 1990]
    y1980 = years[1]
    assert y1980["decade"] == 1980
    assert y1980["totals"] == {"albums": 3, "share": 0.5, "artists": 3, "labels": 3, "countries": 2, "cities": 2,
                               "myRating": 9.0, "popularity": 70}
    assert y1980["genres"] == [{"name": "Rock", "albums": 3, "share": 1.0}]
    assert y1980["styles"][0] == {"name": "Post-Punk", "albums": 2, "share": 0.667}
    assert y1980["countries"][0] == {"code": "UK", "albums": 2, "share": 0.667}
    assert y1980["cities"][0] == {"key": "Manchester, UK", "name": "Manchester", "country": "UK", "albums": 2, "share": 0.667}
    assert y1980["labels"][0]["name"] in {"Factory", "Rough Trade", "Slash"}
    assert y1980["highlights"][0] == {"albumArtists": ["Joy Division"], "title": "Closer", "releaseYear": 1980, "myRating": 10, "popularity": 90}
    assert [h["title"] for h in y1980["highlights"]] == ["Closer", "Grotesque", "Los Angeles"]

    assert [d["decade"] for d in decades] == [1970, 1980, 1990]
    d1980 = decades[1]
    assert d1980["totals"]["firstYear"] == 1980 and d1980["totals"]["lastYear"] == 1980
    assert d1980["years"] == [{"year": 1980, "albums": 3, "share": 1.0}]
    assert len(items["decade"][1990]) == 1
    assert len(build_periods(ALBUMS, PeriodSettings(max_highlights=1))[0][1]["highlights"]) == 1
    years, decades, _ = build_periods(ALBUMS, PeriodSettings(max_artists=1), PeriodSettings(max_artists=2, max_styles=1))
    assert all(len(y["artists"]) <= 1 for y in years) and max(len(d["artists"]) for d in decades) == 2
    assert all(len(d["styles"]) <= 1 for d in decades)
    decade = PeriodSettings.decade_from_config({"max_artists": 5, "decade": {"max_labels": 0}})
    assert PeriodSettings().max_countries == 0 and PeriodSettings().max_cities == 0  # Jahre: alle Länder und Städte
    assert decade.max_artists == 30 and decade.max_labels == 0  # Jahrzehnte haben eigene, längere Grenzen


def test_prompt_mentions_collection():
    years, decades, items = build_periods(ALBUMS)
    data = facts("year", years[1], items["year"][1980], TextSettings())
    prompt = build_prompt("year", years[1], data, "de")
    assert "das Jahr 1980" in prompt and "Joy Division - Closer" in prompt and "Deutsch" in prompt
    data = facts("decade", decades[1], items["decade"][1980], TextSettings())
    assert "Joy Division - Closer (1980)" in data["albums"]
    assert "die 1980er-Jahre" in build_prompt("decade", decades[1], data, "en")


def test_cached_texts_are_never_regenerated(tmp_path):
    settings = TextSettings(min_albums=1)
    cache = TextCache(tmp_path)
    years, _, items = build_periods(ALBUMS)
    writer = FakeWriter()
    counts = add_period_texts("year", years, items["year"], writer, settings, cache)
    assert counts["generated"] == 3 and len(writer.prompts) == 3
    assert years[0]["text"] == {"de": "Text 1"}
    assert years[0]["textSource"]["type"] == "ai" and years[0]["textSource"]["model"] == "test-model"
    assert (tmp_path / "year" / "1979.de.json").exists()

    # gleiche Datenlage: nichts neu
    years, _, items = build_periods(ALBUMS)
    counts = add_period_texts("year", years, items["year"], writer, settings, cache)
    assert counts == {"cached": 3, "outdated": 0, "generated": 0, "missing": 0} and len(writer.prompts) == 3

    # ohne API-Key: Cache reicht
    years, _, items = build_periods(ALBUMS)
    add_period_texts("year", years, items["year"], None, settings, cache)
    assert years[0]["text"] == {"de": "Text 1"}

    # neues Album 1979 und anderes Modell: trotzdem nichts neu, 1979 gilt nur als veraltet
    more = ALBUMS + [{"albumArtist": ["Wire"], "title": "154", "genre": ["Rock"], "style": ["Post-Punk"], "country": "UK",
                      "releaseYear": "1979", "rating": "9"}]
    writer.model = "anderes-modell"
    years, _, items = build_periods(more)
    counts = add_period_texts("year", years, items["year"], writer, settings, cache)
    assert counts == {"cached": 3, "outdated": 1, "generated": 0, "missing": 0} and len(writer.prompts) == 3
    assert years[0]["text"] == {"de": "Text 1"}

    # nur ausdrücklich: --refresh-period-texts 1979
    years, _, items = build_periods(more)
    counts = add_period_texts("year", years, items["year"], writer, settings, cache, refresh=["1979"])
    assert counts["generated"] == 1 and years[0]["text"] == {"de": "Text 4"} and years[1]["text"] == {"de": "Text 2"}

    # --refresh-period-texts ohne Angabe: alle
    years, _, items = build_periods(more)
    counts = add_period_texts("year", years, items["year"], writer, settings, cache, refresh=[])
    assert counts["generated"] == 3


def test_wants_refresh():
    from musiccrawler.export.period_texts import wants_refresh

    assert not wants_refresh(None, "year", 1979)
    assert wants_refresh([], "decade", 1980)
    assert wants_refresh(["1979", "1980s"], "year", 1979) and wants_refresh(["1980s"], "decade", 1980)
    assert not wants_refresh(["1980"], "decade", 1980) and not wants_refresh(["1980s"], "year", 1980)


def test_min_albums_budget_and_errors(tmp_path):
    cache = TextCache(tmp_path)
    years, _, items = build_periods(ALBUMS)
    counts = add_period_texts("year", years, items["year"], FakeWriter(), TextSettings(min_albums=3), cache)
    assert counts["generated"] == 1 and "text" not in years[0] and "text" in years[1]

    years, _, items = build_periods(ALBUMS)
    budget = [1]
    counts = add_period_texts("year", years, items["year"], FakeWriter(), TextSettings(min_albums=1, cache_dir=""), TextCache(tmp_path / "b"), budget)
    assert counts["generated"] == 1 and budget == [0] and counts["missing"] == 2

    years, _, items = build_periods(ALBUMS)
    writer = FakeWriter(fail=RateLimited("429"))
    counts = add_period_texts("year", years, items["year"], writer, TextSettings(min_albums=1), TextCache(tmp_path / "c"))
    assert counts["missing"] == 3 and counts["generated"] == 0

    years, _, items = build_periods(ALBUMS)
    writer = FakeWriter(fail=ClaudeUnavailable("kaputt"))
    counts = add_period_texts("year", years, items["year"], writer, TextSettings(min_albums=1), cache)
    assert years[1]["text"] == {"de": "Text 1"} and counts["cached"] == 1 and counts["missing"] == 2

    # Neuschreiben verlangt, aber Fehler: der alte Text bleibt stehen
    years, _, items = build_periods(ALBUMS)
    counts = add_period_texts("year", years, items["year"], writer, TextSettings(min_albums=1), cache, refresh=["1980"])
    assert years[1]["text"] == {"de": "Text 1"} and counts["cached"] == 1


def test_unexpected_errors_skip_and_stop(tmp_path):
    years, _, items = build_periods(ALBUMS)
    writer = FakeWriter(fail=ValueError("kaputt"))
    counts = add_period_texts("year", years, items["year"], writer, TextSettings(min_albums=1), TextCache(tmp_path))
    assert counts["missing"] == 3 and not any("text" in y for y in years)


def test_claude_http_request(monkeypatch):
    import io
    import json
    import urllib.error

    from musiccrawler.sources import claude

    calls = []

    class Response:
        def __init__(self, body):
            self.body = body

        def json(self):
            return self.body

    def fake_fetch(url, **kwargs):
        calls.append((url, kwargs))
        return Response({"stop_reason": "end_turn", "content": [{"type": "thinking", "thinking": ""}, {"type": "text", "text": " Hallo "}]})

    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setattr(claude.http, "fetch", fake_fetch)
    writer = claude.ClaudeWriter()
    assert writer.generate("system", "prompt") == "Hallo"
    url, kwargs = calls[0]
    body = json.loads(kwargs["data"])
    assert url == claude.API_URL and kwargs["method"] == "POST"
    assert kwargs["headers"]["x-api-key"] == "sk-test" and kwargs["headers"]["anthropic-version"]
    assert body["model"] == "claude-opus-5-5" and body["messages"][0]["content"] == "prompt" and body["system"] == "system"

    def refused(url, **kwargs):
        return Response({"stop_reason": "refusal", "content": []})

    monkeypatch.setattr(claude.http, "fetch", refused)
    with pytest.raises(claude.ClaudeUnavailable):
        writer.generate("s", "p")

    def limited(url, **kwargs):
        raise urllib.error.HTTPError(url, 429, "Too Many", {}, io.BytesIO(b'{"error": {"message": "slow down"}}'))

    monkeypatch.setattr(claude.http, "fetch", limited)
    with pytest.raises(claude.RateLimited, match="slow down"):
        writer.generate("s", "p")

    monkeypatch.delenv("ANTHROPIC_API_KEY")
    assert not writer.available()
    with pytest.raises(claude.ClaudeUnavailable):
        writer.generate("s", "p")


class FakePhase:
    def __init__(self, stop_after):
        self.stop_after = stop_after
        self.labels = []

    @property
    def stopped(self):
        return len(self.labels) >= self.stop_after

    def step(self, label):
        self.labels.append(label)


def test_phase_skip_keeps_cached_texts(tmp_path):
    cache = TextCache(tmp_path)
    settings = TextSettings(min_albums=1)
    years, _, items = build_periods(ALBUMS)
    add_period_texts("year", years, items["year"], FakeWriter(), settings, cache)  # alle drei im Cache

    writer = FakeWriter()
    years, _, items = build_periods(ALBUMS)
    phase = FakePhase(stop_after=1)
    counts = add_period_texts("year", years, items["year"], writer, settings, cache, phase=phase, refresh=[])
    assert phase.labels == ["year 1979"] and len(writer.prompts) == 1
    assert counts["generated"] == 1 and counts["cached"] == 2
    assert all("text" in y for y in years)  # übersprungene Jahre behalten den alten Text


def test_cancel_during_request_stops(tmp_path):
    from musiccrawler.core import cancel

    years, _, items = build_periods(ALBUMS)
    writer = FakeWriter(fail=cancel.Cancelled("s"))
    counts = add_period_texts("year", years, items["year"], writer, TextSettings(min_albums=1), TextCache(tmp_path))
    assert counts["missing"] == 3 and counts["generated"] == 0


def test_city_parts():
    from musiccrawler.enrich.topic_ids import city_parts

    assert city_parts("London, UK") == ("London", "UK")
    assert city_parts("Washington, D.C., US") == ("Washington, D.C.", "US")
    assert city_parts("Berlin") == ("Berlin", "")


def test_highlights_use_album_artists():
    album = {"albumArtist": ["Lou Reed", "John Cale"], "artist": "Lou Reed & John Cale feat. X", "title": "Songs for Drella",
             "releaseYear": "1990", "rating": "9"}
    years, _, items = build_periods([album])
    assert years[0]["highlights"][0]["albumArtists"] == ["Lou Reed", "John Cale"]
    assert "artist" not in years[0]["highlights"][0]
    data = facts("year", years[0], items["year"][1990], TextSettings())
    assert data["albums"] == ["Lou Reed, John Cale - Songs for Drella"]


def test_prompt_uses_favorites_and_never_asks_whats_missing():
    from musiccrawler.export.periods import favorite_albums

    albums = [
        {"albumArtist": ["A"], "title": "Bekannt", "releaseYear": "1980", "rating": "6", "popularity": 100},
        {"albumArtist": ["B"], "title": "Liebling", "releaseYear": "1980", "rating": "10", "popularity": 5},
        {"albumArtist": ["C"], "title": "Gleich gut, bekannter", "releaseYear": "1980", "rating": "10", "popularity": 50},
        {"albumArtist": ["D"], "title": "Unbewertet", "releaseYear": "1980", "rating": "", "popularity": 99},
    ]
    assert [a["title"] for a in favorite_albums(albums, None)] == ["Gleich gut, bekannter", "Liebling", "Bekannt"]
    years, _, items = build_periods(albums)
    data = facts("year", years[0], items["year"][1980], TextSettings())
    assert data["albums"] == ["C - Gleich gut, bekannter", "B - Liebling", "A - Bekannt"]
    prompt = build_prompt("year", years[0], data, "de")
    assert "fehlt auffällig" not in prompt and "Schreibe deshalb nie, dass etwas in der Sammlung fehlt" in prompt
    assert "Lieblingsalben" in prompt
