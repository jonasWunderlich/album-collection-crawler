"""
Welche Stadt mit einem Namen aus library.json gemeint ist (Schritt "wikidata" für Städte, enrich/topic.py).

In library.json ist das Land meist das Herkunftsland des Künstlers, die Stadt dagegen der Ort, an dem er lebt
oder das Album aufgenommen hat. Beides muss nicht zusammenpassen: eine kanadische Band, die in Sydney aufnimmt,
meint Sydney in Australien und nicht Sydney in Nova Scotia. Das Land ist deshalb nur ein Hinweis, keine Bedingung.

    choose(name, country_qid, state)
                                bester Treffer der Wikidata-Suche:
                                  - nur Orte auf der Erde (keine Krater auf Mars oder Mond, wikidata.on_earth)
                                    mit Erd-Koordinaten (globe Q2)
                                  - Name oder Alias passt genau (auch in anderen Sprachen: "Lisboa" ist Lissabon;
                                    zählt, wenn die Suche den Ort über genau diesen Namen gefunden hat)
                                  - steht ein state dabei ("Portland, ME", "London, Greater London"), gewinnen
                                    Orte, deren Beschreibung ihn nennt ("city in Cumberland County, Maine, ...");
                                    nennt ihn keine, entscheidet wie sonst die Bekanntheit
                                  - bekanntere Orte zuerst (Anzahl Wikipedia-Sprachversionen)
                                  - liegt der Ort im Land der Alben, zählt er COUNTRY_BONUS-mal so viel

RESOLVER_VERSION steht in entity.json -> wikidata.resolver. Städte, die eine ältere Version per Suche
zugeordnet hat, werden einmal neu zugeordnet (topic.py, recheck). Ebenso Städte, deren Bundesstaat
(wikidata.stateHint) noch nicht bei der Zuordnung berücksichtigt wurde. Version 3: Orte außerhalb der Erde
ausgeschlossen; findet die neue Logik keinen Ort, wird die alte (falsche) Zuordnung trotzdem verworfen.
"""

import re
from typing import Any, Dict, List, Tuple

from ..core.cities import REGIONS, region_name
from ..sources import wikidata

RESOLVER_VERSION = 3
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


def in_state(entity: Dict[str, Any], state: str) -> bool:
    """Nennt die Beschreibung (en/de) den state (Kürzel ausgeschrieben: 'ME' -> 'Maine')?"""
    wanted = region_name(state).lower()
    if not wanted:
        return False
    longer = [n.lower() for n in REGIONS.values() if wanted in n.lower() and n.lower() != wanted]  # West Virginia, Arkansas
    for text in wikidata.descriptions(entity).values():
        text = text.lower()
        for other in longer:
            text = text.replace(other, " ")
        if re.search(rf"(?<!\w){re.escape(wanted)}(?!\w)", text):
            return True
    return False


def candidates(name: str) -> Dict[str, List[str]]:
    """{QID: [Namen, über die die Suche ihn gefunden hat]} aus der Wikidata-Suche (en, de), in Suchreihenfolge."""
    found: Dict[str, List[str]] = {}
    for lang in LANGUAGES:
        for hit in wikidata.search(name, lang=lang, limit=SEARCH_LIMIT):
            found.setdefault(hit["id"], []).extend(_norm(hit.get(key, "")) for key in ("label", "match") if hit.get(key))
    return found


def choose(name: str, country_qid: str = "", state: str = "") -> Tuple[str, str]:
    """(QID, "search") des bekanntesten passenden Orts, ("", "") wenn keiner passt."""
    found = candidates(name)
    ids = list(found)
    entities = wikidata.fetch_entities(ids, props="claims|labels|aliases|descriptions|sitelinks") if ids else {}
    wanted = _norm(name)
    best, best_score = "", (False, 0.0)
    for qid in ids:  # bei Gleichstand gewinnt der frühere Suchtreffer
        entity = entities.get(qid) or {}
        if not wikidata.coordinates(entity):  # auch: nicht auf der Erde
            continue
        if wanted not in _names(entity) and wanted not in found[qid]:
            continue
        value = (in_state(entity, state), score(entity, country_qid))  # der Bundesstaat schlägt die Bekanntheit
        if value > best_score:
            best, best_score = qid, value
    return (best, "search") if best else ("", "")


def needs_recheck(data: Dict[str, Any], state: str = "") -> bool:
    """Per Suche zugeordnet, aber mit einer älteren Logik (Land als Bedingung) oder ohne den Bundesstaat."""
    facts = data.get("wikidata") or {}
    if facts.get("matched_by") != "search":
        return False
    return facts.get("resolver", 1) < RESOLVER_VERSION or facts.get("stateHint", "") != state


# Was zu einer falsch zugeordneten Stadt gehört und beim Neuzuordnen wegfällt
PLACE_FIELDS = ("wikidata", "scene", "venues", "area", "texts", "links", "images")


def reset(data: Dict[str, Any]) -> None:
    """Vergisst die alte Zuordnung, damit alle Schritte für die neue Stadt laufen."""
    for field in PLACE_FIELDS:
        data.pop(field, None)
    for key in ("wikidata", "musicbrainzArea"):
        (data.get("ids") or {}).pop(key, None)
    data["status"] = {}
