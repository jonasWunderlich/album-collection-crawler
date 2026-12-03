"""
Gemeinsamer HTTP-Client für alle Quellen.

Kümmert sich an einer Stelle um:
  - User-Agent (aus USER_AGENT in der .env, sonst ein Standardwert)
  - Rate-Limits pro Host für alle Worker gemeinsam (rate_limit.py); bei HTTP 429 wird nach der
    Pause erneut versucht, ohne dass das als Versuch der RetryPolicy zählt
  - Wiederholungen bei vorübergehenden Fehlern mit Wartezeit (RetryPolicy)
  - Sicherung pro Host (breaker.py): nach mehreren Fehlern in Folge wird ein Host eine Weile nicht gefragt
  - Abbruch (core/cancel.py): nach s/q oder wenn die Zeit für einen Eintrag abgelaufen ist, startet keine
    Anfrage mehr und Wartezeiten enden sofort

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
from typing import Any, Callable, Dict, Optional, Union

from ..core import cancel
from . import breaker, rate_limit

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:  # python-dotenv ist optional
    pass

log = logging.getLogger(__name__)

USER_AGENT = os.getenv("USER_AGENT") or "MusicCrawler/1.0 (+https://github.com/jonasWunderlich/music_crawler)"


@dataclass(frozen=True)
class RetryPolicy:
    """
    Wann und wie lange bei Fehlern erneut versucht wird.

    attempts:      Anzahl Versuche insgesamt
    retry_status:  welche HTTP-Statuscodes erneut versucht werden
    status_wait:   Wartezeit vor dem nächsten Versuch nach HTTP-Fehler (status, versuch) -> Sekunden
    error_wait:    Wartezeit nach Netzwerkfehlern (Timeout, Verbindungsabbruch, ...): Sekunden oder
                   versuch -> Sekunden (für wachsende Wartezeiten, z. B. bei schweren SPARQL-Abfragen)
    """

    attempts: int = 1
    retry_status: Callable[[int], bool] = field(default=lambda status: False)
    status_wait: Callable[[int, int], float] = field(default=lambda status, attempt: 0.0)
    error_wait: Union[float, Callable[[int], float]] = 2.0

    def wait_after_error(self, attempt: int) -> float:
        return float(self.error_wait(attempt) if callable(self.error_wait) else self.error_wait)


NO_RETRY = RetryPolicy()


@dataclass
class HttpResponse:
    body: bytes
    headers: Any

    def json(self) -> Any:
        return json.loads(self.body.decode("utf-8"))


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
    Versuche fehlgeschlagen sind oder der Status nicht wiederholt werden soll;
    breaker.SourceUnavailable, wenn der Host gesperrt ist; cancel.Cancelled bei Abbruch.
    """
    all_headers = {"User-Agent": USER_AGENT, **(headers or {})}
    throttled = 0

    attempt = 0
    while attempt < retry.attempts:
        is_last = attempt == retry.attempts - 1
        cancel.check()
        breaker.check(url)
        try:
            result = _request(url, data, all_headers, method, timeout)
            breaker.success(url)
            return result
        except cancel.Cancelled:  # auch breaker.SourceUnavailable: keine Anfrage, kein Fehler der Quelle
            raise
        except urllib.error.HTTPError as err:
            if err.code >= 500:
                breaker.failure(url)
            if rate_limit.is_throttled(url, err) and throttled < rate_limit.THROTTLE_ATTEMPTS:
                # zu viele Anfragen: der ganze Host pausiert, dann nochmal (zählt nicht als Versuch)
                rate_limit.pause_host(url, rate_limit.retry_after(err, throttled), f"HTTP {err.code}")
                throttled += 1
                continue
            if is_last or not retry.retry_status(err.code):
                raise
            wait = retry.status_wait(err.code, attempt)
            log.info(" -> HTTP %s bei %s (Versuch %d/%d). Warte %ss...", err.code, _short(url), attempt + 1, retry.attempts, wait)
            _wait(wait)
        except Exception as exc:
            breaker.failure(url)
            if is_last:
                raise
            wait = retry.wait_after_error(attempt)
            log.info(" -> %s bei %s (Versuch %d/%d). Warte %.0fs...", exc, _short(url), attempt + 1, retry.attempts, wait)
            _wait(wait)
        attempt += 1

    raise RuntimeError("unreachable")  # pragma: no cover


def _wait(seconds: float) -> None:
    cancel.sleep(seconds)


def _request(url: str, data: Optional[bytes], headers: Dict[str, str], method: Optional[str], timeout: float) -> HttpResponse:
    """Eine Anfrage, mit den Limits aus rate_limit.py."""
    with rate_limit.slot(url):
        breaker.check(url)  # während des Wartens auf den Slot kann ein anderer Worker den Host gesperrt haben
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as response:
                result = HttpResponse(body=response.read(), headers=response.headers)
        except urllib.error.HTTPError as err:
            rate_limit.check_quota(url, err.headers)
            raise
    rate_limit.check_quota(url, result.headers)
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
