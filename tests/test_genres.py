from musiccrawler.core.genre_pool import GenrePool
from musiccrawler.core.genres import DISCOGS_GENRES, fix_album_genres, main_genres, sort_genres, split_tags
from musiccrawler.enrich.topic_ids import album_topics
from musiccrawler.export.album_artists import genres_styles_tags
from musiccrawler.export.entities import export_entity


def test_fifteen_main_genres():
    assert len(DISCOGS_GENRES) == 15


def test_spellings_are_normalized():
    assert main_genres("pop") == ["Pop"]
    assert main_genres("folk, World, & Country") == ["Folk, World, & Country"]
    assert main_genres("Folk, World & Country") == ["Folk, World, & Country"]
    assert main_genres("Hip-Hop") == ["Hip Hop"]
    assert main_genres("Non-music") == ["Non-Music"]
    assert main_genres("Jazz/Pop") == ["Jazz", "Pop"]
    assert main_genres("Folk") == []
    assert main_genres("Ethiopian Jazz") == []


def test_non_genres_become_styles():
    genres, styles = sort_genres(["Rock", "rock", "Deutscher Indie", "Ambient"], ["Punk", "Ambient"])
    assert genres == ["Rock"]
    assert styles == ["Punk", "Ambient", "Deutscher Indie"]


def test_string_values_keep_folk_world_country_together():
    assert sort_genres("Folk, World, & Country", "") == (["Folk, World, & Country"], [])
    assert sort_genres("Rock, Indie", "Punk") == (["Rock"], ["Punk", "Indie"])


def test_fix_album_keeps_list_format():
    album = {"genre": ["Electronic", "Experimental"], "style": ["Techno"]}
    assert fix_album_genres(album)
    assert album == {"genre": ["Electronic"], "style": ["Techno", "Experimental"]}
    assert not fix_album_genres(album)
    assert not fix_album_genres({"title": "ohne Genre"})


def test_topics_use_sorted_genres():
    topics = album_topics({"genre": ["Rock", "Polynesian Music"], "style": ["Exotica"]})
    assert [k for k, _ in topics["genre"]] == ["Rock"]
    assert [k for k, _ in topics["style"]] == ["Exotica", "Polynesian Music"]


def test_musicbrainz_genres_only_from_collection():
    albums = [{"genre": ["Rock", "Indie"], "style": ["Punk"]}]
    pool = GenrePool.from_albums(albums + [{"genre": "Rock", "style": "Post-Punk"}])
    result = genres_styles_tags(albums, ["post punk", "jazz", "punk", "rock"], ["seen live"], pool)
    # post punk -> Post-Punk (Schreibweise der Sammlung), jazz ist nicht in der Sammlung -> nur Text bei den Tags
    assert result == {"genres": ["Rock"], "styles": ["Punk", "Indie", "Post-Punk"], "tags": ["seen live", "jazz"]}


def test_entity_export_sorts_musicbrainz_genres():
    pool = GenrePool(["Rock"], ["Post-Punk"])
    data = {"musicbrainz": {"genres": ["rock", "Post Punk", "hardcore punk"], "tags": ["seen live"]}, "images": []}
    exported = export_entity(data, "x", "full", pool)
    assert exported["musicbrainz"]["genres"] == ["Rock"]
    assert exported["musicbrainz"]["styles"] == ["Post-Punk"]
    assert exported["musicbrainz"]["tags"] == ["seen live", "hardcore punk"]


def test_split_tags():
    assert split_tags(["rock", "hardcore punk"]) == (["Rock"], ["hardcore punk"])
