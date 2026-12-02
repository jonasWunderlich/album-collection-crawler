"""
Welche Stadt mit einem Namen aus library.json gemeint ist (Schritt "wikidata" für Städte, enrich/topic.py).

In library.json ist das Land meist das Herkunftsland des Künstlers, die Stadt dagegen der Ort, an dem er lebt
oder das Album aufgenommen hat. Beides muss nicht zusammenpassen: eine kanadische Band, die in Sydney aufnimmt,
meint Sydney in Australien und nicht Sydney in Nova Scotia. Das Land ist deshalb nur ein Hinweis, keine Bedingung.

    choose(name, country_qid)   bester Treffer der Wikidata-Suche:
                                  - Name oder Alias passt genau, Koordinaten vorhanden
                                  - bekanntere Orte zuerst (Anzahl Wikipedia-Sprachversionen)
                                  - liegt der Ort im Land der Alben, zählt er COUNTRY_BONUS-mal so viel

RESOLVER_VERSION steht in entity.json -> wikidata.resolver. Städte, die eine ältere Version per Suche
zugeordnet hat, werden einmal neu zugeordnet (topic.py, recheck).
"""

import re
from typing import Any, Dict, List, Tuple

from ..sources import wikidata

RESOLVER_VERSION = 2
COUNTRY_BONUS = 2.0
SEARCH_LIMIT = 10
LANGUAGES = ("en", "de")


def _norm(name: str) -> str:
    return re.sub(r"[^\w]+", "", (name or "").lower())


def _names(entity: Dict[str, Any]) -> List[str]:
    names = [v.get("value", "") for v in (entity.get("labels") or {}).values()]
    names += [a.get("value", "") for aliases in (entity.get("aliases") or {}).values() for a in aliases]
    return [_norm(n) for n in names if n]


def score(entity: Dict[str, Any], country_qid: str) -> float:
    """Bekanntheit (Sprachversionen + 1), mal COUNTRY_BONUS, wenn der Ort im Land der Alben liegt."""
    known = len(entity.get("sitelinks") or {}) + 1
    return known * (COUNTRY_BONUS if country_qid and country_qid in wikidata.claim_ids(entity, "P17") else 1.0)


def candidates(name: str) -> List[str]:
    """QIDs aus der Wikidata-Suche (en, de), ohne Doppelte, in Suchreihenfolge."""
    ids: List[str] = []
    for lang in LANGUAGES:
        ids += [c["id"] for c in wikidata.search(name, lang=lang, limit=SEARCH_LIMIT)]
    return list(dict.fromkeys(ids))


def choose(name: str, country_qid: str = "") -> Tuple[str, str]:
    """(QID, "search") des bekanntesten passenden Orts, ("", "") wenn keiner passt."""
    ids = candidates(name)
    entities = wikidata.fetch_entities(ids, props="claims|labels|aliases|sitelinks") if ids else {}
    wanted = _norm(name)
    best, best_score = "", 0.0
    for qid in ids:  # bei Gleichstand gewinnt der frühere Suchtreffer
        entity = entities.get(qid) or {}
        if not wikidata.coordinates(entity) or wanted not in _names(entity):
            continue
        value = score(entity, country_qid)
        if value > best_score:
            best, best_score = qid, value
    return (best, "search") if best else ("", "")


def needs_recheck(data: Dict[str, Any]) -> bool:
    """Per Suche zugeordnet, aber mit einer älteren Logik (die das Land als Bedingung nahm)."""
    facts = data.get("wikidata") or {}
    return facts.get("matched_by") == "search" and facts.get("resolver", 1) < RESOLVER_VERSION


# Was zu einer falsch zugeordneten Stadt gehört und beim Neuzuordnen wegfällt
PLACE_FIELDS = ("wikidata", "scene", "venues", "area", "texts", "links", "images")


def reset(data: Dict[str, Any]) -> None:
    """Vergisst die alte Zuordnung, damit alle Schritte für die neue Stadt laufen."""
    for field in PLACE_FIELDS:
        data.pop(field, None)
    for key in ("wikidata", "musicbrainzArea"):
        (data.get("ids") or {}).pop(key, None)
    data["status"] = {}
