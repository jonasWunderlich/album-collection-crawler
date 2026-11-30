"""
Gemeinsamer HTTP-Client für alle Quellen.

Kümmert sich an einer Stelle um:
  - User-Agent (aus USER_AGENT in der .env, sonst ein Standardwert)
  - Mindestabstand zwischen zwei Anfragen an denselben Host (Rate-Limits)
  - Wiederholungen bei vorübergehenden Fehlern mit Wartezeit (RetryPolicy)

Die Quellen-Module rufen nur noch fetch() / fetch_json() auf.
"""

import json
import logging
import os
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
}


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


_last_request_at: Dict[str, float] = {}


def _wait_for_host(url: str) -> None:
    """Hält den Mindestabstand zum letzten Request an denselben Host ein."""
    host = urllib.parse.urlparse(url).netloc
    interval = next((sec for name, sec in HOST_MIN_INTERVAL.items() if host == name or host.endswith("." + name)), 0.0)
    if interval <= 0:
        return
    elapsed = time.monotonic() - _last_request_at.get(host, float("-inf"))
    if elapsed < interval:
        time.sleep(interval - elapsed)
    _last_request_at[host] = time.monotonic()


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

    for attempt in range(retry.attempts):
        is_last = attempt == retry.attempts - 1
        _wait_for_host(url)
        try:
            req = urllib.request.Request(url, data=data, headers=all_headers, method=method)
            with urllib.request.urlopen(req, timeout=timeout) as response:
                return HttpResponse(body=response.read(), headers=response.headers)
        except urllib.error.HTTPError as err:
            if is_last or not retry.retry_status(err.code):
                raise
            wait = retry.status_wait(err.code, attempt)
            log.info(" -> HTTP %s bei %s (Versuch %d/%d). Warte %ss...", err.code, _short(url), attempt + 1, retry.attempts, wait)
            time.sleep(wait)
        except Exception:
            if is_last:
                raise
            time.sleep(retry.error_wait)

    raise RuntimeError("unreachable")  # pragma: no cover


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
