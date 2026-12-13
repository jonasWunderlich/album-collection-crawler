"""
Regeln zum Begrenzen und Umformen eines Werts. Bewusst eine kleine, feste Auswahl, damit export_fields.json lesbar
bleibt. Die Regeln laufen in dieser Reihenfolge: filter, fields, rename, stripDiscogsNumber, maxItems, maxChars,
joinAsText.

    fields              nur diese Unterfelder behalten (Liste von Objekten oder ein Objekt)
    rename              Unterfelder umbenennen: {"rating_max": "ratingMax"}
    filter              nur Einträge, deren Unterfeld einen der Werte enthält: {"role": ["Producer", "Vocals"]}
    stripDiscogsNumber  "Slash (3)" -> "Slash" im Unterfeld "name"
    maxItems            Liste kürzen (0 = alle)
    maxChars            Text kürzen, möglichst am Satzende (0 = alles); bei Objekten die Unterfelder "text"/"about"
    joinAsText          Liste zu einem Text verbinden, der Wert ist das Trennzeichen: "Vinyl, LP, Album"
"""

import re
from collections.abc import Callable
from typing import Any

TEXT_KEYS = ("text", "about")


def _each(value: Any, fn: Callable[[dict[str, Any]], Any]) -> Any:
    """Wendet fn auf ein Objekt oder jedes Objekt einer Liste an."""
    if isinstance(value, dict):
        return fn(value)
    if isinstance(value, list):
        return [fn(v) if isinstance(v, dict) else v for v in value]
    return value


def fields(value: Any, names: list[str]) -> Any:
    return _each(value, lambda d: {k: d[k] for k in names if k in d})


def rename(value: Any, mapping: dict[str, str]) -> Any:
    return _each(value, lambda d: {mapping.get(k, k): v for k, v in d.items()})


def filter_(value: Any, condition: dict[str, list[str]]) -> Any:
    if not isinstance(value, list):
        return value

    def keep(item: Any) -> bool:
        if not isinstance(item, dict):
            return True
        return all(any(w.lower() in str(item.get(key, "")).lower() for w in wanted) for key, wanted in condition.items())

    return [item for item in value if keep(item)]


DISCOGS_NUMBER = re.compile(r"\s\(\d+\)$")


def strip_discogs_number(value: Any, enabled: bool = True) -> Any:
    if not enabled:
        return value

    def strip(d: dict[str, Any]) -> dict[str, Any]:
        result = dict(d)
        if isinstance(result.get("name"), str):
            result["name"] = DISCOGS_NUMBER.sub("", result["name"]).strip()
        if isinstance(result.get("credits"), list):  # Gastmusiker in Tracks
            result["credits"] = strip_discogs_number(result["credits"])
        return result

    return _each(value, strip)


def max_items(value: Any, limit: int) -> Any:
    return value[:limit] if isinstance(value, list) and limit and limit > 0 else value


def shorten(text: str, limit: int) -> str:
    """Kürzt auf höchstens limit Zeichen, möglichst am Satzende, sonst am Wortende, mit '…'."""
    if not limit or limit <= 0 or len(text) <= limit:
        return text
    cut = text[:limit]
    end = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "), cut.rfind("\n"))
    if end >= limit // 2:
        return cut[:end + 1].rstrip()
    space = cut.rfind(" ")
    return (cut[:space] if space > 0 else cut).rstrip() + " …"


def max_chars(value: Any, limit: int) -> Any:
    if isinstance(value, str):
        return shorten(value, limit)
    return _each(value, lambda d: {k: shorten(v, limit) if k in TEXT_KEYS and isinstance(v, str) else v for k, v in d.items()})


def _words(value: Any) -> list[str]:
    if isinstance(value, dict):
        return [w for v in value.values() for w in _words(v)]
    if isinstance(value, list):
        return [w for v in value for w in _words(v)]
    text = str(value).strip() if value not in (None, "") else ""
    return [text] if text else []


def join_as_text(value: Any, separator: str) -> Any:
    """["Vinyl", {"descriptions": ["LP", "Album"]}] -> "Vinyl, LP, Album" (doppelte Wörter nur einmal)."""
    if not isinstance(value, (list, dict)):
        return value
    seen: list[str] = []
    for word in _words(value):
        if word not in seen:
            seen.append(word)
    return separator.join(seen)


# Name in export_fields.json -> (Funktion, erwarteter Typ des Regelwerts)
RULES: dict[str, tuple] = {
    "filter": (filter_, dict),
    "fields": (fields, list),
    "rename": (rename, dict),
    "stripDiscogsNumber": (strip_discogs_number, bool),
    "maxItems": (max_items, int),
    "maxChars": (max_chars, int),
    "joinAsText": (join_as_text, str),
}


def apply_rules(value: Any, rules: dict[str, Any]) -> Any:
    """Wendet die Regeln in der festen Reihenfolge von RULES an."""
    for name, (fn, _) in RULES.items():
        if name in rules and value is not None:
            value = fn(value, rules[name])
    return value
