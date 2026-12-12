from pathlib import Path

from musiccrawler.sources import bandcamp, reviews, wikipedia

PAGES = Path(__file__).parent / "fixtures" / "pages"


def test_wikipedia_url_and_sections():
    assert wikipedia.parse_url("https://en.wikipedia.org/wiki/GI_(album)") == ("en", "GI (album)")
    assert wikipedia.parse_url("https://de.wikipedia.org/wiki/Pink_Flag") == ("de", "Pink Flag")
    assert wikipedia.parse_url("https://example.org") is None
    text = "Intro text.\n\n== Background ==\nStory.\n\n=== Detail ===\nMore.\n\n== Critical reception ==\nGreat."
    sections = wikipedia.split_sections(text)
    assert sections[""] == "Intro text."
    assert "Detail" in sections["Background"]
    assert sections["Critical reception"] == "Great."


def test_bandcamp_album_page():
    details = bandcamp.parse_album_page((PAGES / "bandcamp_album.html").read_text(), "https://example.bandcamp.com/album/gi")
    assert details["about"] == "The only studio album."
    assert details["credits"] == "Produced by Joan Jett"
    assert details["tags"] == ["punk", "Los Angeles"]
    assert details["publisher"] == "Feeding Tube Records"
    assert details["tracks"][0] == {"position": 1, "title": "What We Do Is Secret", "duration": 41, "lyrics": "What we do is secret"}
    assert details["tracks"][1]["duration"] == 141
    assert details["album_id"] == 2497221679


def test_bandcamp_item_ids():
    video = '<meta property="og:video" content="https://bandcamp.com/EmbeddedPlayer/v=2/{}=123/size=large/">'
    assert bandcamp.parse_item_ids(video.format("album")) == {"album_id": 123}
    assert bandcamp.parse_item_ids(video.format("track")) == {"track_id": 123}
    props = '<meta name="bc-page-properties" content="{&quot;item_type&quot;:&quot;t&quot;,&quot;item_id&quot;:77}">'
    assert bandcamp.parse_item_ids(props + video.format("album")) == {"track_id": 77}
    assert bandcamp.parse_item_ids("<html></html>") == {}


def test_review_from_ld_json():
    review = reviews.parse_review_page((PAGES / "review_ldjson.html").read_text(), "https://www.pitchfork.com/reviews/albums/germs-gi/")
    assert review["source"] == "pitchfork.com"
    assert review["author"] == "Jane Doe"
    assert review["rating"] == "9.0" and review["rating_max"] == "10"
    assert review["text"] == "A furious & essential record."


def test_review_from_article_paragraphs():
    review = reviews.parse_review_page((PAGES / "review_article.html").read_text(), "https://magazine.example/review")
    assert review["title"] == "Review: (GI)"
    assert review["text"].startswith("This is the first paragraph")
    assert "Short." not in review["text"] and "Menu" not in review["text"]


def test_review_links_from_musicbrainz():
    group = {"relations": [
        {"type": "review", "url": {"resource": "https://pitchfork.com/reviews/albums/germs-gi/"}},
        {"type": "wikidata", "url": {"resource": "https://www.wikidata.org/wiki/Q1"}},
    ]}
    assert reviews.review_links(group) == ["https://pitchfork.com/reviews/albums/germs-gi/"]
