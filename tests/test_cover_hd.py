import os

import pytest
from PIL import Image

from musiccrawler.covers.hd import CoverHdSettings, avif_supported, build_cover_hd, find_sources, target_for

pytestmark = pytest.mark.skipif(not avif_supported(), reason="Pillow ohne AVIF")


def _settings(tmp_path):
    return CoverHdSettings(source_dir=str(tmp_path / "org"), out_dir=str(tmp_path / "hd"), workers=1)


def _jpg(path, color=(200, 40, 40)):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (64, 64), color).save(path, "JPEG")


def test_converts_and_skips_existing(tmp_path):
    settings = _settings(tmp_path)
    _jpg(tmp_path / "org" / "1979" / "germs--gi.jpg")
    (tmp_path / "org" / "1979" / ".DS_Store").write_bytes(b"x")
    (tmp_path / "org" / "1979" / "x.jpg.zip").write_bytes(b"x")

    assert [p.name for p in find_sources(settings)] == ["germs--gi.jpg"]
    counts = build_cover_hd(settings)
    target = tmp_path / "hd" / "1979" / "germs--gi.avif"
    assert counts["converted"] == 1 and target.is_file()
    with Image.open(target) as image:
        assert image.format == "AVIF" and image.size == (64, 64)

    assert build_cover_hd(settings)["existing"] == 1  # nicht neu rechnen
    assert build_cover_hd(settings, force=True)["converted"] == 1


def test_reconverts_replaced_source(tmp_path):
    settings = _settings(tmp_path)
    source = tmp_path / "org" / "2001" / "a--b.jpg"
    _jpg(source)
    build_cover_hd(settings)
    target = target_for(source, settings)
    old = target.stat().st_mtime
    os.utime(target, (old - 100, old - 100))
    assert build_cover_hd(settings)["converted"] == 1
