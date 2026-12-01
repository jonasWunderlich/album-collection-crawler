"""
Gemeinsamer HTTP-Client für alle Quellen.

Kümmert sich an einer Stelle um:
  - User-Agent (aus USER_AGENT in der .env, sonst ein Standardwert)
  - Mindestabstand zwischen zwei Anfragen an denselben Host (Rate-Limits), auch über mehrere
    Threads hinweg: die Limits gelten für den ganzen Prozess, egal wie viele Worker laufen
  - höchstens HOST_MAX_PARALLEL gleichzeitige Anfragen pro Host
  - HTTP 429/503 ("zu viele Anfragen"): der ganze Host pausiert für alle Worker, so lange wie der Server
    in Retry-After verlangt (sonst 15 s, 30 s, 60 s, ...), dann wird erneut versucht
  - Discogs: X-Discogs-Ratelimit-Remaining wird gelesen, bei wenig Restkontingent pausiert der Host
  - Wiederholungen bei vorübergehenden Fehlern mit Wartezeit (RetryPolicy)

Die Quellen-Module rufen nur noch fetch() / fetch_json() auf.
"""

import email.utils
import json
import logging
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Optional

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:  # python-dotenv ist optional
    pass

log = logging.getLogger(__name__)

USER_AGENT = os.getenv("USER_AGENT") or "MusicCrawler/1.0 (+https://github.com/jonasWunderlich/music_crawler)"

# Mindestabstand in Sekunden zwischen zwei Anfragen an denselben Host
HOST_MIN_INTERVAL: Dict[str, float] = {
    "musicbrainz.org": 1.2,  # MusicBrainz erlaubt max. 1 Anfrage pro Sekunde
    "api.discogs.com": 1.1,  # Discogs erlaubt 60 Anfragen pro Minute (mit Token)
    "bandcamp.com": 1.0,
    "lrclib.net": 0.3,
    "wikipedia.org": 0.2,
    "wikidata.org": 0.2,
    "audioscrobbler.com": 0.25,  # Last.fm: max. 5 Anfragen pro Sekunde
    "wikimedia.org": 0.2,  # Bilder von upload.wikimedia.org / Commons
    "coverartarchive.org": 0.2,
    "archive.org": 0.2,  # Cover Art Archive leitet dorthin weiter
}

# Höchstens so viele gleichzeitige Anfragen an einen Host (Rest: DEFAULT_MAX_PARALLEL)
HOST_MAX_PARALLEL: Dict[str, int] = {
    "musicbrainz.org": 1,
    "api.discogs.com": 1,
    "bandcamp.com": 1,
}
DEFAULT_MAX_PARALLEL = 4

# 429/503: so oft wird nach einer Pause erneut versucht (zusätzlich zur RetryPolicy der Quelle)
THROTTLE_ATTEMPTS = 4
THROTTLE_FIRST_WAIT = 15.0
THROTTLE_MAX_WAIT = 300.0


@dataclass(frozen=True)
class RetryPolicy:
    """
    Wann und wie lange bei Fehlern erneut versucht wird.

    attempts:      Anzahl Versuche insgesamt
    retry_status:  welche HTTP-Statuscodes erneut versucht werden
    status_wait:   Wartezeit vor dem nächsten Versuch nach HTTP-Fehler (status, versuch) -> Sekunden
    error_wait:    Wartezeit nach Netzwerkfehlern (Timeout, Verbindungsabbruch, ...)
    """

    attempts: int = 1
    retry_status: Callable[[int], bool] = field(default=lambda status: False)
    status_wait: Callable[[int, int], float] = field(default=lambda status, attempt: 0.0)
    error_wait: float = 2.0


NO_RETRY = RetryPolicy()


@dataclass
class HttpResponse:
    body: bytes
    headers: Any

    def json(self) -> Any:
        return json.loads(self.body.decode("utf-8"))


_lock = threading.Lock()
_next_slot: Dict[str, float] = {}  # Host -> frühester Zeitpunkt für die nächste Anfrage
_paused_until: Dict[str, float] = {}  # Host -> Pause nach 429 / Discogs-Kontingent
_slots: Dict[str, threading.BoundedSemaphore] = {}


def _host(url: str) -> str:
    return urllib.parse.urlparse(url).netloc.lower()


def _setting(host: str, table: Dict[str, Any], default: Any) -> Any:
    return next((value for name, value in table.items() if host == name or host.endswith("." + name)), default)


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
        time.sleep(slot - now)


