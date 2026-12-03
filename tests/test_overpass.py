import urllib.error
import urllib.parse

import pytest

from musiccrawler.enrich import topic_places
from musiccrawler.sources import breaker, overpass, rate_limit


def test_query_uses_city_relation_or_box():
    query = overpass.build_query(relation="R62422")
    assert "area(id:3600062422)->.city;" in query and "(area.city)" in query
    assert f"[timeout:{overpass.SERVER_TIMEOUT}]" in query and f"out center tags {overpass.MAX_ELEMENTS};" in query
    assert '"disused:amenity"' in query and '"was:amenity"' in query and '"theatre:genre"' in query
    query = overpass.build_query(box=[[53.4, -2.3], [53.5, -2.1]])
    assert "area(" not in query and "(53.4,-2.3,53.5,-2.1)" in query
    with pytest.raises(ValueError):
        overpass.build_query()


def test_client_gives_up_after_server_timeout():
    assert overpass.CLIENT_TIMEOUT > overpass.SERVER_TIMEOUT
    assert overpass.RETRY.attempts == 2 and overpass.RETRY.retry_status(504) and not overpass.RETRY.retry_status(400)


def test_overpass_runs_one_query_at_a_time_and_has_breaker():
    host = "overpass-api.de"
    assert rate_limit._setting(host, rate_limit.HOST_MAX_PARALLEL, rate_limit.DEFAULT_MAX_PARALLEL) == 1
    assert rate_limit._setting(host, rate_limit.HOST_MIN_INTERVAL, 0) >= 1.0
    assert host in breaker.BREAKER_HOSTS
    for server in overpass.SERVERS:
        host = urllib.parse.urlparse(server).netloc
        assert host in breaker.BREAKER_HOSTS and rate_limit._setting(host, rate_limit.HOST_MAX_PARALLEL, 4) == 1


def test_refused_server_is_paused_and_next_one_asked(monkeypatch):
    breaker.reset()
    asked = []

    def fake_fetch(url, **kwargs):
        breaker.check(url)
        asked.append(url)
        if "overpass-api.de" in url:
            raise urllib.error.HTTPError(url, 406, "Not Acceptable", None, None)
        return {"elements": [{"type": "node", "id": 1, "lat": 1.0, "lon": 2.0, "tags": {"amenity": "nightclub", "name": "X"}}]}

    monkeypatch.setattr(overpass, "fetch_json", fake_fetch)
    try:
        assert [v["name"] for v in overpass.venues(box=[[0, 1], [2, 3]])] == ["X"]
        assert [v["name"] for v in overpass.venues(box=[[0, 1], [2, 3]])] == ["X"]
        assert asked == [overpass.SERVERS[0], overpass.SERVERS[1], overpass.SERVERS[1]]  # der ablehnende Server wird nicht mehr gefragt
    finally:
        breaker.reset()


def test_all_servers_refusing_is_an_error(monkeypatch):
    breaker.reset()

    def refuse(url, **kwargs):
        breaker.check(url)
        raise urllib.error.HTTPError(url, 406, "Not Acceptable", None, None)

    monkeypatch.setattr(overpass, "fetch_json", refuse)
    try:
        assert overpass.available()
        with pytest.raises(RuntimeError):
            overpass.venues(box=[[0, 1], [2, 3]])
        assert not overpass.available()  # der Schritt wird jetzt still übersprungen
        with pytest.raises(RuntimeError):  # kein SourceUnavailable: würde die ganze Stadt abbrechen
            overpass.venues(box=[[0, 1], [2, 3]])
    finally:
        breaker.reset()


