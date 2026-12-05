"""US-Bundesstaat/kanadische Provinz aus Städtenamen (core/cities.py) und als Hinweis beim Zuordnen (enrich/topic_city.py)."""

from musiccrawler.core.cities import fix_library_cities, split_city
from musiccrawler.core.library import normalize_album
from musiccrawler.enrich import topic_city
from musiccrawler.enrich.topic_ids import city_key, collect_topics


def test_split_city():
    assert split_city("Chicago, IL") == ("Chicago", "IL")
    assert split_city("Chicago,IL") == ("Chicago", "IL")
    assert split_city("Toronto, ON", "CA") == ("Toronto", "ON")
    assert split_city("Chicago") == ("Chicago", "")
    assert split_city("Brooklyn, New York") == ("Brooklyn", "New York")
    assert split_city("London, Greater London", "UK") == ("London", "Greater London")
    assert split_city("London, UK") == ("London", "")  # Ländercode, kein state
    assert split_city("Washington, D.C.") == ("Washington", "D.C.")
    assert split_city("Frankfurt am Main") == ("Frankfurt am Main", "")
    assert split_city("Berlin, DE", "DE") == ("Berlin", "")  # Land des Albums, nicht Delaware
    assert split_city("Wilmington, DE", "US") == ("Wilmington", "DE")
    assert split_city("Chicago, IL", "UK") == ("Chicago", "IL")  # britische Band in Chicago


def test_same_city_with_and_without_state_shares_key():
    assert city_key("Chicago, IL", "US") == city_key("Chicago", "US") == ("Chicago, US", "Chicago")
    assert city_key("London, Greater London", "UK") == city_key("London", "UK") == ("London, UK", "London")


def test_fix_library_cities():
    albums = [{"city": "Portland, OR", "country": "US"}, {"city": "Berlin", "country": "DE"}, {"city": "Berlin, DE", "country": "DE"},
              {"city": "London, Greater London", "country": "UK"}]
    assert fix_library_cities(albums) == 3
    assert albums == [{"city": "Portland", "state": "OR", "country": "US"}, {"city": "Berlin", "country": "DE"}, {"city": "Berlin", "country": "DE"},
                      {"city": "London", "state": "Greater London", "country": "UK"}]


def test_normalize_album_keeps_state():
    album = normalize_album({"artist": "X", "title": "Y", "country": "US", "city": "Chicago, IL"})
    assert (album["city"], album["state"], album["raw"]["city"]) == ("Chicago", "IL", "Chicago, IL")


def test_collect_topics_state_from_raw_or_field():
    refs = collect_topics([{"country": "US", "city": "Portland, ME", "log_key": "a"}, {"country": "US", "city": "Portland", "state": "ME", "log_key": "b"},
                           {"country": "US", "city": "Portland", "log_key": "c"}], types=["city"])
    assert [(r.name, r.state, len(r.albums)) for r in refs] == [("Portland, US", "ME", 3)]


def _city(qid, description, sitelinks):
    return {"labels": {"en": {"value": "Portland"}}, "descriptions": {"en": {"value": description}},
            "claims": {"P625": [{"mainsnak": {"datavalue": {"value": {"latitude": 1.0, "longitude": 2.0}}}}]},
            "sitelinks": {f"w{i}": {} for i in range(sitelinks)}}


def test_choose_prefers_state_over_fame(monkeypatch):
    entities = {"Q6106": _city("Q6106", "largest city in Oregon, United States", 120),
                "Q49193": _city("Q49193", "city in and county seat of Cumberland County, Maine, United States", 60)}
    monkeypatch.setattr(topic_city.wikidata, "search", lambda name, lang="en", limit=10: [{"id": q} for q in entities])
    monkeypatch.setattr(topic_city.wikidata, "fetch_entities", lambda ids, props="": entities)
    assert topic_city.choose("Portland") == ("Q6106", "search")
    assert topic_city.choose("Portland", state="ME") == ("Q49193", "search")
    assert topic_city.choose("Portland", state="OR") == ("Q6106", "search")
    assert topic_city.choose("Portland", state="Multnomah County") == ("Q6106", "search")  # nennt keiner: Bekanntheit


def test_in_state_free_text():
    london = {"descriptions": {"en": {"value": "city in Greater London, England"}}}
    dc = {"descriptions": {"en": {"value": "capital city of the United States, D.C."}}}
    assert topic_city.in_state(london, "Greater London") and topic_city.in_state(dc, "D.C.")


def test_in_state_needs_whole_name():
    wv = {"descriptions": {"en": {"value": "city in West Virginia, United States"}}}
    ar = {"descriptions": {"en": {"value": "city in Arkansas, United States"}}}
    assert topic_city.in_state(wv, "WV") and not topic_city.in_state(wv, "VA")
    assert not topic_city.in_state(ar, "KS")


def test_recheck_when_state_hint_is_new():
    data = {"wikidata": {"matched_by": "search", "resolver": topic_city.RESOLVER_VERSION}}
    assert not topic_city.needs_recheck(data)
    assert topic_city.needs_recheck(data, "ME")
    data["wikidata"]["stateHint"] = "ME"
    assert not topic_city.needs_recheck(data, "ME")


