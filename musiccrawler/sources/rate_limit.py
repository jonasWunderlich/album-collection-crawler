"""
Rate-Limits pro Host, gemeinsam für alle Worker-Threads, damit keine Quelle uns blockt.

  - Mindestabstand zwischen zwei Anfragen an denselben Host (HOST_MIN_INTERVAL)
  - höchstens HOST_MAX_PARALLEL gleichzeitige Anfragen pro Host
  - pause_host(): nach HTTP 429 (oder 503 mit Retry-After) pausiert der ganze Host für alle Worker,
    so lange wie der Server in Retry-After verlangt (sonst 15 s, 30 s, 60 s, ...)
  - Discogs: X-Discogs-Ratelimit-Remaining wird gelesen, bei wenig Restkontingent pausiert der Host

Benutzt von sources/http.py: slot(url) um jede Anfrage, check_quota() danach, is_throttled()/retry_after() bei Fehlern.
"""

import email.utils
import logging
import threading
import time
import urllib.error
import urllib.parse
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from ..core import cancel

log = logging.getLogger(__name__)

# Mindestabstand in Sekunden zwischen zwei Anfragen an denselben Host
HOST_MIN_INTERVAL: dict[str, float] = {
    "musicbrainz.org": 1.2,  # MusicBrainz erlaubt max. 1 Anfrage pro Sekunde
    "api.discogs.com": 1.1,  # Discogs erlaubt 60 Anfragen pro Minute (mit Token)
    "bandcamp.com": 1.0,
    "lrclib.net": 0.3,
    "wikipedia.org": 0.2,
    "wikidata.org": 0.2,
    # SPARQL-Endpunkt: pro IP max. 5 parallele Abfragen und 60 s Rechenzeit pro Minute; schwere Abfragen
    # nacheinander, sonst brechen sie gegenseitig ab (Timeouts) und es droht eine Sperre
    "query.wikidata.org": 1.0,
    "audioscrobbler.com": 0.25,  # Last.fm: max. 5 Anfragen pro Sekunde
    "wikimedia.org": 0.2,  # Bilder von upload.wikimedia.org / Commons
    "coverartarchive.org": 0.2,
    "archive.org": 0.2,  # Cover Art Archive leitet dorthin weiter
    "nominatim.openstreetmap.org": 1.1,  # OpenStreetMap-Regel: höchstens 1 Anfrage pro Sekunde
    "githubusercontent.com": 1.0,  # Natural-Earth-Datei, wird nur einmal geladen
    "overpass-api.de": 2.0,  # Overpass: Abfragen nacheinander und mit Abstand, siehe sources/overpass.py
    "overpass.private.coffee": 2.0,  # Overpass-Ausweichserver, gleiche Regeln
}

# Höchstens so viele gleichzeitige Anfragen an einen Host (Rest: DEFAULT_MAX_PARALLEL)
HOST_MAX_PARALLEL: dict[str, int] = {
    "musicbrainz.org": 1,
    "api.discogs.com": 1,
    "bandcamp.com": 1,
    "query.wikidata.org": 1,
    "nominatim.openstreetmap.org": 1,
    "overpass-api.de": 1,  # pro IP nur wenige Slots; zwei parallele Abfragen bekämen 429
    "overpass.private.coffee": 1,
}
DEFAULT_MAX_PARALLEL = 4

# 429/503: so oft wird nach einer Pause erneut versucht (zusätzlich zur RetryPolicy der Quelle)
THROTTLE_ATTEMPTS = 4
THROTTLE_FIRST_WAIT = 15.0
THROTTLE_MAX_WAIT = 300.0


_lock = threading.Lock()
_next_slot: dict[str, float] = {}  # Host -> frühester Zeitpunkt für die nächste Anfrage
_paused_until: dict[str, float] = {}  # Host -> Pause nach 429 / Discogs-Kontingent
_slots: dict[str, threading.BoundedSemaphore] = {}


def _host(url: str) -> str:
    return urllib.parse.urlparse(url).netloc.lower()