def pause_host(url_or_host: str, seconds: float, reason: str = "") -> None:
    """Keine Anfragen an diesen Host für `seconds` Sekunden (gilt für alle Worker)."""
    host = _host(url_or_host) if "://" in url_or_host else url_or_host.lower()
    with _lock:
        until = time.monotonic() + seconds
        if until <= _paused_until.get(host, 0):
            return
        _paused_until[host] = until
    log.warning("%s: Pause %.0f s%s", host, seconds, f" ({reason})" if reason else "")


def _retry_after(err: urllib.error.HTTPError, attempt: int) -> float:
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


def _is_throttled(url: str, err: urllib.error.HTTPError) -> bool:
    """429 immer; 503 nur, wenn der Server Retry-After schickt oder es MusicBrainz ist (meldet so sein Limit)."""
    if err.code == 429:
        return True
    has_header = err.headers is not None and err.headers.get("Retry-After")
    return err.code == 503 and bool(has_header or _host(url).endswith("musicbrainz.org"))


def _check_quota(url: str, headers: Any) -> None:
    """Discogs meldet das Restkontingent der laufenden Minute; rechtzeitig bremsen statt 429 zu bekommen."""
    remaining = headers.get("X-Discogs-Ratelimit-Remaining") if headers is not None else None
    if remaining is None or not str(remaining).strip().isdigit():
        return
    remaining = int(remaining)
    if remaining <= 1:
        pause_host(url, 30, f"Discogs-Kontingent fast leer: {remaining}")
    elif remaining <= 5:
        pause_host(url, 5, f"Discogs-Kontingent: {remaining}")


def fetch(
    url: str,
    *,
    data: Optional[bytes] = None,
    headers: Optional[Dict[str, str]] = None,
    method: Optional[str] = None,
    timeout: float = 12,
    retry: RetryPolicy = NO_RETRY,
) -> HttpResponse:
    """
    Führt einen HTTP-Request aus und gibt Body und Header zurück.

    Wirft urllib.error.HTTPError bzw. den Netzwerkfehler weiter, wenn alle
    Versuche fehlgeschlagen sind oder der Status nicht wiederholt werden soll.
    """
    all_headers = {"User-Agent": USER_AGENT, **(headers or {})}
    throttled = 0

    attempt = 0
    while attempt < retry.attempts:
        is_last = attempt == retry.attempts - 1
        try:
            return _request(url, data, all_headers, method, timeout)
        except urllib.error.HTTPError as err:
            if _is_throttled(url, err) and throttled < THROTTLE_ATTEMPTS:
                # zu viele Anfragen: der ganze Host pausiert, dann nochmal (zählt nicht als Versuch)
                pause_host(url, _retry_after(err, throttled), f"HTTP {err.code}")
                throttled += 1
                continue
            if is_last or not retry.retry_status(err.code):
                raise
            wait = retry.status_wait(err.code, attempt)
            log.info(" -> HTTP %s bei %s (Versuch %d/%d). Warte %ss...", err.code, _short(url), attempt + 1, retry.attempts, wait)
            time.sleep(wait)
        except Exception:
            if is_last:
                raise
            time.sleep(retry.error_wait)
        attempt += 1

    raise RuntimeError("unreachable")  # pragma: no cover


def _request(url: str, data: Optional[bytes], headers: Dict[str, str], method: Optional[str], timeout: float) -> HttpResponse:
    """Eine Anfrage, mit Mindestabstand und höchstens HOST_MAX_PARALLEL gleichzeitig pro Host."""
    with _semaphore(_host(url)):
        _wait_for_host(url)
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as response:
                result = HttpResponse(body=response.read(), headers=response.headers)
        except urllib.error.HTTPError as err:
            _check_quota(url, err.headers)
            raise
    _check_quota(url, result.headers)
    return result


def fetch_json(url: str, **kwargs) -> Any:
    """Wie fetch(), gibt aber den geparsten JSON-Body zurück."""
    return fetch(url, **kwargs).json()


def fetch_bytes_or_none(url: str, *, timeout: float = 15) -> Optional[bytes]:
    """Lädt eine Datei (z. B. ein Bild). Gibt bei jedem Fehler None zurück."""
    try:
        return fetch(url, timeout=timeout).body
    except Exception as exc:
        log.debug("Fehler bei %s: %s", url, exc)
        return None


def _short(url: str) -> str:
    parsed = urllib.parse.urlparse(url)
    return parsed.netloc + parsed.path
