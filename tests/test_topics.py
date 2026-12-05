import pytest

from musiccrawler.core.entities import EntityStore
from musiccrawler.enrich import topic as module
from musiccrawler.enrich import topic_area, topic_places
from musiccrawler.enrich.topic import TopicEnricher, TopicSettings
from musiccrawler.enrich.topic_ids import collect_topics, flag, iso_code
from musiccrawler.export.topics import build_topics
from musiccrawler.enrich.step_status import today

ALBUMS = [
    {"albumArtist": ["Joy Division"], "title": "Closer", "publisher": ["Factory"], "genre": ["Rock"], "style": ["Post-Punk"],
     "country": "UK", "city": "Manchester", "releaseYear": "1980", "rating": "10", "popularity": 90, "log_key": "Joy Division - Closer"},
    {"albumArtist": ["The Fall"], "title": "Grotesque", "publisher": ["Rough Trade"], "genre": ["Rock"], "style": ["Post-Punk"],
     "country": "UK", "city": "Manchester", "releaseYear": "1980", "rating": "8", "popularity": 50, "log_key": "The Fall - Grotesque"},
    {"albumArtist": ["Happy Mondays"], "title": "Pills", "publisher": ["Factory"], "genre": ["Rock", "Electronic"], "style": ["Madchester", "Post-Punk"],
     "country": "UK", "city": "Manchester", "releaseYear": "1990", "rating": "7", "popularity": 70, "log_key": "Happy Mondays - Pills"},
    {"albumArtist": ["Germs"], "title": "(GI)", "publisher": ["Slash"], "genre": ["Rock"], "style": ["Punk"],
     "country": "US", "city": "Los Angeles, CA", "releaseYear": "1979", "rating": "9", "popularity": None, "log_key": "Germs - (GI)"},
    {"albumArtist": ["X"], "title": "Los Angeles", "publisher": ["Slash"], "genre": ["Rock"], "style": ["Punk"],
     "country": "US", "city": "Los Angeles", "releaseYear": "1980", "rating": "", "log_key": "X - Los Angeles"},
]


def test_codes_and_flags():
    assert iso_code("UK") == "GB" and iso_code("de") == "DE" and iso_code("Europe") == ""
    assert flag("GB") == "🇬🇧" and flag("") == ""


def test_collect_topics_merges_city_spellings():
    refs = {(r.type, r.name): r for r in collect_topics(ALBUMS)}
    la = refs[("city", "Los Angeles, US")]
    assert la.raw == ["Los Angeles, CA", "Los Angeles"] and la.country == "US" and len(la.albums) == 2
    assert la.state == "CA"
    assert len(refs[("style", "Post-Punk")].albums) == 3
    assert ("country", "UK") in refs and ("genre", "Electronic") in refs
    assert [r.name for r in collect_topics(ALBUMS, ["city"], ["Manchester"])] == ["Manchester, UK"]


