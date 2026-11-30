"""iTunes Search API (https://performance-partners.apple.com/search-api). Kein Key nötig."""

import json
import re
import urllib.parse
from typing import Optional

from .http import fetch_bytes_or_none

API = "https://itunes.apple.com/search"


def fetch_album_cover(artist: str, album: str, size: int = 1400) -> Optional[bytes]:
    """Lädt das Album-Cover in der gewünschten Größe (iTunes skaliert serverseitig)."""
    params = urllib.parse.urlencode({"term": f"{artist} {album}", "media": "music", "entity": "album", "limit": "5"})
    data = fetch_bytes_or_none(f"{API}?{params}")
    if not data:
        return None
    try:
        results = json.loads(data).get("results", [])
    except Exception:
        return None
    for result in results:
        url = result.get("artworkUrl100", "")
        if not url:
            continue
        cover = fetch_bytes_or_none(re.sub(r"\d+x\d+bb", f"{size}x{size}bb", url))
        if cover and len(cover) > 5000:
            return cover
    return None
