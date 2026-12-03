"""
Overpass API (OpenStreetMap, https://wiki.openstreetmap.org/wiki/Overpass_API): Konzertorte einer Stadt mit Koordinaten.

Nutzungsregeln (https://dev.overpass-api.de/overpass-doc/en/preface/commons.html): eine Abfrage nach der anderen,
höchstens ~10.000 Abfragen und 1 GB pro Tag, eindeutiger User-Agent. Bei 429 ("zu viele Abfragen") pausiert der Host
für alle Worker (rate_limit.py), nach drei Timeouts/Serverfehlern in Folge wird er 30 min nicht gefragt (breaker.py).
Jede Stadt kostet eine Abfrage und wird wie alle Schritte erst nach refreshAfterDays wieder gefragt.

    venues(relation=..., box=...)   über die OSM-Relation der Stadt (aus dem Schritt "area"), sonst ein Rechteck
    available()                     ob gerade mindestens ein Server gefragt werden darf (und das Tageslimit nicht erreicht ist)
    set_cache_dir(path)             wo Tageszähler und Sperren liegen (entities/_cache/overpass_usage.json, overpass_blocks.json)

Limits, für alle Worker und beide Server zusammen:
  - immer nur eine Abfrage gleichzeitig (_query_lock), auch wenn 4 Worker laufen; Overpass erlaubt 2 Slots pro IP
  - vor jeder Abfrage /api/status lesen: ist kein Slot frei, so lange warten, wie der Server sagt (höchstens 60 s)
  - mindestens 2 s Abstand pro Server (rate_limit.py)
  - Tageslimit DAILY_LIMIT Abfragen (Standard 1.000, weit unter den ~10.000 der Nutzungsregeln; OVERPASS_DAILY_LIMIT),
    gezählt in einer Datei über alle Läufe des Tages; danach wird der Schritt still übersprungen und später nachgeholt

Sperren: Lehnt ein Server ab (HTTP 403/406 oder gar keine Verbindung, z. B. IP-Sperre nach vielen 406), wird er nicht
mehr gefragt, weil jede weitere Anfrage die Sperre verlängert. Die Pause steht in overpass_blocks.json und gilt auch für
neue Läufe: 6 h, bei erneuter Ablehnung 12 h, 24 h, höchstens 48 h. Nach Ablauf testet genau eine Anfrage an
/api/status, ob der Server wieder antwortet; erst dann gibt es wieder echte Abfragen (und die Pausen fangen neu an).
Bis dahin gehen alle Abfragen direkt an den Ausweichserver. Bei Timeouts und 5xx wird ebenfalls der nächste versucht.

Gesucht wird nach amenity=music_venue, nightclub, concert_hall, Theatern mit Musikprogramm (theatre:genre) und
denselben Tags mit Lebenszyklus-Präfix (disused:, was:, abandoned:) für geschlossene Orte.

Ergebnis: [{"osm": "N123", "name", "nameDe", "lat", "lon", "kind": "nightclub", "closedTag": bool,
            "opened": "1982", "closed": "1997", "wikidata": "Q..", "website": ""}]
"""

import datetime
import json
import logging
import os
import re
import threading
import time
import urllib.error
import urllib.parse
from pathlib import Path
from typing import Any, Dict, List, Optional

from ..core import cancel
from . import breaker
from .http import RetryPolicy, fetch, fetch_json

log = logging.getLogger(__name__)

# Hauptserver zuerst; lehnt er ab (403/406) oder ist er gesperrt, der nächste
SERVERS = ("https://overpass-api.de/api/interpreter", "https://overpass.private.coffee/api/interpreter")
API = SERVERS[0]

# overpass-api.de lehnt seit 2026 Standard-User-Agents (python-urllib, requests, Browser-Kennungen, ...) mit 406 ab
# und sperrt Clients, die danach weiter fragen. Deshalb ein eigener, beschreibender User-Agent mit Projekt-URL,
# unabhängig von USER_AGENT in der .env (dort steht evtl. eine Browser-Kennung für andere Quellen).
# Überschreibbar mit OVERPASS_USER_AGENT; keine persönlichen Daten.
USER_AGENT = os.getenv("OVERPASS_USER_AGENT") or "MusicCrawler/1.0 (+https://github.com/jonasWunderlich/music_crawler)"
HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "application/json",
    "Content-Type": "application/x-www-form-urlencoded; charset=utf-8",
    "Referer": "https://github.com/jonasWunderlich/music_crawler",
}
REFUSED = (403, 406)  # grundsätzliche Ablehnung: Server für den Rest des Laufs sperren; weiter fragen verlängert die Sperre
REFUSED_PAUSE = 6 * 3600  # erste Pause nach Ablehnung, verdoppelt sich bei jeder weiteren
REFUSED_MAX_PAUSE = 48 * 3600