@pytest.fixture
def sources(monkeypatch):
    calls = []
    entities = {
        "Q1": {"labels": {"en": {"value": "post-punk"}, "de": {"value": "Post-Punk"}}, "descriptions": {"en": {"value": "genre of rock music"}},
               "claims": {"P571": [{"mainsnak": {"datavalue": {"value": {"time": "+1977-00-00T00:00:00Z", "precision": 9}}}}],
                          "P495": [{"mainsnak": {"datavalue": {"value": {"id": "Q145"}}}}],
                          "P279": [{"mainsnak": {"datavalue": {"value": {"id": "Q3071"}}}}]},
               "sitelinks": {"enwiki": {"url": "https://en.wikipedia.org/wiki/Post-punk"}}},
        "Q145": {"labels": {"en": {"value": "United Kingdom"}}, "claims": {"P297": [{"mainsnak": {"datavalue": {"value": "GB"}}}],
                 "P625": [{"mainsnak": {"datavalue": {"value": {"latitude": 54.6, "longitude": -2.0}}}}]}},
        "Q3071": {"labels": {"en": {"value": "punk rock"}}, "claims": {}},
        "Q9": {"labels": {"en": {"value": "Coldwave"}}, "claims": {}},
        "Q18125": {"labels": {"en": {"value": "Manchester"}}, "descriptions": {"en": {"value": "city in England"}},
                   "claims": {"P625": [{"mainsnak": {"datavalue": {"value": {"latitude": 53.48, "longitude": -2.24}}}}],
                              "P17": [{"mainsnak": {"datavalue": {"value": {"id": "Q145"}}}}],
                              "P982": [{"mainsnak": {"datavalue": {"value": "mb-area-manchester"}}}]},
                   "sitelinks": {"enwiki": {"url": "https://en.wikipedia.org/wiki/Manchester"}}},
        "Q65": {"labels": {"en": {"value": "Los Angeles"}}, "claims": {"P625": [{"mainsnak": {"datavalue": {"value": {"latitude": 34.05, "longitude": -118.24}}}}],
                                                                        "P17": [{"mainsnak": {"datavalue": {"value": {"id": "Q30"}}}}]}},
        "Q99": {"labels": {"en": {"value": "Manchester"}}, "claims": {"P625": [{"mainsnak": {"datavalue": {"value": {"latitude": 42.9, "longitude": -71.4}}}}],
                                                                       "P17": [{"mainsnak": {"datavalue": {"value": {"id": "Q30"}}}}]}},
    }
    monkeypatch.setattr(module.musicbrainz, "all_genres", lambda: [{"id": "mb-pp", "name": "post-punk"}])
    monkeypatch.setattr(module.wikidata, "find_by_property", lambda prop, value: {("P8052", "mb-pp"): "Q1", ("P297", "GB"): "Q145"}.get((prop, value), ""))
    monkeypatch.setattr(module.wikidata, "search", lambda name, lang="en", limit=7: [{"id": q, "label": name, "description": ""}
                                                                               for q in (["Q65"] if name == "Los Angeles" else ["Q99", "Q18125"])])
    monkeypatch.setattr(module.wikidata, "fetch_entities", lambda ids, props="": {i: entities[i] for i in ids if i in entities})
    monkeypatch.setattr(module.wikidata, "subclasses", lambda qid, limit=50: ["Q9"])
    monkeypatch.setattr(topic_places.wikidata_places, "scene", lambda qid, name, limit=15: calls.append(name) or ([{"id": "Q5", "label": {"en": "Joy Division"}, "sitelinks": 60}] if name.startswith("artists") else []))

    def osm(osm_id, name, lat, lon, kind="music_venue", closed_tag=False, opened="", closed="", wikidata="", name_de=""):
        return {"osm": osm_id, "name": name, "nameDe": name_de, "lat": lat, "lon": lon, "kind": kind, "closedTag": closed_tag,
                "opened": opened, "closed": closed, "wikidata": wikidata, "website": ""}
    monkeypatch.setattr(topic_places.overpass, "venues", lambda relation="", box=None: calls.append(("overpass", relation, box)) or [
        osm("W1", "The Haçienda", 53.4741, -2.2457, "nightclub", closed_tag=True, opened="1982", wikidata="Q1033"),
        osm("N7", "Manchester Academy", 53.4645, -2.2319, opened="1990", name_de="Manchester Akademie"),
        osm("N8", "Far Away Hall", 51.5, -0.12),
        osm("N9", "Band on the Wall", 53.4855, -2.2364),
    ])
    monkeypatch.setattr(topic_places.musicbrainz, "area_places", lambda area: [
        {"id": "mb-hac", "name": "The Hacienda", "type": "Club", "lat": 53.4741, "lon": -2.2457, "opened": "1982", "closed": "", "ended": True, "wikidata": "Q1033"},
        {"id": "mb-ruby", "name": "Russell Club", "type": "Venue", "lat": 53.465, "lon": -2.25, "opened": "1978", "closed": "", "ended": True, "wikidata": ""},
    ] if area == "mb-area-manchester" else [])

    def article(lang, title):
        calls.append((lang, title))
        if title in ("Post-punk", "Manchester"):
            return {"lang": lang, "title": title, "url": f"https://{lang}.wikipedia.org/wiki/{title}", "summary": "Kurz.", "text": "Kurz.\n\nLang.", "image": "", "license": "CC BY-SA 4.0"}
        if title == "Music of Manchester":
            return {"lang": "en", "title": title, "url": "https://en.wikipedia.org/wiki/Music_of_Manchester", "summary": "Factory, Hacienda.", "text": "Factory, Hacienda. Madchester.", "image": "", "license": "CC BY-SA 4.0"}
        return None
    monkeypatch.setattr(module.wikipedia, "fetch_article", article)
    monkeypatch.setattr(module.lastfm, "api_key", lambda: "")
    monkeypatch.setattr(module.discogs, "count_releases", lambda kind, name: 12345)
    monkeypatch.setattr(module, "fetch_bytes_or_none", lambda url, timeout=15: None)

    # Großbritannien: Hauptinsel, Nordirland (nah) und ein weit entferntes Überseegebiet
    gb = {"type": "MultiPolygon", "coordinates": [
        [[[-5.7, 50.0], [1.8, 51.0], [-1.8, 58.6], [-5.0, 58.6], [-5.7, 50.0]]],
        [[[-8.2, 54.0], [-5.4, 54.0], [-5.4, 55.3], [-8.2, 55.3], [-8.2, 54.0]]],
        [[[-61.0, -51.0], [-58.0, -51.0], [-58.0, -52.0], [-61.0, -52.0], [-61.0, -51.0]]],
    ]}
    monkeypatch.setattr(topic_area.natural_earth, "country", lambda iso, cache_dir: {"name": "UK", "wikidata": "Q145", "geometry": gb} if iso == "GB" else None)
    manchester = {"type": "Polygon", "coordinates": [[[-2.32, 53.40], [-2.15, 53.40], [-2.15, 53.54], [-2.32, 53.54], [-2.32, 53.40]]]}
    monkeypatch.setattr(topic_area.nominatim, "lookup", lambda relation: None)
    monkeypatch.setattr(topic_area.nominatim, "search", lambda name, iso="", qid="": calls.append(("nominatim", name, iso, qid)) or (
        {"bounds": [[53.40, -2.32], [53.54, -2.15]], "geometry": manchester, "osm": "R146656"} if qid == "Q18125" else None))
    return calls