def test_queries_get_city_and_state_separately(monkeypatch, tmp_path):
    from musiccrawler.core.entities import EntityStore
    from musiccrawler.enrich.topic import TopicEnricher, TopicSettings
    from musiccrawler.enrich.topic_ids import city_query

    ref = collect_topics([{"country": "UK", "city": "London, Greater London", "log_key": "a"}], types=["city"])[0]
    assert (ref.name, ref.city, ref.state, city_query(ref)) == ("London, UK", "London", "Greater London", "London")
    calls = []
    monkeypatch.setattr(topic_city, "choose", lambda name, country_qid="", state="": calls.append((name, state)) or ("", ""))
    enricher = TopicEnricher(TopicSettings.from_config({}), EntityStore(tmp_path), overrides={})
    monkeypatch.setattr(enricher, "_country_qid", lambda code: "")
    enricher._resolve_city(ref)
    assert calls == [("London", "Greater London")]


MARS = "http://www.wikidata.org/entity/Q111"


def _lisboa_fixtures():
    """Marskrater Lisboa (Label 'Lisboa', Mars-Koordinate) und Lissabon (en/de-Labels ohne 'Lisboa')."""
    crater = {"id": "Q3241578", "labels": {"en": {"value": "Lisboa"}}, "sitelinks": {f"w{i}": {} for i in range(8)},
              "descriptions": {"en": {"value": "crater on Mars"}},
              "claims": {"P376": [{"mainsnak": {"datavalue": {"value": {"id": "Q111"}}}}],
                         "P625": [{"mainsnak": {"datavalue": {"value": {"latitude": -71.2, "longitude": -147.7, "globe": MARS}}}}]}}
    lisbon = {"id": "Q597", "labels": {"en": {"value": "Lisbon"}, "de": {"value": "Lissabon"}},
              "sitelinks": {f"w{i}": {} for i in range(250)},
              "claims": {"P625": [{"mainsnak": {"datavalue": {"value": {
                  "latitude": 38.7167, "longitude": -9.1333, "globe": "http://www.wikidata.org/entity/Q2"}}}}]}}
    hits = [{"id": "Q3241578", "label": "Lisboa", "match": "Lisboa"}, {"id": "Q597", "label": "Lisbon", "match": "Lisboa"}]
    return {"Q3241578": crater, "Q597": lisbon}, hits


def test_coordinates_only_on_earth():
    entities, _ = _lisboa_fixtures()
    assert topic_city.wikidata.coordinates(entities["Q3241578"]) is None
    assert topic_city.wikidata.coordinates(entities["Q597"]) == (38.7167, -9.1333)
    no_globe = {"claims": {"P625": [{"mainsnak": {"datavalue": {"value": {"latitude": 1.0, "longitude": 2.0}}}}]}}
    assert topic_city.wikidata.coordinates(no_globe) == (1.0, 2.0)  # ohne globe-Angabe: Erde
    mars_globe_only = {"claims": {"P625": [{"mainsnak": {"datavalue": {"value": {"latitude": 1.0, "longitude": 2.0, "globe": MARS}}}}]}}
    assert topic_city.wikidata.coordinates(mars_globe_only) is None


def test_choose_lisboa_is_lisbon_not_mars_crater(monkeypatch):
    entities, hits = _lisboa_fixtures()
    monkeypatch.setattr(topic_city.wikidata, "search", lambda name, lang="en", limit=10: hits)
    monkeypatch.setattr(topic_city.wikidata, "fetch_entities", lambda ids, props="": entities)
    assert topic_city.choose("Lisboa") == ("Q597", "search")
    # nur der Krater gefunden: lieber gar keine Stadt als eine auf dem Mars
    monkeypatch.setattr(topic_city.wikidata, "search", lambda name, lang="en", limit=10: hits[:1])
    assert topic_city.choose("Lisboa") == ("", "")


def test_recheck_drops_mars_crater(monkeypatch, tmp_path):
    from musiccrawler.core.entities import EntityStore
    from musiccrawler.enrich.topic import TopicEnricher, TopicSettings

    ref = collect_topics([{"country": "PT", "city": "Lisboa", "log_key": "a"}], types=["city"])[0]
    enricher = TopicEnricher(TopicSettings.from_config({}), EntityStore(tmp_path), overrides={})
    monkeypatch.setattr(enricher, "_country_qid", lambda code: "")
    old = {"ids": {"wikidata": "Q3241578"}, "status": {"wikidata": "ok"}, "area": {"x": 1},
           "wikidata": {"matched_by": "search", "resolver": 2, "lat": -71.2, "lon": -147.7}}
    for found in ("Q597", ""):
        data = {k: (dict(v) if isinstance(v, dict) else v) for k, v in old.items()}
        monkeypatch.setattr(topic_city, "choose", lambda name, country_qid="", state="", q=found: (q, "search" if q else ""))
        assert topic_city.needs_recheck(data) and enricher._recheck_city(ref, data)
        assert "wikidata" not in data and "area" not in data and not data["ids"].get("wikidata") and data["status"] == {}
