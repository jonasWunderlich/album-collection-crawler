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


@dataclass(frozen=True)
class StepSwitch:
    """Schalter eines Schritts aus der config.json, z. B. albumTexts.wikipedia."""

    enabled: bool = True
    full: bool = False  # bei jedem Lauf neu abfragen
    retry_after_days: int = 30  # "nicht gefunden" erst nach so vielen Tagen erneut versuchen
    refresh_after_days: int = 0  # auch Gefundenes nach so vielen Tagen neu abfragen (0 = nie)

    @classmethod
    def from_config(cls, cfg: Dict[str, Any], crawlers_enabled: bool) -> "StepSwitch":
        return cls(
            enabled=crawlers_enabled and cfg.get("enabled", True),
            full=cfg.get("full", False),
            retry_after_days=cfg.get("retry_after_days", 30),
            refresh_after_days=cfg.get("refresh_after_days", 0),
        )


def today() -> str:
    return datetime.date.today().isoformat()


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