def test_enrich_style_and_city(tmp_path, sources):
    store = EntityStore(tmp_path)
    enricher = TopicEnricher(TopicSettings.from_config({}), store, overrides={})
    refs = {(r.type, r.name): r for r in collect_topics(ALBUMS)}

    assert enricher.enrich(refs[("style", "Post-Punk")])
    style = store.load("style", "Post-Punk")
    assert style["wikidata"]["id"] == "Q1" and style["wikidata"]["matched_by"] == "musicbrainz"
    assert style["wikidata"]["inception"] == "1977" and style["wikidata"]["origin"] == ["GB"]
    assert style["wikidata"]["parents"] == [{"en": "punk rock"}] and style["wikidata"]["subgenres"] == [{"en": "Coldwave"}]
    assert style["discogs"] == {"url": "https://www.discogs.com/style/post-punk", "releases": 12345}
    assert style["status"]["scene"] if "scene" in style["status"] else True
    assert "scene" not in style["status"]  # nur für Orte

    assert enricher.enrich(refs[("city", "Manchester, UK")])
    city = store.load("city", "Manchester, UK")
    assert city["wikidata"]["id"] == "Q18125"  # das Manchester in GB, nicht das in New Hampshire
    assert (city["wikidata"]["lat"], city["wikidata"]["lon"], city["wikidata"]["countryIso"]) == (53.48, -2.24, "GB")
    assert any(t.get("kind") == "music" and t["title"] == "Music of Manchester" for t in city["texts"])
    assert city["scene"]["artists"][0]["label"] == {"en": "Joy Division"}
    assert "lastfm" not in city["status"] and "discogs" not in city["status"]

    venues = {v["name"]: v for v in city["venues"]}
    assert set(venues) == {"The Haçienda", "Manchester Academy", "Band on the Wall", "Russell Club"}  # London-Treffer fällt raus
    hacienda = venues["The Haçienda"]
    assert hacienda["historic"] and hacienda["musicbrainz"] == "mb-hac" and hacienda["type"] == "Club" and hacienda["osm"] == "W1"
    assert hacienda["closed"] == "?" and hacienda["sources"] == ["openStreetMap", "musicbrainz"]
    assert not venues["Manchester Academy"]["historic"] and venues["Manchester Academy"]["nameDe"] == "Manchester Akademie"
    assert venues["Russell Club"]["historic"] and venues["Russell Club"]["closed"] == "?" and venues["Russell Club"]["sources"] == ["musicbrainz"]
    assert city["venues"][0]["name"] == "The Haçienda"  # bekannte Orte zuerst
    assert ("overpass", "R146656", None) in sources  # über die Stadtrelation aus dem Schritt "area"
    assert city["venuesVersion"] == 2

    assert city["area"]["source"] == "openStreetMap" and city["area"]["osm"] == "R146656"
    assert ("nominatim", "Manchester", "GB", "Q18125") in sources

    assert not enricher.enrich(refs[("city", "Manchester, UK")])  # alles erledigt


