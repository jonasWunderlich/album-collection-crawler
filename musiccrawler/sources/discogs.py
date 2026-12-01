"""
Discogs (https://www.discogs.com/developers).

Lädt einzelne Releases über ihre ID. Mit DISCOGS_TOKEN in der .env steigt das
Limit auf 60 Anfragen pro Minute. Alle Rohantworten werden zusätzlich in
log/discogs_responses.log mitgeschrieben.
"""

import json
import logging
import os
import re
import time
import urllib.error
import urllib.parse
from pathlib import Path
from typing import Any, Dict, Optional

from .http import RetryPolicy, fetch

log = logging.getLogger(__name__)

API = "https://api.discogs.com"
RAW_LOG_FILE = Path("log/discogs_responses.log")

RETRY = RetryPolicy(
    attempts=3,
    retry_status=lambda status: status != 404,
    status_wait=lambda status, attempt: (attempt + 1) * 5 if status == 429 else 2,
    error_wait=2,
)

_raw_logger = None
_warned_missing_token = False


def _token() -> str:
    global _warned_missing_token
    token = os.getenv("DISCOGS_TOKEN", "")
    if token == "DEIN_DISCOGS_TOKEN_HIER":
        token = ""
    if not token and not _warned_missing_token:
        log.info("Kein DISCOGS_TOKEN in den Umgebungsvariablen oder der .env gefunden.")
        _warned_missing_token = True
    return token


def _headers() -> Dict[str, str]:
    headers = {"Accept": "application/vnd.discogs.v2.plaintext+json"}
    token = _token()
    if token:
        headers["Authorization"] = f"Discogs token={token}"
    return headers


def _raw_log(release_id: str, data: Dict[str, Any]) -> None:
    """Schreibt die komplette JSON-Antwort in die Rohdaten-Logdatei."""
    global _raw_logger
    if _raw_logger is None:
        RAW_LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        _raw_logger = logging.getLogger("discogs_raw")
        _raw_logger.setLevel(logging.INFO)
        _raw_logger.propagate = False
        handler = logging.FileHandler(RAW_LOG_FILE, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s | %(message)s"))
        _raw_logger.addHandler(handler)
    _raw_logger.info(f"RELEASE_ID: {release_id} | RAW_JSON: {json.dumps(data, ensure_ascii=False)}")


def fetch_release(release_id: Any) -> Dict[str, Any]:
    """
    Lädt ein Discogs-Release und gibt die wichtigsten Felder plus Rohdaten zurück.
    Gibt {} zurück, wenn das Release nicht existiert oder nicht geladen werden konnte.
    """
    clean_id = str(release_id).strip()
    try:
        response = fetch(f"{API}/releases/{clean_id}", headers=_headers(), retry=RETRY)
    except urllib.error.HTTPError as err:
        if err.code == 404:
            log.info(" -> Discogs Release ID %s nicht gefunden (404).", clean_id)
            return {}
        if err.code == 429:
            return {}
        raise
    except Exception as exc:
        log.warning(" -> Fehler bei Discogs Request %s: %s", clean_id, exc)
        return {}

    _respect_rate_limit(response)
    data = response.json()
    _raw_log(clean_id, data)
    return parse_release(data)


def _respect_rate_limit(response) -> None:
    remaining = response.headers.get("X-Discogs-Ratelimit-Remaining")
    if remaining and int(remaining) < 3:
        log.info(" -> Discogs Rate Limit fast erreicht (%s verbleibend). Pausiere 5s...", remaining)
        time.sleep(5)


def parse_release(data: Dict[str, Any]) -> Dict[str, Any]:
    """Extrahiert Barcodes, Katalognummern, Master-ID und Metadaten aus einer Release-Antwort."""
    if not data:
        return {}

    barcodes = []
    catnos = []
    for identifier in data.get("identifiers", []):
        id_type = identifier.get("type")
        value = identifier.get("value", "").strip()
        if id_type == "Barcode" and value:
            clean = value.replace(" ", "").replace("-", "")
            if clean not in barcodes:
                barcodes.append(clean)
        elif id_type in ("Cat#", "Catalog Number") and value and value not in catnos:
            catnos.append(value)

    return {
        "id": data.get("id"),
        "master_id": data.get("master_id"),
        "master_url": data.get("master_url"),
        "title": data.get("title"),
        "artists": [a.get("name") for a in data.get("artists", []) if "name" in a],
        "year": data.get("year"),
        "country": data.get("country"),
        "barcodes": barcodes,
        "catnos": catnos,
        "genres": data.get("genres", []),
        "styles": data.get("styles", []),
        "raw_data": data,
    }


# ── Künstler und Labels ───────────────────────────────────────────────────


def fetch_entity(kind: str, entity_id: Any) -> Dict[str, Any]:
    """
    Lädt einen Künstler (kind='artist') oder ein Label (kind='label').
    Gibt {} zurück, wenn es die ID nicht gibt.
    """
    try:
        response = fetch(f"{API}/{kind}s/{str(entity_id).strip()}", headers=_headers(), retry=RETRY)
    except urllib.error.HTTPError as err:
        if err.code == 404:
            return {}
        raise
    _respect_rate_limit(response)
    return response.json()


_MARKUP = [
    (re.compile(r"\[(?:a|l|m|r)=([^\]]+)\]"), r"\1"),  # [a=Darby Crash] -> Darby Crash
    (re.compile(r"\[(?:a|l|m|r)\d+\]"), ""),  # [a123456] (nur ID, kein Name)
    (re.compile(r"\[url=[^\]]*\](.*?)\[/url\]", re.DOTALL), r"\1"),
    (re.compile(r"\[/?(?:b|i|u)\]"), ""),
]


def clean_profile(text: str) -> str:
    """Entfernt die Discogs-Auszeichnungen aus einem Profiltext."""
    text = text or ""
    for pattern, replacement in _MARKUP:
        text = pattern.sub(replacement, text)
    return text.replace("\r\n", "\n").strip()


def strip_number_suffix(name: str) -> str:
    """Discogs unterscheidet gleichnamige Künstler mit ' (2)', ' (3)': 'Slash (3)' -> 'Slash'"""
    return re.sub(r"\s\(\d+\)$", "", name or "").strip()


# ── Genres und Styles ─────────────────────────────────────────────────────


def count_releases(kind: str, name: str) -> Optional[int]:
    """
    Wie viele Releases es bei Discogs mit diesem Genre (kind='genre') oder Style (kind='style') gibt.
    Die Suche braucht einen DISCOGS_TOKEN; ohne gibt es None.
    """
    if not _token():
        return None
    params = urllib.parse.urlencode({"type": "release", kind: name, "per_page": 1})
    response = fetch(f"{API}/database/search?{params}", headers=_headers(), retry=RETRY)
    _respect_rate_limit(response)
    return int((response.json().get("pagination") or {}).get("items") or 0)


def topic_url(kind: str, name: str) -> str:
    """Link zur Genre-/Style-Seite bei Discogs: ('style', 'Post-Punk') -> https://www.discogs.com/style/post-punk"""
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower().replace("&", "and")).strip("-")
    return f"https://www.discogs.com/{kind}/{slug}"
