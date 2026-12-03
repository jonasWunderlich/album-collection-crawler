"""
Sicherung pro Host ("circuit breaker"): Liefert eine Quelle mehrmals hintereinander Timeouts oder Serverfehler,
wird sie für eine Weile gar nicht mehr gefragt. Die betroffenen Schritte bekommen sofort "error" und werden
beim nächsten Lauf nachgeholt, statt dass alle Worker an der Quelle hängen und die Quelle weiter belastet wird.

    BREAKER_HOSTS   Host -> (Fehler in Folge bis zur Sperre, Sperre in Sekunden)
    check(url)      wirft SourceUnavailable, solange der Host gesperrt ist
    is_open(url)    ob der Host gerade gesperrt ist
    failure(url)    nach Timeout/Verbindungsfehler/5xx
    trip(url)       sofort sperren, wenn der Host Anfragen ablehnt (403/406)
    success(url)    nach einer erfolgreichen Antwort (setzt den Zähler zurück)

Benutzt von sources/http.py.
"""

import logging
import threading
import time
import urllib.parse
from typing import Dict, Tuple

from ..core.cancel import Cancelled

log = logging.getLogger(__name__)

BREAKER_HOSTS: Dict[str, Tuple[int, float]] = {
    "query.wikidata.org": (3, 30 * 60),  # SPARQL: nach 3 Fehlern in Folge 30 min Ruhe
    "overpass-api.de": (3, 30 * 60),  # Overpass (Konzertorte): ebenso
    "overpass.private.coffee": (3, 30 * 60),  # Overpass-Ausweichserver
}

_lock = threading.Lock()
_failures: Dict[str, int] = {}
_open_until: Dict[str, float] = {}


class SourceUnavailable(Cancelled):
    """Der Host ist nach wiederholten Fehlern vorübergehend gesperrt (Anfrage nicht ausgeführt)."""


def _host(url: str) -> str:
    return urllib.parse.urlparse(url).netloc.lower()


def check(url: str) -> None:
    host = _host(url)
    with _lock:
        until = _open_until.get(host, 0)
    if until > time.monotonic():
        raise SourceUnavailable(f"{host} nach wiederholten Fehlern pausiert (noch {(until - time.monotonic()) / 60:.0f} min)")


def is_open(url: str) -> bool:
    """Ist der Host gerade gesperrt?"""
    with _lock:
        return _open_until.get(_host(url), 0) > time.monotonic()


def failure(url: str) -> None:
    host = _host(url)
    if host not in BREAKER_HOSTS:
        return
    limit, seconds = BREAKER_HOSTS[host]
    with _lock:
        _failures[host] = _failures.get(host, 0) + 1
        if _failures[host] < limit:
            return
        _failures[host] = 0
        _open_until[host] = time.monotonic() + seconds
    log.warning("%s: %d Fehler in Folge, frage %d min lang nicht mehr an (Schritte werden beim nächsten Lauf nachgeholt)",
                host, limit, seconds / 60)


def trip(url: str, reason: str = "", seconds: float = 0) -> None:
    """Host sofort sperren, z. B. wenn er Anfragen grundsätzlich ablehnt (HTTP 403/406); Standard: Sperre aus BREAKER_HOSTS."""
    host = _host(url)
    seconds = seconds or BREAKER_HOSTS.get(host, (0, 30 * 60))[1]
    with _lock:
        _failures[host] = 0
        if _open_until.get(host, 0) > time.monotonic():  # schon gesperrt (z. B. von einem anderen Worker): nur einmal melden
            return
        _open_until[host] = time.monotonic() + seconds
    log.warning("%s lehnt Anfragen ab%s, frage %s nicht mehr an", host, f" ({reason})" if reason else "",
                f"{seconds / 3600:.0f} h lang" if seconds >= 3600 else f"{seconds / 60:.0f} min lang")


def success(url: str) -> None:
    host = _host(url)
    if host in BREAKER_HOSTS:
        with _lock:
            _failures[host] = 0


def reset() -> None:
    with _lock:
        _failures.clear()
        _open_until.clear()
