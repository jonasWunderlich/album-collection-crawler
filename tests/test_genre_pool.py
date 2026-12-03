from musiccrawler.core.genre_pool import GenrePool, pool_key
from musiccrawler.export.topic_places import scene
from musiccrawler.export.topics import _genre_links

ALBUMS = [
    {"genre": "Rock, Post-Punk, Hip-Hop", "style": ""},  # Post-Punk im Genre-Feld ist ein Style
    {"genre": ["Electronic"], "style": ["Drum n Bass", "Post-Punk", "Rock & Roll"]},
    {"genre": "Rock", "style": "Post Punk"},  # seltenere Schreibweise
]


def test_key_ignores_case_spacing_and_and():
    assert pool_key("Post Punk") == pool_key("post-punk") == pool_key("Post-Punk")
    assert pool_key("Drum & Bass") == pool_key("Drum and Bass") == pool_key("Drum n Bass") == pool_key("drum'n'bass")
    assert pool_key("Rock & Roll") == pool_key("rock and roll") == pool_key("Rock 'n' Roll")
    assert pool_key("Musique Concrète") == pool_key("musique concrete")


def test_match_uses_spelling_of_collection():
    pool = GenrePool.from_albums(ALBUMS)
    assert pool.match("post punk") == ("style", "Post-Punk")  # häufigste Schreibweise
    assert pool.match("Hip-Hop") == ("genre", "Hip Hop")
    assert pool.match("drum and bass") == ("style", "Drum n Bass")
    assert pool.match("rock 'n' roll") == ("style", "Rock & Roll")
    assert pool.match("electronic music") == ("genre", "Electronic")
    assert pool.match("rock music") == ("genre", "Rock")
    assert pool.match("Shoegaze") is None


def test_genres_are_only_main_genres_of_collection():
    pool = GenrePool.from_albums(ALBUMS)
    assert pool.match("Jazz") is None  # Hauptgenre, aber nicht in der Sammlung
    assert GenrePool(["Rock"], ["Jazz"]).match("jazz") is None  # ein Hauptgenre wird nie zum Style


def test_sort_splits_foreign_values():
    pool = GenrePool.from_albums(ALBUMS)
    assert pool.sort(["rock", "post punk", "Post-Punk", "dream pop", ""]) == (["Rock"], ["Post-Punk"], ["dream pop"])
    assert pool.verified(["hip-hop", "dream pop"]) == ([{"type": "genre", "name": "Hip Hop"}], ["dream pop"])


def test_wikidata_genres_are_linked_only_when_verified():
    pool = GenrePool.from_albums(ALBUMS)
    links, rest = _genre_links([{"en": "rock music"}, {"en": "post punk"}, {"en": "coldwave"}, {"de": "Drum and Bass"}], pool, "Post-Punk")
    assert links == [{"type": "genre", "name": "Rock"}, {"type": "style", "name": "Drum n Bass"}]  # sich selbst nicht
    assert rest == ["coldwave"]


def test_scene_genres_get_link_key():
    pool = GenrePool.from_albums(ALBUMS)
    data = {"scene": {"genres": [{"id": "Q1", "label": {"en": "post-punk"}}, {"id": "Q2", "label": {"en": "Madchester"}}],
                      "artists": [{"id": "Q5", "label": {"en": "Joy Division"}}]}}
    result = scene(data, pool)
    assert result["genres"][0] == {"name": "post-punk", "nameDe": "", "wikidata": "Q1", "type": "style", "key": "Post-Punk"}
    assert result["genres"][1]["key"] == "" and result["genres"][1]["type"] == ""
    assert result["artists"] == [{"name": "Joy Division", "nameDe": "", "wikidata": "Q5"}]
