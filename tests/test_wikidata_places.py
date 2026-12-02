from musiccrawler.sources import rate_limit, wikidata, wikidata_places


def capture_query(monkeypatch):
    queries = []
    monkeypatch.setattr(wikidata_places, "sparql", lambda q: queries.append(q) or [])
    return queries


def test_venues_query_starts_with_classes(monkeypatch):
    queries = capture_query(monkeypatch)
    wikidata_places.venues("Q64")
    query = queries[0]
    assert 'hint:Query hint:optimizer "None"' in query
    assert "geof:distance" not in query and "P131+" not in query  # beides lief in den Timeout
    assert query.index("VALUES ?class") < query.index("?item wdt:P31 ?type") < query.index("?item wdt:P131 wd:Q64")


def test_sparql_endpoint_runs_one_query_at_a_time():
    host = "query.wikidata.org"
    assert rate_limit._setting(host, rate_limit.HOST_MAX_PARALLEL, rate_limit.DEFAULT_MAX_PARALLEL) == 1
    assert rate_limit._setting(host, rate_limit.HOST_MIN_INTERVAL, 0) == 1.0
    assert rate_limit._setting("www.wikidata.org", rate_limit.HOST_MIN_INTERVAL, 0) == 0.2


def test_sparql_retries_once_and_waits_longer_than_server_limit():
    assert wikidata.SPARQL_TIMEOUT > 60
    assert wikidata.SPARQL_RETRY.attempts == 2  # höchstens ~2,5 min pro Abfrage, dann läuft der Lauf weiter
    assert wikidata.SPARQL_RETRY.wait_after_error(0) == 10
    assert wikidata.SPARQL_RETRY.retry_status(500) and not wikidata.SPARQL_RETRY.retry_status(400)


def test_scene_queries_have_fixed_order(monkeypatch):
    queries = capture_query(monkeypatch)
    wikidata_places.scene("Q30", "artists_country")
    query = queries[0]
    assert 'hint:Query hint:optimizer "None"' in query
    # Länder: erst die Klasse, dann das Land (nicht alle Einträge mit Herkunftsland USA)
    assert query.index("wdt:P279* wd:Q215380") < query.index("?item wdt:P495 wd:Q30")
    wikidata_places.scene("Q65", "artists_city")
    assert queries[1].index("?item wdt:P740 wd:Q65") < queries[1].index("wd:Q215380")