def _setting(host: str, table: dict[str, Any], default: Any) -> Any:
    """Eintrag für den Host; der genaueste gewinnt (query.wikidata.org vor wikidata.org)."""
    matches = [name for name in table if host == name or host.endswith("." + name)]
    return table[max(matches, key=len)] if matches else default


def _semaphore(host: str) -> threading.BoundedSemaphore:
    with _lock:
        if host not in _slots:
            _slots[host] = threading.BoundedSemaphore(max(1, _setting(host, HOST_MAX_PARALLEL, DEFAULT_MAX_PARALLEL)))
        return _slots[host]


def _wait_for_host(url: str) -> None:
    """
    Reserviert den nächsten freien Zeitpunkt für den Host und wartet bis dahin.
    Thread-sicher: mehrere Worker teilen sich das Limit, jeder bekommt seinen eigenen Zeitpunkt.
    """
    host = _host(url)
    interval = _setting(host, HOST_MIN_INTERVAL, 0.0)
    with _lock:
        now = time.monotonic()
        slot = max(now, _next_slot.get(host, now), _paused_until.get(host, now))
        _next_slot[host] = slot + interval
    if slot > now:
        cancel.sleep(slot - now)


def pause_host(url_or_host: str, seconds: float, reason: str = "") -> None:
    """Keine Anfragen an diesen Host für `seconds` Sekunden (gilt für alle Worker)."""
    host = _host(url_or_host) if "://" in url_or_host else url_or_host.lower()
    with _lock:
        until = time.monotonic() + seconds
        if until <= _paused_until.get(host, 0):
            return
        _paused_until[host] = until
    log.warning("%s: Pause %.0f s%s", host, seconds, f" ({reason})" if reason else "")


def retry_after(err: urllib.error.HTTPError, attempt: int) -> float:
    """Wartezeit aus dem Retry-After-Header (Sekunden oder Datum), sonst 15 s, 30 s, 60 s, ..."""
    value = (err.headers or {}).get("Retry-After") if err.headers is not None else None
    if value:
        value = value.strip()
        if value.isdigit():
            return min(float(value) + 1, THROTTLE_MAX_WAIT)
        try:
            when = email.utils.parsedate_to_datetime(value)
            return min(max(when.timestamp() - time.time(), 1.0) + 1, THROTTLE_MAX_WAIT)
        except (TypeError, ValueError):
            pass
    return min(THROTTLE_FIRST_WAIT * 2 ** attempt, THROTTLE_MAX_WAIT)


def is_throttled(url: str, err: urllib.error.HTTPError) -> bool:
    """429 immer; 503 nur, wenn der Server Retry-After schickt oder es MusicBrainz ist (meldet so sein Limit)."""
    if err.code == 429:
        return True
    has_header = err.headers is not None and err.headers.get("Retry-After")
    return err.code == 503 and bool(has_header or _host(url).endswith("musicbrainz.org"))


def check_quota(url: str, headers: Any) -> None:
    """Discogs meldet das Restkontingent der laufenden Minute; rechtzeitig bremsen statt 429 zu bekommen."""
    remaining = headers.get("X-Discogs-Ratelimit-Remaining") if headers is not None else None
    if remaining is None or not str(remaining).strip().isdigit():
        return
    remaining = int(remaining)
    if remaining <= 1:
        pause_host(url, 30, f"Discogs-Kontingent fast leer: {remaining}")
    elif remaining <= 5:
        pause_host(url, 5, f"Discogs-Kontingent: {remaining}")


@contextmanager
def slot(url: str) -> Iterator[None]:
    """Um eine Anfrage: wartet auf einen freien Platz beim Host und hält den Mindestabstand ein."""
    semaphore = _semaphore(_host(url))
    while not semaphore.acquire(timeout=0.5):  # in kleinen Schritten, damit s/q und die Zeit pro Eintrag sofort wirken
        cancel.check()
    try:
        cancel.check()
        _wait_for_host(url)
        yield
    finally:
        semaphore.release()