def test_override_skips_search(tmp_path, sources):
    store = EntityStore(tmp_path)
    enricher = TopicEnricher(TopicSettings.from_config({}), store, overrides={"style": {"Madchester": ""}})
    ref = next(r for r in collect_topics(ALBUMS, ["style"]) if r.name == "Madchester")
    enricher.enrich(ref)
    assert store.load("style", "Madchester")["status"]["wikidata"]["status"] == "not_found"


def test_build_topics(tmp_path, sources):
    store = EntityStore(tmp_path)
    enricher = TopicEnricher(TopicSettings.from_config({}), store, overrides={})
    for ref in collect_topics(ALBUMS):
        enricher.enrich(ref)
    store.save_index()
    topics = build_topics(ALBUMS, EntityStore(tmp_path), image_prefix="entities")

    manchester = next(c for c in topics["city"] if c["name"] == "Manchester")
    assert manchester["key"] == "Manchester, UK" and manchester["country"] == "UK" and manchester["lat"] == 53.48
    assert manchester["albums"] == 3 and manchester["artists"] == 3 and manchester["myRating"] == 8.3
    assert manchester["styles"][0] == {"name": "Post-Punk", "albums": 3, "share": 1.0}
    assert {"name": "Madchester", "albums": 1, "share": 0.333} in manchester["styles"]
    assert manchester["about"][0]["musicHistory"] and manchester["about"][0]["title"] == "Music of Manchester"
    assert manchester["about"][1]["text"] == "Kurz."  # Hauptartikel nur als Zusammenfassung
    assert manchester["scene"]["artists"] == [{"name": "Joy Division", "nameDe": "", "wikidata": "Q5"}]
    assert manchester["topLabels"][0] == {"name": "Factory", "albums": 2, "share": 0.667}
    assert manchester["countryIso"] == "GB" and manchester["share"] == round(3 / len(ALBUMS), 4)
    hacienda = next(v for v in manchester["venues"] if v["name"] == "The Haçienda")
    assert hacienda == {"name": "The Haçienda", "nameDe": "", "lat": 53.4741, "lon": -2.2457, "opened": "1982", "closed": "?",
                        "historic": True, "type": "Club", "osm": "W1", "wikidata": "Q1033", "musicbrainz": "mb-hac"}
    assert manchester["bounds"] == [[53.4, -2.32], [53.54, -2.15]] and manchester["boundsSource"] == "openStreetMap"
    assert manchester["outline"]["type"] == "MultiPolygon"
    assert manchester["decades"] == {"1980s": 2, "1990s": 1} and manchester["popularity"] == 70

    la = next(c for c in topics["city"] if c["name"] == "Los Angeles")
    assert la["raw"] == ["Los Angeles, CA", "Los Angeles"] and la["albums"] == 2 and la["state"] == "CA"

    uk = next(c for c in topics["country"] if c["code"] == "UK")
    assert uk["iso"] == "GB" and uk["flag"] == "🇬🇧" and uk["cities"] == [{"name": "Manchester", "key": "Manchester, UK", "country": "UK", "lat": 53.48, "lon": -2.24, "albums": 3, "share": 1.0}]
    assert uk["bounds"] == [[50.0, -8.2], [58.6, 1.8]] and uk["boundsSource"] == "naturalEarth"  # ohne die Falklandinseln
    assert len(uk["outline"]["coordinates"]) == 3  # der Umriss ist vollständig

    us = next(c for c in topics["country"] if c["code"] == "US")
    assert us["boundsSource"] == "collection" and us["outline"] is None  # ohne Natural-Earth-Eintrag wie bisher
    assert uk["typicalStyles"] == [{"name": "Post-Punk", "albums": 3, "lift": 1.7}]

    post_punk = next(s for s in topics["style"] if s["name"] == "Post-Punk")
    # Über-/Untergenres nur verlinkt, wenn es sie in der Sammlung gibt; sonst nur als Text
    assert post_punk["parentGenres"] == [] and post_punk["otherParentGenres"] == ["punk rock"]
    assert post_punk["subgenres"] == [] and post_punk["otherSubgenres"] == ["Coldwave"]
    assert post_punk["origin"] == {"year": "1977", "countries": ["GB"]} and post_punk["discogsReleases"] == 12345
    assert post_punk["relatedStyles"] == [{"name": "Madchester", "albums": 1, "share": 0.333}]
    assert post_punk["genres"][0]["name"] == "Rock" and post_punk["countries"] == [{"code": "UK", "albums": 3, "share": 1.0}]
    assert {"portal": "discogs", "url": "https://www.discogs.com/style/post-punk"} in post_punk["links"]

    rock = next(g for g in topics["genre"] if g["name"] == "Rock")
    assert rock["albums"] == 5 and rock["styles"][0]["name"] == "Post-Punk" and "relatedStyles" not in rock
    assert "typicalStyles" in rock and rock["cities"][0]["country"] == "UK"
    assert len(rock["topArtists"]) == 5  # Genres bekommen längere Listen als Styles, Länder und Städte

    from musiccrawler.export.topic_stats import ListLimits, limits_from_config
    short = build_topics(ALBUMS, EntityStore(tmp_path), types=("genre", "style"),
                         limits={"genre": ListLimits(max_styles=1, max_artists=2, max_cities=1)})
    short_rock = next(g for g in short["genre"] if g["name"] == "Rock")
    assert len(short_rock["styles"]) == 1 and len(short_rock["topArtists"]) == 2 and len(short_rock["cities"]) == 1
    limits = limits_from_config({"genre": {"max_styles": 0}, "style": {"max_artists": 3}})
    assert limits["genre"].max_styles == 0 and limits["genre"].max_artists == 50 and limits["style"].max_artists == 3
    assert limits["genre"].max_countries == 0 and limits["genre"].max_cities == 0  # Genres: alle Länder und Städte