def test_venues_parses_elements(monkeypatch):
    sent = []

    def fake_fetch(url, data=None, headers=None, method=None, timeout=None, retry=None):
        assert headers["User-Agent"].startswith("MusicCrawler/") and "python" not in headers["User-Agent"].lower()
        assert headers["Accept"] == "application/json" and headers["Content-Type"].startswith("application/x-www-form-urlencoded")
        sent.append((url, urllib.parse.parse_qs(data.decode())["data"][0], method, timeout))
        return {"elements": [
            {"type": "node", "id": 1, "lat": 52.51, "lon": 13.45, "tags": {"amenity": "nightclub", "name": "Berghain", "wikidata": "Q57466", "start_date": "2004"}},
            {"type": "way", "id": 2, "center": {"lat": 52.5, "lon": 13.4}, "tags": {"amenity": "concert_hall", "name": "Philharmonie", "name:de": "Philharmonie"}},
            {"type": "node", "id": 3, "lat": 52.49, "lon": 13.42, "tags": {"disused:amenity": "nightclub", "disused:name": "Tresor (alt)", "end_date": "2005-04"}},
            {"type": "node", "id": 4, "lat": 52.49, "lon": 13.42, "tags": {"amenity": "nightclub"}},  # ohne Namen
            {"type": "way", "id": 5, "tags": {"amenity": "music_venue", "name": "ohne Mitte"}},
            {"type": "node", "id": 1, "lat": 52.51, "lon": 13.45, "tags": {"amenity": "nightclub", "name": "Berghain"}},  # doppelt
        ]}

    monkeypatch.setattr(overpass, "fetch_json", fake_fetch)
    result = overpass.venues(relation="R62422")
    assert sent[0][0] == overpass.API and sent[0][2] == "POST" and "area(id:3600062422)" in sent[0][1]
    assert [v["osm"] for v in result] == ["N1", "W2", "N3"]
    berghain, philharmonie, tresor = result
    assert berghain["wikidata"] == "Q57466" and berghain["opened"] == "2004" and not berghain["closedTag"]
    assert philharmonie["lat"] == 52.5 and philharmonie["nameDe"] == ""  # gleicher Name: kein nameDe
    assert tresor["closedTag"] and tresor["closed"] == "2005" and tresor["kind"] == "nightclub" and tresor["name"] == "Tresor (alt)"


def test_incomplete_answer_is_an_error(monkeypatch):
    monkeypatch.setattr(overpass, "fetch_json", lambda *a, **k: {"elements": [], "remark": "runtime error: Query timed out"})
    with pytest.raises(RuntimeError):
        overpass.venues(box=[[1, 2], [3, 4]])


def test_search_box_is_limited_around_center():
    box = topic_places.search_box(None, (52.5, 13.4))
    assert box[0][0] < 52.5 < box[1][0] and box[1][0] - box[0][0] < 0.3
    huge = {"bounds": [[30.0, -10.0], [70.0, 40.0]]}
    assert topic_places.search_box(huge, (52.5, 13.4)) == box  # große Ausdehnung: höchstens ±15 km
    small = {"bounds": [[52.45, 13.3], [52.55, 13.5]]}
    assert topic_places.search_box(small, (52.5, 13.4)) == [[52.45, 13.3], [52.55, 13.5]]
    assert topic_places.search_box(small, (None, None)) == small["bounds"]


def test_refusal_is_reported_once_even_with_waiting_workers(monkeypatch, caplog):
    breaker.reset()
    try:
        for _ in range(4):  # vier Worker bekommen nacheinander 406
            breaker.trip("https://overpass-api.de/api/interpreter", "HTTP 406", overpass.REFUSED_PAUSE)
        assert sum("lehnt Anfragen ab" in r.getMessage() for r in caplog.records) == 1
    finally:
        breaker.reset()


def test_request_waiting_for_slot_checks_breaker_again(monkeypatch):
    from musiccrawler.sources import http
    breaker.reset()
    url = "https://overpass-api.de/api/interpreter"
    opened = []
    monkeypatch.setattr(http.urllib.request, "urlopen", lambda *a, **k: opened.append(1))

    class Slot:  # während des Wartens sperrt ein anderer Worker den Host
        def __enter__(self):
            breaker.trip(url, "HTTP 406", 60)

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(http.rate_limit, "slot", lambda u: Slot())
    try:
        with pytest.raises(breaker.SourceUnavailable):
            http.fetch(url)
        assert not opened
    finally:
        breaker.reset()


def test_refused_connection_trips_server_and_uses_fallback(monkeypatch):
    breaker.reset()
    asked = []

    def fake_fetch(url, **kwargs):
        breaker.check(url)
        asked.append(url)
        if "overpass-api.de" in url:  # IP-Sperre: Port 443 nimmt keine Verbindung an
            raise urllib.error.URLError(ConnectionRefusedError(61, "Connection refused"))
        return {"elements": []}

    monkeypatch.setattr(overpass, "fetch_json", fake_fetch)
    try:
        overpass.venues(box=[[0, 1], [2, 3]])
        overpass.venues(box=[[0, 1], [2, 3]])
        assert asked == [overpass.SERVERS[0], overpass.SERVERS[1], overpass.SERVERS[1]]
    finally:
        breaker.reset()


def test_timeout_tries_fallback_without_long_pause(monkeypatch):
    breaker.reset()
    asked = []

    def fake_fetch(url, **kwargs):
        asked.append(url)
        if "overpass-api.de" in url:
            raise TimeoutError("timed out")
        return {"elements": []}

    monkeypatch.setattr(overpass, "fetch_json", fake_fetch)
    try:
        overpass.venues(box=[[0, 1], [2, 3]])
        assert asked == list(overpass.SERVERS) and not breaker.is_open(overpass.SERVERS[0])
    finally:
        breaker.reset()
