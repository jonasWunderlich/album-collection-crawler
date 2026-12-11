"""
export_fields.json laden und prüfen.

Pro Attribut:
    enabled   an/aus (aus = Spalte bleibt in der Datenbank, aber leer)
    source    eine Quelle oder eine Liste von Quellen (Namen siehe sources.SOURCES)
    pick      bei mehreren Quellen: "first" (erste mit Wert, Standard), "richest" (die mit den meisten Einträgen
              bzw. dem längsten Text) oder "merge" (Listen zusammenführen, doppelte URLs nur einmal)
    fallback  Quelle, die genommen wird, wenn source nichts liefert
    rules     Regeln aus rules.RULES
    note      freier Text (Entscheidung, Datum); wird nicht ausgewertet

Tippfehler (unbekannte Quelle, Regel oder Einstellung) brechen mit einer klaren Meldung ab, damit nichts still
falsch exportiert wird.
"""

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List

from .rules import RULES
from .sources import SOURCES, source_kind

PICKS = ("first", "richest", "merge")
KEYS = {"enabled", "source", "pick", "fallback", "rules", "note"}


class FieldsConfigError(ValueError):
    pass


@dataclass
class FieldSpec:
    name: str
    enabled: bool = True
    sources: List[str] = field(default_factory=list)
    pick: str = "first"
    fallback: str = ""
    rules: Dict[str, Any] = field(default_factory=dict)
    note: str = ""

    @property
    def kind(self) -> str:
        """Spaltentyp in der Datenbank: 'text' oder 'json' (joinAsText macht aus einer Liste Text)."""
        if "joinAsText" in self.rules:
            return "text"
        return source_kind(self.sources[0])


def parse_field(name: str, raw: Any) -> FieldSpec:
    where = f"export_fields.json -> album.{name}"
    if not isinstance(raw, dict):
        raise FieldsConfigError(f"{where}: erwartet ein Objekt mit enabled/source/rules")
    unknown = set(raw) - KEYS
    if unknown:
        raise FieldsConfigError(f"{where}: unbekannte Einstellung {sorted(unknown)} (erlaubt: {sorted(KEYS)})")
    sources = raw.get("source") or []
    sources = [sources] if isinstance(sources, str) else list(sources)
    if not sources:
        raise FieldsConfigError(f"{where}: source fehlt")
    fallback = raw.get("fallback") or ""
    for source in sources + ([fallback] if fallback else []):
        if source not in SOURCES:
            raise FieldsConfigError(f"{where}: unbekannte Quelle '{source}' (bekannt: {', '.join(sorted(SOURCES))})")
    pick = raw.get("pick") or "first"
    if pick not in PICKS:
        raise FieldsConfigError(f"{where}: pick '{pick}' unbekannt (erlaubt: {', '.join(PICKS)})")
    rules = raw.get("rules") or {}
    if not isinstance(rules, dict):
        raise FieldsConfigError(f"{where}: rules muss ein Objekt sein")
    for rule, value in rules.items():
        if rule not in RULES:
            raise FieldsConfigError(f"{where}: unbekannte Regel '{rule}' (bekannt: {', '.join(RULES)})")
        expected = RULES[rule][1]
        if not isinstance(value, expected) or (expected is int and isinstance(value, bool)):
            raise FieldsConfigError(f"{where}: Regel '{rule}' erwartet {expected.__name__}, nicht {value!r}")
    return FieldSpec(name=name, enabled=bool(raw.get("enabled", True)), sources=sources, pick=pick,
                     fallback=fallback, rules=rules, note=str(raw.get("note") or ""))


def parse_fields(data: Dict[str, Any]) -> List[FieldSpec]:
    album = data.get("album")
    if not isinstance(album, dict):
        raise FieldsConfigError("export_fields.json: Abschnitt \"album\" fehlt")
    return [parse_field(name, raw) for name, raw in album.items()]


def load_fields(path: Path) -> List[FieldSpec]:
    """Liest export_fields.json. Fehlt die Datei, gibt es keine Album-Details (nur die Felder aus library.json)."""
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise FieldsConfigError(f"{path}: kein gültiges JSON ({exc})") from exc
    return parse_fields(data)