def test_build_world(tmp_path, sources):
    from musiccrawler.export.world import WorldSettings, build_world

    store = EntityStore(tmp_path)
    enricher = TopicEnricher(TopicSettings.from_config({}), store, overrides={})
    for ref in collect_topics(ALBUMS):
        enricher.enrich(ref)
    store.save_index()
    topics = build_topics(ALBUMS, EntityStore(tmp_path), types=("country", "city"))
    world = build_world(ALBUMS, topics)

    assert world["totals"] == {"albums": 5, "artists": 5, "labels": 3, "countries": 2, "cities": 2, "firstYear": "1979",
                               "lastYear": "1990", "myRating": 8.5, "popularity": 70, "decades": {"1970s": 1, "1980s": 3, "1990s": 1}}
    uk = world["countries"][0]
    assert uk["code"] == "UK" and uk["iso"] == "GB" and uk["albums"] == 3 and uk["share"] == 0.6 and uk["cities"] == 1
    assert uk["bounds"] == [[50.0, -8.2], [58.6, 1.8]] and "outline" not in uk and "about" not in uk
    assert world["cities"][0] == {"key": "Manchester, UK", "name": "Manchester", "country": "UK", "lat": 53.48, "lon": -2.24, "albums": 3, "share": 0.6}
    assert [c["key"] for c in world["cities"]] == ["Manchester, UK", "Los Angeles, US"]
    assert world["genres"] == [{"name": "Rock", "albums": 5, "share": 1.0}, {"name": "Electronic", "albums": 1, "share": 0.2}]
    assert world["styles"][0] == {"name": "Post-Punk", "albums": 3, "share": 0.6}
    assert world["labels"][:2] == [{"name": "Factory", "albums": 2, "share": 0.4}, {"name": "Slash", "albums": 2, "share": 0.4}]
    assert len(build_world(ALBUMS, topics, WorldSettings(max_styles=2))["styles"]) == 2
    assert WorldSettings.from_config({"max_cities": 0}).max_cities == 0


