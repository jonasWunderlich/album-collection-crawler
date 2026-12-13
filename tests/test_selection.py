from musiccrawler.core.library import normalize_album
from musiccrawler.enrich.selection import albums_to_enrich, plan_groups, sort_records


def album(**kw):
    base = {"albumArtist": ["A"], "title": "T", "releaseYear": "2001", "rating": "5", "addedDate": "2020-01-01 00:00:00"}
    return normalize_album({**base, **kw})


def test_sort_by_rating_then_artist():
    records = [album(albumArtist=["B"], rating="5"), album(albumArtist=["A"], rating="5"), album(rating="9", albumArtist=["C"])]
    assert [r["sort_artist"] for r in sort_records(records, "rating", "desc")] == ["C", "A", "B"]


def test_albums_to_enrich_is_unique_and_marks_years():
    owned_old = album(title="Old", releaseYear="1999", owned=True, rating="9")
    owned_new = album(title="New", releaseYear="2001", owned=True)
    pages_cfg = {"years": {"enabled": False}}
    groups = plan_groups([owned_old, owned_new], pages_cfg, only_year="2001")
    assert [(a["title"], on_year) for a, on_year in albums_to_enrich(groups)] == [("New", True)]

    groups = plan_groups([owned_old, owned_new], {})
    result = {a["title"]: on_year for a, on_year in albums_to_enrich(groups)}
    assert result == {"Old": True, "New": True}
    assert len(albums_to_enrich(groups)) == 2
