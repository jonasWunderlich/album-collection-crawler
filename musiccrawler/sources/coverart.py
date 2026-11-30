"""Cover Art Archive (https://coverartarchive.org): Cover zu MusicBrainz-Releases."""

import json
import logging
from typing import Optional

from . import musicbrainz
from .http import fetch_bytes_or_none

log = logging.getLogger(__name__)


def fetch_cover(artist: str, album: str) -> Optional[bytes]:
    """Sucht passende Releases bei MusicBrainz und lädt das erste Front-Cover (1200px)."""
    for mbid in musicbrainz.search_release_ids(artist, album):
        listing = fetch_bytes_or_none(f"https://coverartarchive.org/release/{mbid}")
        if not listing:
            continue
        try:
            images = json.loads(listing).get("images", [])
        except Exception:
            continue
        for image in images:
            if not image.get("front", False):
                continue
            thumbs = image.get("thumbnails", {})
            url = thumbs.get("1200") or thumbs.get("large") or image.get("image")
            cover = fetch_bytes_or_none(url) if url else None
            if cover and len(cover) > 5000:
                return cover
    return None
