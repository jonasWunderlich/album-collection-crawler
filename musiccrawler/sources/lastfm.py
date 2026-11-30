"""Last.fm (https://www.last.fm/api). Benötigt LAST_FM_API_KEY in der Umgebung bzw. .env."""

import json
import os
import urllib.parse
from typing import Optional

from .http import fetch_bytes_or_none

API = "https://ws.audioscrobbler.com/2.0/"


def api_key() -> str:
    return os.environ.get("LAST_FM_API_KEY", "")


def fetch_album_cover(artist: str, album: str) -> Optional[bytes]:
    """Lädt das größte Album-Cover, das Last.fm kennt."""
    key = api_key()
    if not key:
        return None
    params = urllib.parse.urlencode(
        {"method": "album.getinfo", "api_key": key, "artist": artist, "album": album, "format": "json", "autocorrect": "1"}
    )
    data = fetch_bytes_or_none(f"{API}?{params}")
    if not data:
        return None
    try:
        images = json.loads(data).get("album", {}).get("image", [])
    except Exception:
        return None
    for image in reversed(images):  # die letzten Einträge sind die größten
        url = image.get("#text", "")
        cover = fetch_bytes_or_none(url) if url else None
        if cover and len(cover) > 5000:
            return cover
    return None