def test_build_world_limits_cities():
    from musiccrawler.export.world import WorldSettings, build_world

    cities = [{"key": f"C{i}", "name": f"C{i}", "country": "DE", "lat": 50.123 + i, "lon": 8.456, "albums": 10 - i} for i in range(5)]
    cities.insert(1, {"key": "Ohne", "name": "Ohne", "country": "DE", "lat": None, "lon": None, "albums": 9})  # ohne Koordinaten nicht einzeichnen
    world = build_world(ALBUMS, {"country": [], "city": cities}, WorldSettings(max_cities=3))
    assert [c["key"] for c in world["cities"]] == ["C0", "C1", "C2"] and world["cities"][0]["lat"] == 50.12
    assert world["totals"]["cities"] == 6
    assert len(build_world(ALBUMS, {"city": cities}, WorldSettings(max_cities=0))["cities"]) == 5


def _place(label, country, sitelinks, aliases=()):
    return {"labels": {"en": {"value": label}}, "aliases": {"en": [{"value": a} for a in aliases]},
            "sitelinks": {f"wiki{i}": {} for i in range(sitelinks)},
            "claims": {"P625": [{"mainsnak": {"datavalue": {"value": {"latitude": 1.0, "longitude": 2.0}}}}],
                       "P17": [{"mainsnak": {"datavalue": {"value": {"id": country}}}}]}}


PLACES = {
    "Q3130": _place("Sydney", "Q408", 200),                       # Australien
    "Q1": _place("Sydney", "Q16", 30),                            # Nova Scotia, Kanada
    "Q2": _place("Sydney Opera House", "Q408", 150),             # Name passt nicht
    "Q220": _place("Rome", "Q38", 250, aliases=["Roma"]),        # Italien
    "Q3": _place("Roma", "Q218", 20),                             # Gemeinde in Rumänien
    "Q18125": _place("Manchester", "Q145", 150),
    "Q99": _place("Manchester", "Q30", 80),
}


