"""Sucht das vorhandene Cover eines Albums auf der Platte (ohne Netz)."""

from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from ..core.naming import get_cover_stem, load_replacements, with_custom_replacements
from .paths import ORIGINALS_DIR, THUMBS_DIR


def find_cover_file(
    display_artist: str,
    raw_artist: str,
    album: str,
    release_year: str,
    thumb_dir: Path = THUMBS_DIR,
    org_dir: Path = ORIGINALS_DIR,
    naming_config: Optional[Dict[str, Any]] = None,
    custom_replacements: Optional[Dict[str, str]] = None,
) -> Tuple[str, bool]:
    """
    Sucht ein Cover für ein Album und gibt (relativer_html_pfad, gefunden) zurück.

    Geprüft wird für den angezeigten und den rohen Künstlernamen:
      1. Thumbnail (webp) in export/thumb/<jahr>/
      2. Original (jpg) in album_covers/org/<jahr>/  (zählt als "nicht gefunden", da das Thumbnail fehlt)
    """
    year = str(release_year).strip() or "0000"
    naming_config = naming_config or {}
    replacements = with_custom_replacements(load_replacements(), custom_replacements)

    artists = [display_artist]
    if raw_artist and raw_artist != display_artist:
        artists.append(raw_artist)

    for artist in artists:
        stem = get_cover_stem(artist, album, naming_config=naming_config, replacements_data=replacements)
        if (thumb_dir / year / f"{stem}.webp").exists():
            return f"thumb/{year}/{stem}.webp", True
        if (org_dir / year / f"{stem}.jpg").exists():
            return f"../album_covers/org/{year}/{stem}.jpg", False

    default_stem = get_cover_stem(display_artist, album, naming_config=naming_config, replacements_data=replacements)
    return f"thumb/{year}/{default_stem}.webp", False
