import os

import pytest
from PIL import Image

import shutil

import musiccrawler.covers.hd as hd
from musiccrawler.covers.hd import CoverHdSettings, avif_supported, build_cover_hd, find_sources, target_for



def _settings(tmp_path):
    return CoverHdSettings(source_dir=str(tmp_path / "org"), out_dir=str(tmp_path / "hd"), workers=1)


def _jpg(path, color=(200, 40, 40)):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (64, 64), color).save(path, "JPEG")


@pytest.mark.skipif(not avif_supported(), reason="Pillow ohne AVIF")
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


@pytest.mark.skipif(not avif_supported(), reason="Pillow ohne AVIF")
def test_reconverts_replaced_source(tmp_path):
    settings = _settings(tmp_path)
    source = tmp_path / "org" / "2001" / "a--b.jpg"
    _jpg(source)
    build_cover_hd(settings)
    target = target_for(source, settings)
    old = target.stat().st_mtime
    os.utime(target, (old - 100, old - 100))
    assert build_cover_hd(settings)["converted"] == 1


@pytest.mark.skipif(not shutil.which("avifenc"), reason="avifenc fehlt")
def test_falls_back_to_avifenc(tmp_path, monkeypatch):
    monkeypatch.setattr(hd, "avif_problem", lambda: "SystemError: module PIL._avif uses unknown slot ID 85")
    settings = _settings(tmp_path)
    _jpg(tmp_path / "org" / "1979" / "germs--gi.jpg")
    Image.new("RGB", (32, 32), (0, 90, 200)).save(tmp_path / "org" / "1979" / "other.webp", "WEBP")
    # .jpg, das eigentlich WebP bzw. GIF ist: avifenc liest das nicht ("Couldn't read unknown file")
    Image.new("RGB", (32, 32), (9, 9, 9)).save(tmp_path / "org" / "1979" / "fake--webp.jpg", "WEBP")
    Image.new("RGB", (32, 32), (9, 9, 9)).save(tmp_path / "org" / "1979" / "fake--gif.jpg", "GIF")
    (tmp_path / "org" / "1979" / "broken.jpg").write_bytes(b"not an image")
    counts = build_cover_hd(settings)
    assert counts["converted"] == 4 and counts["failed"] == 1
    assert "broken.jpg" in hd.failed_list_file(settings).read_text(encoding="utf-8")
    for name in ("germs--gi", "other", "fake--webp", "fake--gif"):
        assert (tmp_path / "hd" / "1979" / f"{name}.avif").read_bytes()[4:12] == b"ftypavif"
    assert not list((tmp_path / "hd").rglob("*.part"))


def test_reports_missing_encoder(tmp_path, monkeypatch):
    monkeypatch.setattr(hd, "avif_problem", lambda: "kaputt")
    monkeypatch.setattr(hd, "avifenc_path", lambda: None)
    settings = _settings(tmp_path)
    _jpg(tmp_path / "org" / "1979" / "germs--gi.jpg")
    with pytest.raises(RuntimeError, match="brew install libavif"):
        build_cover_hd(settings)


@pytest.mark.skipif(not shutil.which("avifenc"), reason="avifenc fehlt")
def test_uses_sips_when_pillow_is_broken(tmp_path, monkeypatch):
    """Jonas' venv: Pillow komplett kaputt ("PIL._imaging uses unknown slot ID 85"), CMYK-JPG und WebP-als-.jpg."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    sips = bin_dir / "sips"  # Ersatz für macOS sips: -s format png <src> --out <dest>
    sips.write_text(
        "#!/usr/bin/env python3\nimport sys\nfrom PIL import Image\n"
        "Image.open(sys.argv[4]).convert('RGB').save(sys.argv[6], 'PNG')\n"
    )
    sips.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")

    def broken(*_args):
        raise SystemError("module PIL._imaging uses unknown slot ID 85")

    monkeypatch.setattr(hd, "_pillow_to_png", broken)
    monkeypatch.setattr(hd, "avif_problem", lambda: "SystemError: module PIL._avif uses unknown slot ID 85")
    settings = _settings(tmp_path)
    org = tmp_path / "org" / "2024"
    org.mkdir(parents=True)
    Image.new("CMYK", (32, 32), (0, 100, 200, 0)).save(org / "cmyk.jpg", "JPEG")
    Image.new("RGB", (32, 32), (9, 9, 9)).save(org / "fake--webp.jpg", "WEBP")
    counts = build_cover_hd(settings)
    assert counts["converted"] == 2, hd.failed_list_file(settings).read_text() if counts["failed"] else ""


@pytest.mark.skipif(not shutil.which("avifenc"), reason="avifenc fehlt")
def test_pillow_import_error_while_converting_falls_back(tmp_path, monkeypatch):
    """Jonas: PIL._avif lädt, aber PIL._imaging nicht ("symbol not found ... _xcb_connect")."""
    import PIL.Image

    def broken_open(*_args, **_kwargs):
        raise ImportError("dlopen(PIL/_imaging...so): symbol not found in flat namespace '_xcb_connect'")

    settings = _settings(tmp_path)
    _jpg(tmp_path / "org" / "2025" / "a--b.jpg")
    monkeypatch.setattr(PIL.Image, "open", broken_open)
    counts = build_cover_hd(settings)
    assert counts["converted"] == 1 and counts["failed"] == 0


def test_avif_problem_reports_broken_pillow(monkeypatch):
    import PIL.Image

    def broken_new(*_args, **_kwargs):
        raise ImportError("symbol not found in flat namespace '_xcb_connect'")

    monkeypatch.setattr(PIL.Image, "new", broken_new)
    assert "_xcb_connect" in hd.avif_problem()
