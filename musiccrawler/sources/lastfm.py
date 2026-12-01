"""Last.fm (https://www.last.fm/api). Benötigt LAST_FM_API_KEY in der Umgebung bzw. .env."""

import html
import json
import os
import re
import urllib.error
import urllib.parse
from typing import Any, Dict, Optional

from .http import fetch_bytes_or_none, fetch_json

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


LICENSE = "CC BY-SA"  # Last.fm-Biografien stehen unter Creative Commons By-SA


def _strip_bio(text: str) -> str:
    """Entfernt den 'Read more on Last.fm'-Link und HTML aus einer Biografie."""
    text = re.sub(r'<a href="https://www\.last\.fm[^"]*">Read more on Last\.fm</a>.*$', "", text or "", flags=re.DOTALL)
    text = re.sub(r"User-contributed text is available under the Creative Commons.*$", "", text, flags=re.DOTALL)
    return html.unescape(re.sub(r"<[^>]+>", "", text)).strip()


def artist_info(name: str, mbid: str = "", lang: str = "en") -> Optional[Dict[str, Any]]:
    """
    Biografie, Tags, Hörerzahlen und ähnliche Künstler.
    None, wenn kein API-Key gesetzt ist oder Last.fm den Künstler nicht kennt.
    """
    key = api_key()
    if not key:
        return None
    params = {"method": "artist.getinfo", "api_key": key, "format": "json", "lang": lang}
    params.update({"mbid": mbid} if mbid else {"artist": name})
    try:
        data = fetch_json(f"{API}?{urllib.parse.urlencode(params)}", timeout=12)
    except urllib.error.HTTPError as err:
        if err.code in (400, 404):  # 400 = unbekannte MBID
            return None
        raise
    artist = data.get("artist") if isinstance(data, dict) else None
    if not artist:
        return None
    bio = artist.get("bio") or {}
    return {
        "name": artist.get("name", name),
        "url": artist.get("url", ""),
        "listeners": int((artist.get("stats") or {}).get("listeners") or 0),
        "playcount": int((artist.get("stats") or {}).get("playcount") or 0),
        "tags": [t["name"] for t in (artist.get("tags") or {}).get("tag", []) if t.get("name")],
        "similar": [a["name"] for a in (artist.get("similar") or {}).get("artist", []) if a.get("name")],
        "summary": _strip_bio(bio.get("summary", "")),
        "text": _strip_bio(bio.get("content", "")),
        "lang": lang,
        "license": LICENSE,
    }


def tag_info(tag: str, lang: str = "en") -> Optional[Dict[str, Any]]:
    """Reichweite und Beschreibung eines Tags (Genre/Style). None ohne API-Key oder bei unbekanntem Tag."""
    key = api_key()
    if not key:
        return None
    params = {"method": "tag.getinfo", "api_key": key, "format": "json", "tag": tag, "lang": lang}
    try:
        data = fetch_json(f"{API}?{urllib.parse.urlencode(params)}", timeout=12)
    except urllib.error.HTTPError as err:
        if err.code in (400, 404):
            return None
        raise
    info = data.get("tag") if isinstance(data, dict) else None
    if not info or not (info.get("reach") or info.get("total")):
        return None
    wiki = info.get("wiki") or {}
    return {
        "name": info.get("name", tag),
        "url": f"https://www.last.fm/tag/{urllib.parse.quote(tag.lower())}",
        "reach": int(info.get("reach") or 0),
        "taggings": int(info.get("total") or 0),
        "summary": _strip_bio(wiki.get("summary", "")),
        "text": _strip_bio(wiki.get("content", "")),
        "lang": lang,
        "license": LICENSE,
    }