DAILY_LIMIT = int(os.getenv("OVERPASS_DAILY_LIMIT") or 1000)
STATUS_MAX_WAIT = 60  # länger warten wir nicht auf einen freien Slot; dann trotzdem fragen (429 pausiert den Host)

SERVER_TIMEOUT = 60  # [timeout:..] in der Abfrage: so lange darf der Server rechnen
CLIENT_TIMEOUT = SERVER_TIMEOUT + 20  # danach geben wir auf, damit der Lauf nie hängt
MAX_ELEMENTS = 400  # pro Stadt; Berlin hat ~300 Treffer

RETRY = RetryPolicy(
    attempts=2,  # einmal erneut, dann "error" und beim nächsten Lauf nachholen
    retry_status=lambda status: status in (502, 504),  # Overpass meldet Überlast mit 504
    status_wait=lambda status, attempt: 20,
    error_wait=20,
)

AMENITIES = ("music_venue", "nightclub", "concert_hall")
THEATRE_GENRES = "music|opera|concert|musical|cabaret|variety"
LIFECYCLE = ("disused", "was", "abandoned")

# Anfang der Overpass-Area-IDs für Relationen
AREA_OFFSET = 3_600_000_000


def _filters(scope: str) -> str:
    amenities = "|".join(AMENITIES)
    lines = [
        f'nwr["amenity"~"^({amenities})$"]["name"]{scope};',
        f'nwr["amenity"="theatre"]["theatre:genre"~"{THEATRE_GENRES}"]["name"]{scope};',
    ]
    for prefix in LIFECYCLE:
        lines.append(f'nwr["{prefix}:amenity"~"^({amenities})$"]{scope};')
    return "\n  ".join(lines)


def build_query(relation: str = "", box: Optional[List[List[float]]] = None) -> str:
    """Abfrage über die Stadtrelation ("R62422") oder ein Rechteck [[süd, west], [nord, ost]]."""
    rel = str(relation or "").lstrip("Rr")
    if rel.isdigit():
        head, scope = f"area(id:{AREA_OFFSET + int(rel)})->.city;\n", "(area.city)"
    elif box:
        (south, west), (north, east) = box
        head, scope = "", f"({south},{west},{north},{east})"
    else:
        raise ValueError("relation oder box nötig")
    return f"[out:json][timeout:{SERVER_TIMEOUT}];\n{head}(\n  {_filters(scope)}\n);\nout center tags {MAX_ELEMENTS};"


def _year(value: str) -> str:
    year = (value or "").strip()[:4]
    return year if year.isdigit() else ""


