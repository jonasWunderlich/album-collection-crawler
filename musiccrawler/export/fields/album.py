"""
Album-Details bauen: für jedes Attribut aus export_fields.json die Quelle(n) holen, bei mehreren Quellen auswählen
oder zusammenführen, dann die Regeln anwenden. Ausgeschaltete Attribute und leere Ergebnisse sind None.
"""

from typing import Any, Dict, List, Optional

from .config import FieldSpec
from .rules import apply_rules
from .sources import SOURCES, Context


def _size(value: Any) -> int:
    if isinstance(value, (list, dict)):
        return len(value)
    if isinstance(value, str):
        return len(value)
    return 0 if value is None else 1


def _merge(values: List[Any]) -> Optional[List[Any]]:
    merged: List[Any] = []
    seen = set()
    for value in values:
        for item in value if isinstance(value, list) else [value]:
            key = item.get("url") if isinstance(item, dict) and item.get("url") else repr(item)
            if key not in seen:
                seen.add(key)
                merged.append(item)
    return merged or None


def _empty(value: Any) -> bool:
    return value is None or value == "" or value == [] or value == {}


def resolve(spec: FieldSpec, ctx: Context) -> Any:
    """Der Wert eines Attributs für ein Album, None wenn aus oder leer."""
    if not spec.enabled:
        return None
    values = [v for v in (SOURCES[s](ctx) for s in spec.sources) if not _empty(v)]
    if spec.pick == "merge":
        value = _merge(values)
    elif spec.pick == "richest":
        value = max(values, key=_size) if values else None
    else:
        value = values[0] if values else None
    if _empty(value) and spec.fallback:
        value = SOURCES[spec.fallback](ctx)
    value = apply_rules(value, spec.rules)
    return None if _empty(value) else value


def build_details(specs: List[FieldSpec], album: Dict[str, Any], entry: Dict[str, Any], texts: Dict[str, Any]) -> Dict[str, Any]:
    """{"type": "Album", "tracks": [...], "labels": None, …} in der Reihenfolge von export_fields.json."""
    ctx = Context(album=album, entry=entry or {}, texts=texts or {})
    return {spec.name: resolve(spec, ctx) for spec in specs}