@pytest.fixture
def places(monkeypatch):
    from musiccrawler.enrich import topic_city
    hits = {"Sydney": ["Q1", "Q2", "Q3130"], "Roma": ["Q3", "Q220"], "Manchester": ["Q99", "Q18125"]}
    monkeypatch.setattr(topic_city.wikidata, "search", lambda name, lang="en", limit=7: [{"id": q, "label": name, "description": ""} for q in hits.get(name, [])])
    monkeypatch.setattr(topic_city.wikidata, "fetch_entities", lambda ids, props="": {i: PLACES[i] for i in ids if i in PLACES})
    return topic_city


def test_city_prefers_known_place_country_only_a_hint(places):
    assert places.choose("Sydney", "Q16") == ("Q3130", "search")   # kanadische Band nimmt in Sydney auf
    assert places.choose("Roma", "Q218") == ("Q220", "search")     # rumänische Band in Rom
    assert places.choose("Manchester", "Q145") == ("Q18125", "search")
    assert places.choose("Manchester", "Q30")[0] == "Q99"         # gleich bekannt genug: Land entscheidet
    assert places.choose("Atlantis", "") == ("", "")


def test_old_city_match_is_redone_once(tmp_path, places, monkeypatch):
    store = EntityStore(tmp_path)
    store.save("city", "Sydney, CA", {"name": "Sydney, CA", "type": "city", "raw": ["Sydney"], "album_count": 1, "country": "CA",
                                       "ids": {"wikidata": "Q1"}, "wikidata": {"id": "Q1", "matched_by": "search", "lat": 46.1, "lon": -60.2},
                                       "venues": [{"name": "Falsch"}], "status": {"wikidata": {"status": "found", "date": "2026-12-01"}}})
    store.save_index()
    enricher = TopicEnricher(TopicSettings.from_config({}).adjusted(only_steps=["wikidata"]), store, overrides={})
    monkeypatch.setattr(enricher, "_country_qid", lambda code: "Q16")
    monkeypatch.setattr(module.wikidata, "fetch_entities", lambda ids, props="": {i: PLACES[i] for i in ids if i in PLACES})
    ref = next(r for r in collect_topics([{"country": "CA", "city": "Sydney", "log_key": "a"}], ["city"]))
    assert enricher.enrich(ref)
    city = store.load("city", "Sydney, CA")
    assert city["ids"]["wikidata"] == "Q3130" and city["wikidata"]["resolver"] == places.RESOLVER_VERSION and "venues" not in city
    assert not enricher.enrich(ref)  # nur einmal


def test_old_wikidata_venues_are_fetched_again_once(tmp_path):
    store = EntityStore(tmp_path)
    enricher = TopicEnricher(TopicSettings.from_config({}), store, overrides={})
    ref = next(r for r in collect_topics(ALBUMS, ["city"]) if r.name == "Manchester, UK")
    fresh = {"status": {"venues": {"status": "found", "checked": today()}}}
    assert "venues" in enricher.due_steps(ref, fresh)  # Konzertorte noch aus Wikidata
    assert "venues" not in enricher.due_steps(ref, {**fresh, "venuesVersion": topic_places.VERSION})
    assert "venues" not in TopicEnricher(TopicSettings.from_config({}).adjusted(only_steps=["area"]), store, overrides={}).due_steps(ref, fresh)


def test_topic_phases_split_genres_from_places():
    from musiccrawler.enrich.topic_ids import TopicRef
    from musiccrawler.enrich.topic_phase import split_topic_phases

    refs = [TopicRef(type=t, name=n) for t, n in (("city", "Manchester, UK"), ("genre", "Rock"), ("style", "Post-Punk"), ("country", "UK"))]
    phases = [(name, [ref.type for ref in phase_refs]) for name, phase_refs in split_topic_phases(refs)]
    assert phases == [("Genres & Styles", ["genre", "style"]), ("Länder & Städte", ["city", "country"])]
    assert [name for name, _ in split_topic_phases(refs[:1])] == ["Länder & Städte"]