def _element(element: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    tags = element.get("tags") or {}
    point = element if "lat" in element else element.get("center") or {}
    if point.get("lat") is None or point.get("lon") is None:
        return None
    kind, closed_tag = tags.get("amenity", ""), False
    if kind not in AMENITIES + ("theatre",):
        prefix = next((p for p in LIFECYCLE if tags.get(f"{p}:amenity") in AMENITIES), "")
        if not prefix:
            return None
        kind, closed_tag = tags[f"{prefix}:amenity"], True
    name = tags.get("name") or tags.get("name:en") or tags.get("old_name") or tags.get("was:name") or tags.get("disused:name") or ""
    if not name:
        return None
    wikidata = tags.get("wikidata") or tags.get("was:wikidata") or ""
    return {
        "osm": f"{element.get('type', ' ')[0].upper()}{element.get('id', '')}",
        "name": name,
        "nameDe": tags.get("name:de", "") if tags.get("name:de") != name else "",
        "lat": round(float(point["lat"]), 5),
        "lon": round(float(point["lon"]), 5),
        "kind": kind,
        "closedTag": closed_tag,
        "opened": _year(tags.get("start_date", "")),
        "closed": _year(tags.get("end_date", "")),
        "wikidata": wikidata if wikidata.startswith("Q") else "",
        "website": tags.get("website") or tags.get("contact:website") or "",
    }


def _refused_connection(exc: BaseException) -> bool:
    reason = getattr(exc, "reason", exc)
    return isinstance(reason, ConnectionRefusedError) or isinstance(exc, ConnectionRefusedError)


# ── Limits ──────────────────────────────────────────────────────────────

_query_lock = threading.Lock()  # eine Overpass-Abfrage gleichzeitig, über alle Worker und Server
_usage_lock = threading.Lock()
_cache_dir: Optional[Path] = None
_usage: Dict[str, int] = {}
_blocks: Dict[str, Dict[str, Any]] = {}  # Host -> {"until": Unix-Zeit, "count": Ablehnungen in Folge}
_limit_reported = ""


def _read(name: str) -> Dict[str, Any]:
    path = _cache_dir / name if _cache_dir else None
    if not path or not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (ValueError, OSError):
        return {}


def _write(name: str, data: Dict[str, Any]) -> None:
    if not _cache_dir:
        return
    try:
        _cache_dir.mkdir(parents=True, exist_ok=True)
        (_cache_dir / name).write_text(json.dumps(data, indent=1), encoding="utf-8")
    except OSError as exc:
        log.debug("Overpass-Cache %s nicht gespeichert: %s", name, exc)


def set_cache_dir(path: Optional[Path]) -> None:
    """Tageszähler und Sperren in diesem Ordner führen (überleben Neustarts); None = nur im Speicher."""
    global _cache_dir, _usage, _blocks
    with _usage_lock:
        _cache_dir = path
        _usage = {k: int(v) for k, v in _read("overpass_usage.json").items() if str(v).isdigit()}
        _blocks = {h: b for h, b in _read("overpass_blocks.json").items() if isinstance(b, dict)}
    for host, block in list(_blocks.items()):
        remaining = float(block.get("until", 0)) - time.time()
        if remaining > 0:  # Sperre aus einem früheren Lauf: gar nicht erst fragen
            breaker.trip(f"https://{host}/", f"seit einem früheren Lauf, {block.get('count', 1)}. Ablehnung in Folge", remaining)


def _host(server: str) -> str:
    return urllib.parse.urlparse(server).netloc.lower()


def _block(server: str, reason: str) -> None:
    """Server sperren, Pause verdoppelt sich bei jeder Ablehnung in Folge; gespeichert für spätere Läufe."""
    host = _host(server)
    with _usage_lock:
        count = int((_blocks.get(host) or {}).get("count", 0)) + 1
        pause = min(REFUSED_PAUSE * 2 ** (count - 1), REFUSED_MAX_PAUSE)
        _blocks[host] = {"until": time.time() + pause, "count": count, "reason": reason,
                         "since": datetime.datetime.now().isoformat(timespec="seconds")}
        _write("overpass_blocks.json", _blocks)
    breaker.trip(server, reason, pause)


def _unblock(server: str) -> None:
    """Server antwortet wieder: Zähler zurücksetzen."""
    host = _host(server)
    with _usage_lock:
        if _blocks.pop(host, None) is not None:
            _write("overpass_blocks.json", _blocks)
            log.info("Overpass: %s antwortet wieder", host)


def _today() -> str:
    return datetime.date.today().isoformat()


def used_today() -> int:
    with _usage_lock:
        return _usage.get(_today(), 0)


def _count() -> None:
    with _usage_lock:
        day = _today()
        if day not in _usage:
            _usage.clear()  # nur den heutigen Tag behalten
        _usage[day] = _usage.get(day, 0) + 1
        _write("overpass_usage.json", _usage)


def _below_daily_limit() -> bool:
    global _limit_reported
    if used_today() < DAILY_LIMIT:
        return True
    if _limit_reported != _today():
        _limit_reported = _today()
        log.warning("Overpass: Tageslimit von %d Abfragen erreicht, Konzertorte werden morgen weitergeholt", DAILY_LIMIT)
    return False


def _slot_wait(status_text: str) -> float:
    """Sekunden bis zum nächsten freien Slot laut /api/status; 0 = jetzt frei."""
    free = re.search(r"(\d+)\s+slots? available now", status_text)
    if free and int(free.group(1)) > 0:
        return 0.0
    waits = [int(n) for n in re.findall(r"in\s+(-?\d+)\s+seconds?", status_text)]
    return float(max(min(waits), 0)) if waits else 0.0


def _refused(exc: BaseException) -> str:
    """Grund, wenn der Server grundsätzlich ablehnt (403/406, Verbindung abgelehnt), sonst ""."""
    if isinstance(exc, urllib.error.HTTPError):
        return f"HTTP {exc.code}" if exc.code in REFUSED else ""
    return "Verbindung abgelehnt" if _refused_connection(exc) else ""


def _status_ok(server: str) -> bool:
    """
    Fragt /api/status (zählt nicht als Abfrage) und wartet, bis ein Slot frei ist.
    False, wenn der Server ablehnt: dann wird er gesperrt und bekommt keine echte Abfrage. Andere Fehler ignorieren.
    """
    try:
        text = fetch(server.rsplit("/", 1)[0] + "/status", headers={"User-Agent": USER_AGENT}, timeout=10).body.decode("utf-8", "replace")
    except breaker.SourceUnavailable:
        return False
    except cancel.Cancelled:
        raise
    except Exception as exc:
        reason = _refused(exc)
        if reason:
            _block(server, reason)
            return False
        log.debug("Overpass-Status %s nicht lesbar: %s", server, exc)
        return True
    wait = _slot_wait(text)
    if wait:
        log.info("  Overpass: kein Slot frei, warte %.0f s", min(wait + 1, STATUS_MAX_WAIT))
        cancel.sleep(min(wait + 1, STATUS_MAX_WAIT))
    return True


def _locked():
    """_query_lock in kleinen Schritten holen, damit s/q und die Zeit pro Eintrag sofort wirken."""
    while not _query_lock.acquire(timeout=0.5):
        cancel.check()


def _ask(query: str) -> Dict[str, Any]:
    """Erster Server, der antwortet; wirft den letzten Fehler, wenn keiner will."""
    if not _below_daily_limit():
        raise RuntimeError(f"Overpass-Tageslimit ({DAILY_LIMIT}) erreicht")
    _locked()
    try:
        return _ask_servers(query)
    finally:
        _query_lock.release()


def _ask_servers(query: str) -> Dict[str, Any]:
    body = urllib.parse.urlencode({"data": query}).encode("utf-8")
    error: Optional[Exception] = None
    for server in SERVERS:
        if breaker.is_open(server):
            error = breaker.SourceUnavailable(f"{server} pausiert")
            continue
        if not _status_ok(server):  # nach einer Sperre die einzige Testanfrage; lehnt er ab, keine echte Abfrage
            error = breaker.SourceUnavailable(f"{server} lehnt ab")
            continue
        _count()
        try:
            result = fetch_json(server, data=body, headers=HEADERS, method="POST", timeout=CLIENT_TIMEOUT, retry=RETRY) or {}
            _unblock(server)
            return result
        except breaker.SourceUnavailable as exc:
            error = exc
        except cancel.Cancelled:
            raise
        except (urllib.error.URLError, OSError) as exc:  # auch HTTPError
            reason = _refused(exc)
            if reason:  # grundsätzliche Ablehnung (IP-Sperre o. ä.): lange Pause, damit die Sperre nicht länger wird
                _block(server, reason)
            error = exc  # Timeout, 5xx nach dem Retry: nächsten Server versuchen
    # alle gesperrt: normaler Fehler statt SourceUnavailable, damit nur dieser Schritt scheitert, nicht die ganze Stadt
    raise RuntimeError(f"kein Overpass-Server erreichbar: {error}")


def available() -> bool:
    """False, solange alle Server gesperrt sind (dann den Schritt still überspringen und später nachholen)."""
    return _below_daily_limit() and any(not breaker.is_open(server) for server in SERVERS)


def venues(relation: str = "", box: Optional[List[List[float]]] = None) -> List[Dict[str, Any]]:
    data = _ask(build_query(relation, box))
    if data.get("remark") and "runtime error" in data["remark"]:
        # Server hat abgebrochen (Zeit/Speicher): Ergebnis unvollständig, als Fehler werten und später nachholen
        raise RuntimeError(f"Overpass: {data['remark'][:150]}")
    seen, result = set(), []
    for element in data.get("elements", []):
        entry = _element(element)
        if entry and entry["osm"] not in seen:
            seen.add(entry["osm"])
            result.append(entry)
    return result
