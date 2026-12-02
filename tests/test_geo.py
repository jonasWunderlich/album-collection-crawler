from musiccrawler.core.geo import main_bounds, simplify, square_bounds, union
from musiccrawler.enrich import topic_area
from musiccrawler.sources import natural_earth, nominatim, wikidata


def _square(west, south, east, north):
    return [[[west, south], [east, south], [east, north], [west, north], [west, south]]]


def test_main_bounds_skips_far_away_parts():
    france = {"type": "MultiPolygon", "coordinates": [_square(-4.8, 42.3, 8.2, 51.1), _square(8.5, 41.4, 9.6, 43.0), _square(-54.6, 2.1, -51.6, 5.8)]}
    assert main_bounds(france) == [[41.4, -4.8], [51.1, 9.6]]  # mit Korsika, ohne Französisch-Guayana
    assert main_bounds(None) is None


def test_simplify_keeps_shape_small():
    ring = [[x / 100, 0.0] for x in range(0, 1001)] + [[10.0, 10.0], [0.0, 10.0], [0.0, 0.0]]
    outline = simplify({"type": "Polygon", "coordinates": [ring, _square(1, 1, 2, 2)[0]]})
    assert outline["type"] == "MultiPolygon"
    assert outline["coordinates"] == [[[[0.0, 0.0], [10.0, 0.0], [10.0, 10.0], [0.0, 10.0], [0.0, 0.0]]]]  # ohne Zwischenpunkte und Loch


def test_square_bounds_and_union():
    box = square_bounds(52.0, 13.0, 4.0)  # 2 x 2 km
    assert round(box[1][0] - box[0][0], 3) == round(2 / 111.32, 3)
    assert union([[1, 2], [3, 4]], None, [[0, 3], [2, 5]]) == [[0, 2], [3, 5]]


def test_natural_earth_index_uses_iso_eh_and_home_part():
    data = {"features": [
        {"properties": {"ISO_A2": "-99", "ISO_A2_EH": "FR", "ADMIN": "France", "SOVEREIGNT": "France", "NAME_EN": "France"}, "geometry": {"type": "Polygon"}},
        {"properties": {"ISO_A2": "-99", "ISO_A2_EH": "AU", "ADMIN": "Indian Ocean Territories", "SOVEREIGNT": "Australia"}, "geometry": {"type": "Polygon", "x": 1}},
        {"properties": {"ISO_A2": "AU", "ISO_A2_EH": "AU", "ADMIN": "Australia", "SOVEREIGNT": "Australia", "NAME_EN": "Australia"}, "geometry": {"type": "MultiPolygon"}},
        {"properties": {"ISO_A2": "-99", "ISO_A2_EH": "-99", "ADMIN": "Somaliland"}, "geometry": {"type": "Polygon"}},
    ]}
    index = natural_earth._index(data)
    assert set(index) == {"FR", "AU"} and index["AU"]["geometry"]["type"] == "MultiPolygon"


def test_nominatim_place():
    place = nominatim._place({"boundingbox": ["52.3", "52.7", "13.0", "13.8"], "osm_type": "relation", "osm_id": 62422,
                              "geojson": {"type": "Point", "coordinates": [13.4, 52.5]}})
    assert place == {"bounds": [[52.3, 13.0], [52.7, 13.8]], "geometry": None, "osm": "R62422"}


def test_city_area_prefers_osm_relation_then_wikidata_area(monkeypatch):
    entity = {"claims": {"P402": [{"mainsnak": {"datavalue": {"value": "62422"}}}],
                         "P2046": [{"mainsnak": {"datavalue": {"value": {"amount": "+891.1", "unit": "http://www.wikidata.org/entity/Q712226"}}}}]}}
    monkeypatch.setattr(wikidata, "fetch_entities", lambda ids, props="": {"Q64": entity})
    monkeypatch.setattr(nominatim, "lookup", lambda rel: {"bounds": [[52.34, 13.09], [52.68, 13.76]], "geometry": None, "osm": "R" + rel})
    monkeypatch.setattr(nominatim, "search", lambda *a: None)
    area = topic_area.city_area("Q64", "Berlin", "DE", (52.52, 13.38))
    assert area == {"bounds": [[52.34, 13.09], [52.68, 13.76]], "outline": None, "source": "openStreetMap", "osm": "R62422"}

    monkeypatch.setattr(nominatim, "lookup", lambda rel: None)
    area = topic_area.city_area("Q64", "Berlin", "DE", (52.52, 13.38))
    assert area["source"] == "wikidataArea" and area["bounds"][0][0] < 52.4 and area["bounds"][1][0] > 52.6
