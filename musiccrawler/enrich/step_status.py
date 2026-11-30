"""
Schalter und Status von Anreicherungs-Schritten, die Texte oder Daten sammeln.

Jeder Schritt merkt sich, wann er zuletzt lief und mit welchem Ergebnis:

    {"status": "found" | "not_found" | "error", "checked": "2026-11-30"}

Daraus ergibt sich, ob er beim nächsten Lauf wieder dran ist:

    kein Status   -> ja
    error         -> ja (vorübergehender Fehler)
    not_found     -> erst nach retry_after_days
    found         -> nein, außer full ist an oder refresh_after_days ist abgelaufen
"""

import datetime
from dataclasses import dataclass
from typing import Any, Dict, Optional


# Standard für config.json -> retryAfterDays: so lange wird eine erfolglose Suche nicht wiederholt
DEFAULT_RETRY_AFTER_DAYS = 45


def retry_after_days(config: Dict[str, Any]) -> int:
    return int(config.get("retryAfterDays", DEFAULT_RETRY_AFTER_DAYS))


@dataclass(frozen=True)
class StepSwitch:
    """Schalter eines Schritts aus der config.json, z. B. albumTexts.wikipedia."""

    enabled: bool = True
    full: bool = False  # bei jedem Lauf neu abfragen
    retry_after_days: int = 45  # "nicht gefunden" erst nach so vielen Tagen erneut versuchen
    refresh_after_days: int = 0  # auch Gefundenes nach so vielen Tagen neu abfragen (0 = nie)

    @classmethod
    def from_config(cls, cfg: Dict[str, Any], crawlers_enabled: bool, retry_after_days: int = DEFAULT_RETRY_AFTER_DAYS) -> "StepSwitch":
        """retry_after_days: gemeinsamer Wert aus config.json -> retryAfterDays, ein Schritt kann ihn überschreiben."""
        return cls(
            enabled=crawlers_enabled and cfg.get("enabled", True),
            full=cfg.get("full", False),
            retry_after_days=cfg.get("retry_after_days", retry_after_days),
            refresh_after_days=cfg.get("refresh_after_days", 0),
        )


def today() -> str:
    return datetime.date.today().isoformat()


def age_days(status: Optional[Dict[str, Any]]) -> Optional[int]:
    """Wie viele Tage die letzte Suche her ist (None, wenn unbekannt)."""
    try:
        return (datetime.date.today() - datetime.date.fromisoformat((status or {}).get("checked", ""))).days
    except ValueError:
        return None


def not_found_recently(status: Optional[Dict[str, Any]], days: int) -> bool:
    """Wurde in den letzten `days` Tagen gesucht, ohne etwas zu finden?"""
    age = age_days(status)
    return bool(status) and status.get("status") == "not_found" and age is not None and age < days


def is_due(switch: StepSwitch, status: Optional[Dict[str, Any]]) -> bool:
    """Muss der Schritt bei diesem Lauf laufen?"""
    if not switch.enabled:
        return False
    if switch.full or not status or status.get("status") == "error":
        return True
    age = (datetime.date.today() - datetime.date.fromisoformat(status.get("checked", "1970-01-01"))).days
    if status.get("status") == "not_found":
        return age >= switch.retry_after_days
    return bool(switch.refresh_after_days) and age >= switch.refresh_after_days


def result_status(found: bool) -> Dict[str, str]:
    return {"status": "found" if found else "not_found", "checked": today()}


def error_status(exc: Exception) -> Dict[str, str]:
    return {"status": "error", "checked": today(), "error": str(exc)[:200]}
