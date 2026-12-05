import base64

import pytest

from musiccrawler.covers.thumbhash import image_thumb_hash, rgba_to_thumb_hash
from musiccrawler.export.thumb_hashes import ThumbHashSettings, add_thumb_hashes

Image = pytest.importorskip("PIL.Image")


def average_rgba(hash_bytes: bytes):
    """thumbHashToAverageRGBA aus der Referenz (evanw/thumbhash), zum Prüfen des Headers."""
    header = hash_bytes[0] | (hash_bytes[1] << 8) | (hash_bytes[2] << 16)
    l = (header & 63) / 63
    p = ((header >> 6) & 63) / 31.5 - 1
    q = ((header >> 12) & 63) / 31.5 - 1
    alpha = (hash_bytes[5] & 15) / 15 if header >> 23 else 1
    b = l - 2 / 3 * p
    r = (3 * l - b + q) / 2
    g = r - q
    clamp = lambda v: max(0.0, min(1.0, v))  # noqa: E731
    return clamp(r), clamp(g), clamp(b), alpha


def aspect_ratio(hash_bytes: bytes) -> float:
    """thumbHashToApproximateAspectRatio aus der Referenz."""
    has_alpha = hash_bytes[2] & 0x80
    landscape = hash_bytes[4] & 0x80
    lx = (5 if has_alpha else 7) if landscape else hash_bytes[3] & 7
    ly = hash_bytes[3] & 7 if landscape else (5 if has_alpha else 7)
    return lx / ly


def solid(w, h, rgba):
    return list(rgba) * (w * h)


def test_solid_colors_keep_average_color():
    for color in ((255, 0, 0, 255), (0, 0, 255, 255), (40, 200, 90, 255), (255, 255, 255, 255)):
        hash_bytes = rgba_to_thumb_hash(32, 32, solid(32, 32, color))
        assert len(hash_bytes) <= 30
        r, g, b, a = average_rgba(hash_bytes)
        assert (r, g, b) == pytest.approx(tuple(c / 255 for c in color[:3]), abs=0.04)
        assert a == 1


def test_aspect_ratio_and_alpha_flag():
    landscape = rgba_to_thumb_hash(100, 50, solid(100, 50, (10, 20, 30, 255)))
    assert aspect_ratio(landscape) == pytest.approx(2, rel=0.3)
    square = rgba_to_thumb_hash(100, 100, solid(100, 100, (10, 20, 30, 255)))
    assert aspect_ratio(square) == 1 and not square[2] & 0x80
    transparent = rgba_to_thumb_hash(20, 20, [0, 0, 0, 0] * 200 + [255, 255, 255, 255] * 200)
    assert transparent[2] & 0x80  # hasAlpha


def test_too_large_is_rejected():
    with pytest.raises(ValueError):
        rgba_to_thumb_hash(101, 10, solid(101, 10, (0, 0, 0, 255)))


def test_image_file_is_scaled_and_encoded(tmp_path):
    path = tmp_path / "cover.webp"
    Image.new("RGB", (400, 400), (200, 30, 30)).save(path, "WEBP")
    value = image_thumb_hash(path)
    r, g, b, _ = average_rgba(base64.b64decode(value))
    assert r > 0.7 and g < 0.2 and b < 0.2


def test_library_gets_thumb_hash_from_local_cover_and_cache(tmp_path, monkeypatch):
    settings = ThumbHashSettings(cache_file=str(tmp_path / "cache.json"), thumbs_dir=str(tmp_path / "thumb"),
                                 originals_dir=str(tmp_path / "org"))
    (tmp_path / "thumb" / "1979").mkdir(parents=True)
    Image.new("RGB", (400, 400), (0, 0, 200)).save(tmp_path / "thumb" / "1979" / "germs--gi.webp", "WEBP")
    (tmp_path / "org" / "1981").mkdir(parents=True)
    Image.new("RGB", (600, 600), (0, 200, 0)).save(tmp_path / "org" / "1981" / "wire--x.jpg", "JPEG")
    albums = [{"urlCover": "cover/1979/germs--gi.webp"}, {"urlCover": "cover/1981/wire--x.webp"},
              {"urlCover": "cover/1990/none--y.webp"}, {}]

    counts = add_thumb_hashes(albums, settings)
    assert counts == {"albums": 2, "computed": 2, "cached": 0, "missing": 2, "failed": 0, "skipped": 0}
    assert albums[0]["thumbHash"] and albums[1]["thumbHash"] and "thumbHash" not in albums[2]

    # zweiter Lauf: nichts neu rechnen
    import musiccrawler.export.thumb_hashes as module
    monkeypatch.setattr(module, "image_thumb_hash", lambda path: pytest.fail("sollte aus dem Cache kommen"))
    again = [{"urlCover": "cover/1979/germs--gi.webp"}, {"urlCover": "cover/1981/wire--x.webp"}]
    assert add_thumb_hashes(again, settings)["cached"] == 2
    assert again[0]["thumbHash"] == albums[0]["thumbHash"]


def test_new_hashes_in_one_process_with_broken_file(tmp_path):
    settings = ThumbHashSettings(cache_file=str(tmp_path / "cache.json"), thumbs_dir=str(tmp_path / "thumb"),
                                 originals_dir=str(tmp_path / "org"), workers=1)
    (tmp_path / "thumb" / "2000").mkdir(parents=True)
    Image.new("RGB", (50, 80), (10, 10, 10)).save(tmp_path / "thumb" / "2000" / "a--b.webp", "WEBP")
    (tmp_path / "thumb" / "2000" / "c--d.webp").write_bytes(b"kein Bild")
    albums = [{"urlCover": "cover/2000/a--b.webp"}, {"urlCover": "cover/2000/a--b.webp"}, {"urlCover": "cover/2000/c--d.webp"}]

    counts = add_thumb_hashes(albums, settings)
    assert (counts["computed"], counts["albums"], counts["failed"], counts["skipped"]) == (1, 2, 1, 0)
    assert albums[0]["thumbHash"] == albums[1]["thumbHash"] and "thumbHash" not in albums[2]
