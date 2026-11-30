"""
LRCLIB (https://lrclib.net/docs): freie Lyrics-Datenbank, auch mit zeitsynchronen Lyrics.

Gesucht wird pro Track über Künstler, Titel, Album und Dauer. Ohne Treffer
antwortet die API mit 404.
"""

import urllib.error
import urllib.parse
from typing import Dict, Optional

from .http import RetryPolicy, fetch_json

API = "https://lrclib.net/api"

RETRY = RetryPolicy(
    attempts=3,
    retry_status=lambda status: status in (429, 500, 502, 503),
    status_wait=lambda status, attempt: 5 * (attempt + 1),
)


def fetch_lyrics(artist: str, track: str, album: str = "", duration: Optional[int] = None) -> Optional[Dict]:
    """
    Lyrics eines Tracks: {plain, synced, instrumental, source, url} oder None.

    Mit Dauer (Sekunden) wird exakt gesucht (/get), ohne Dauer über /search.
    """
    params = {"artist_name": artist, "track_name": track}
    if album:
        params["album_name"] = album
    try:
        if duration:
            params["duration"] = str(duration)
            data = fetch_json(f"{API}/get?{urllib.parse.urlencode(params)}", retry=RETRY)
        else:
            results = fetch_json(f"{API}/search?{urllib.parse.urlencode(params)}", retry=RETRY)
            data = results[0] if results else None
    except urllib.error.HTTPError as err:
        if err.code == 404:
            return None
        raise

    if not data or not (data.get("plainLyrics") or data.get("instrumental")):
        return None
    return {
        "plain": (data.get("plainLyrics") or "").strip(),
        "synced": (data.get("syncedLyrics") or "").strip(),
        "instrumental": bool(data.get("instrumental")),
        "source": "LRCLIB",
        "url": f"https://lrclib.net/api/get/{data['id']}" if data.get("id") else "",
    }
