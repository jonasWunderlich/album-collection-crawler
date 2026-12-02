from musiccrawler.sources import rate_limit, wikidata, wikidata_places


def capture_query(monkeypatch):
    queries = []
    monkeypatch.setattr(wikidata_places, "sparql", lambda q: queries.append(q) or [])
    return queries


def test_venues_with_center_search_by_distance(monkeypatch):
    queries = capture_query(monkeypatch)
    wikidata_places.venues("Q64", (52.52, 13.405), 40)
    query = queries[0]
    assert 'hint:Query hint:optimizer "None"' in query
    assert 'geof:distance(?where, "Point(13.405 52.52)"^^geo:wktLiteral) <= 40' in query
    assert "P131+" not in query
    # feste Reihenfolge: Klassen -> Einträge -> Ort
    assert query.index("VALUES ?class") < query.index("?item wdt:P31 ?type") < query.index("geof:distance")


def test_venues_without_center_use_admin_territory(monkeypatch):
    queries = capture_query(monkeypatch)
    wikidata_places.venues("Q64", (None, None))
    assert "?item wdt:P131+ wd:Q64" in queries[0] and "geof:distance" not in queries[0]
    assert queries[0].index("?item wdt:P31 ?type") < queries[0].index("P131+")


def test_sparql_endpoint_runs_one_query_at_a_time():
    host = "query.wikidata.org"
    assert rate_limit._setting(host, rate_limit.HOST_MAX_PARALLEL, rate_limit.DEFAULT_MAX_PARALLEL) == 1
    assert rate_limit._setting(host, rate_limit.HOST_MIN_INTERVAL, 0) == 1.0
    assert rate_limit._setting("www.wikidata.org", rate_limit.HOST_MIN_INTERVAL, 0) == 0.2


def test_sparql_retries_timeouts_and_waits_longer_than_server_limit():
    assert wikidata.SPARQL_TIMEOUT > 60
    assert wikidata.SPARQL_RETRY.attempts == 3
    assert [wikidata.SPARQL_RETRY.wait_after_error(a) for a in (0, 1)] == [20, 60]
    assert wikidata.SPARQL_RETRY.retry_status(500) and not wikidata.SPARQL_RETRY.retry_status(400)
