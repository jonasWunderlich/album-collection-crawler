"""
Einträge (dicts) -> Spalten und Zeilen.

Spaltentyp pro Spalte aus den Werten: bool -> boolean (0/1), int -> integer, int + float -> real, Text -> text,
sobald ein Wert eine Liste oder ein Objekt ist -> json (dann werden alle Werte der Spalte als JSON-Text gespeichert).
Gemischte Text/Zahl-Spalten werden text.
"""

import json
import logging
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

log = logging.getLogger(__name__)


@dataclass
class Column:
    name: str
    kind: str


def _kind(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "real"
    if isinstance(value, (list, dict)):
        return "json"
    return "text"


def _combine(a: Optional[str], b: Optional[str]) -> Optional[str]:
    if a is None or a == b:
        return b if a is None else a
    if b is None:
        return a
    if "json" in (a, b):
        return "json"
    if {a, b} == {"integer", "real"}:
        return "real"
    return "text"


def infer_columns(entries: Iterable[Dict[str, Any]], first: Sequence[str] = (), extra: Optional[Mapping[str, str]] = None) -> List[Column]:
    """
    Alle Felder aller Einträge in der Reihenfolge des ersten Auftretens; first vorne.
    extra: Spalte -> Typ, gibt es immer und mit genau diesem Typ (z. B. Album-Details, auch wenn alle leer sind).
    """
    extra = extra or {}
    order: List[str] = list(first) + [name for name in extra if name not in first]
    kinds: Dict[str, Optional[str]] = {name: None for name in order}
    for entry in entries:
        for name, value in entry.items():
            if name not in kinds:
                kinds[name] = None
                order.append(name)
            kinds[name] = _combine(kinds[name], _kind(value))
    for name, kind in extra.items():
        if kinds.get(name) == "json" and kind != "json":
            log.warning("Datenbank: Spalte %s enthält Listen/Objekte, ist aber als %s eingetragen; wird json.", name, kind)
            continue
        kinds[name] = kind
    return [Column(name, kinds[name] or "text") for name in order]


def to_value(value: Any, kind: str) -> Any:
    if value is None:
        return None
    if kind == "json":
        return json.dumps(value, ensure_ascii=False)
    if kind == "boolean":
        return 1 if value else 0
    if kind == "text" and not isinstance(value, str):
        return str(value)
    return value


def to_rows(entries: Iterable[Dict[str, Any]], columns: List[Column]) -> List[Tuple[Any, ...]]:
    return [tuple(to_value(entry.get(c.name), c.kind) for c in columns) for entry in entries]


SQL_TYPES = {"text": "TEXT", "integer": "INTEGER", "real": "REAL", "boolean": "INTEGER", "json": "TEXT"}
