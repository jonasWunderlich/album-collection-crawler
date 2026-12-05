"""Wikidata (https://www.wikidata.org/w/api.php): Wikipedia-Links und Fakten wie Gründungsjahr oder Bild."""

import logging
import urllib.parse
from typing import Any, Dict, List, Optional, Tuple

from .http import RetryPolicy, fetch_json

log = logging.getLogger(__name__)

API = "https://www.wikidata.org/w/api.php"


def wikipedia_url(wikidata_url: str) -> str:
    """
    Gibt den Wikipedia-Artikel zu einem Wikidata-Eintrag zurück.
    Bevorzugt Englisch, sonst Deutsch. '' wenn es keinen Artikel gibt.
    """
    if not wikidata_url:
        return ""
    entity_id = qid(wikidata_url)
    try:
        data = fetch_json(f"{API}?action=wbgetentities&ids={entity_id}&props=sitelinks/urls&format=json", timeout=10)
    except Exception as exc:
        log.warning("Wikipedia-Link über Wikidata (%s) fehlgeschlagen: %s", wikidata_url, exc)
        return ""

    sitelinks = data.get("entities", {}).get(entity_id, {}).get("sitelinks", {})
    for wiki in ("enwiki", "dewiki"):
        if wiki in sitelinks:
            return sitelinks[wiki].get("url", "")
    return ""


def qid(wikidata_url: str) -> str:
    """'https://www.wikidata.org/wiki/Q1' -> 'Q1'"""
    return (wikidata_url or "").rstrip("/").split("/")[-1]


def fetch_entity(entity_id: str, props: str = "claims|sitelinks/urls|descriptions") -> Dict[str, Any]:
    """Lädt einen Wikidata-Eintrag (Aussagen, Wikipedia-Links, Kurzbeschreibungen in en/de)."""
    params = urllib.parse.urlencode({"action": "wbgetentities", "ids": entity_id, "props": props, "languages": "en|de", "format": "json"})
    return fetch_json(f"{API}?{params}", timeout=10).get("entities", {}).get(entity_id, {})


def sitelink_urls(entity: Dict[str, Any], languages=("en", "de")) -> Dict[str, str]:
    """{'en': 'https://en.wikipedia.org/wiki/...', 'de': ...} für die gewünschten Sprachen."""
    sitelinks = entity.get("sitelinks", {})
    return {lang: sitelinks[f"{lang}wiki"]["url"] for lang in languages if sitelinks.get(f"{lang}wiki", {}).get("url")}


def wikipedia_urls(wikidata_url: str, languages=("en", "de")) -> Dict[str, str]:
    """
    Alle Wikipedia-Artikel zu einem Wikidata-Eintrag in den gewünschten Sprachen,
    z. B. {"en": "https://en.wikipedia.org/wiki/...", "de": "..."}.
    """
    if not wikidata_url:
        return {}
    return sitelink_urls(fetch_entity(qid(wikidata_url), props="sitelinks/urls"), languages)


# Aussagen, die für Künstler und Labels übernommen werden (Wikidata-Property -> Name)
FACT_PROPERTIES = {
    "P571": "inception",  # gegründet
    "P576": "dissolved",  # aufgelöst
    "P569": "born",
    "P570": "died",
    "P856": "website",
    "P18": "image",
    "P154": "logo",
}

COMMONS_FILE = "https://commons.wikimedia.org/wiki/Special:FilePath/"


def _claim_value(claim: Dict[str, Any]) -> str:
    value = ((claim.get("mainsnak") or {}).get("datavalue") or {}).get("value")
    if isinstance(value, dict) and "time" in value:  # '+1977-00-00T00:00:00Z', Genauigkeit 9=Jahr, 10=Monat, 11=Tag
        length = {9: 4, 10: 7}.get(value.get("precision"), 10)
        return value["time"].lstrip("+")[:length]
    return value if isinstance(value, str) else ""


def facts(entity: Dict[str, Any]) -> Dict[str, Any]:
    """
    Die wichtigsten Aussagen eines Eintrags, z. B.
    {'inception': '1977', 'dissolved': '1980', 'image': 'https://commons...', 'description': {'en': 'American punk band'}}
    """
    result: Dict[str, Any] = {}
    claims = entity.get("claims", {})
    for prop, name in FACT_PROPERTIES.items():
        values = [v for v in (_claim_value(c) for c in claims.get(prop, [])) if v]
        if values:
            value = values[0]
            if name in ("image", "logo"):
                value = COMMONS_FILE + urllib.parse.quote(value.replace(" ", "_"))
            result[name] = value
    descriptions = {lang: d.get("value", "") for lang, d in entity.get("descriptions", {}).items() if d.get("value")}
    if descriptions:
        result["description"] = descriptions
    return result


# ── Suche und Aussagen für Genres, Styles, Länder und Städte ─────────────

SPARQL = "https://query.wikidata.org/sparql"

# Der Server bricht Abfragen nach 60 s ab (HTTP 500); wir warten etwas länger, damit seine Antwort ankommt.
# Nur ein weiterer Versuch nach 10 s: eine Abfrage, die in den Timeout läuft, tut das meist wieder, und solange
# wartet jeder Worker (eine SPARQL-Abfrage zur Zeit). Der Schritt bekommt dann "error" und läuft beim nächsten Mal wieder.
# 429 regelt rate_limit.py (Retry-After).
SPARQL_TIMEOUT = 65
SPARQL_RETRY = RetryPolicy(
    attempts=2,
    retry_status=lambda status: status in (500, 502, 503, 504),
    status_wait=lambda status, attempt: 10,
    error_wait=10,
)


def search(name: str, lang: str = "en", limit: int = 7) -> List[Dict[str, str]]:
    """
    Kandidaten für einen Namen: [{'id': 'Q...', 'label': ..., 'description': ..., 'match': ...}]
    'match' ist der Name, über den die Suche den Eintrag gefunden hat (Label oder Alias, auch in anderen
    Sprachen als lang, z. B. 'Lisboa' für Lissabon).
    """
    params = urllib.parse.urlencode(
        {"action": "wbsearchentities", "search": name, "language": lang, "uselang": lang, "type": "item", "limit": limit, "format": "json"}
    )
    return [
        {"id": r.get("id", ""), "label": r.get("label", ""), "description": r.get("description", ""),
         "match": (r.get("match") or {}).get("text", "")}
        for r in fetch_json(f"{API}?{params}", timeout=10).get("search", [])
        if r.get("id")
    ]


def find_by_property(prop: str, value: str) -> str:
    """Eintrag mit einer bestimmten Aussage, z. B. ('P297', 'GB') -> 'Q145'. '' wenn es nicht genau einen gibt."""
    params = urllib.parse.urlencode({"action": "query", "list": "search", "srsearch": f'haswbstatement:"{prop}={value}"', "srlimit": 2, "format": "json"})
    hits = [h.get("title", "") for h in fetch_json(f"{API}?{params}", timeout=10).get("query", {}).get("search", [])]
    return hits[0] if len(hits) == 1 else ""


def fetch_entities(ids: List[str], props: str = "claims|labels|descriptions|sitelinks/urls") -> Dict[str, Dict[str, Any]]:
    """Mehrere Einträge auf einmal (höchstens 50 pro Abfrage)."""
    result: Dict[str, Dict[str, Any]] = {}
    ids = [i for i in dict.fromkeys(ids) if i]
    for start in range(0, len(ids), 50):
        params = urllib.parse.urlencode(
            {"action": "wbgetentities", "ids": "|".join(ids[start : start + 50]), "props": props, "languages": "en|de", "format": "json"}
        )
        result.update(fetch_json(f"{API}?{params}", timeout=15).get("entities", {}))
    return result


def claim_ids(entity: Dict[str, Any], prop: str) -> List[str]:
    """QIDs einer Aussage, z. B. claim_ids(post_punk, 'P279') -> ['Q3071', ...]"""
    result = []
    for claim in entity.get("claims", {}).get(prop, []):
        value = ((claim.get("mainsnak") or {}).get("datavalue") or {}).get("value")
        if isinstance(value, dict) and value.get("id"):
            result.append(value["id"])
    return result


def claim_value(entity: Dict[str, Any], prop: str) -> str:
    """Erster einfacher Wert einer Aussage (Text, Datum)."""
    values = [v for v in (_claim_value(c) for c in entity.get("claims", {}).get(prop, [])) if v]
    return values[0] if values else ""


EARTH = "Q2"


def on_earth(entity: Dict[str, Any]) -> bool:
    """Liegt der Eintrag auf der Erde? Nein bei 'befindet sich auf Himmelskörper' (P376) Mars, Mond, ...
    (z. B. der Marskrater Lisboa statt Lissabon)."""
    bodies = claim_ids(entity, "P376")
    return not bodies or EARTH in bodies


def _globe(value: Dict[str, Any]) -> str:
    """QID des Himmelskörpers einer Koordinate; fehlt die Angabe, ist die Erde gemeint."""
    return qid(str(value.get("globe") or "")) or EARTH


def coordinates(entity: Dict[str, Any]) -> Optional[Tuple[float, float]]:
    """(Breite, Länge) aus P625, nur Koordinaten auf der Erde (globe Q2), nie Mars- oder Mondkoordinaten."""
    if not on_earth(entity):
        return None
    for claim in entity.get("claims", {}).get("P625", []):
        value = ((claim.get("mainsnak") or {}).get("datavalue") or {}).get("value")
        if isinstance(value, dict) and "latitude" in value and _globe(value) == EARTH:
            return round(float(value["latitude"]), 4), round(float(value["longitude"]), 4)
    return None


# Flächeneinheiten in Wikidata -> Faktor zu km²
AREA_UNITS = {"Q712226": 1.0, "Q35852": 0.01, "Q25343": 1e-6, "Q232291": 2.589988, "Q81292": 0.004047}


def area_km2(entity: Dict[str, Any]) -> Optional[float]:
    """Fläche aus P2046 in km², None wenn unbekannt oder in einer unbekannten Einheit."""
    for claim in entity.get("claims", {}).get("P2046", []):
        value = ((claim.get("mainsnak") or {}).get("datavalue") or {}).get("value")
        if isinstance(value, dict) and "amount" in value:
            factor = AREA_UNITS.get(str(value.get("unit", "")).rsplit("/", 1)[-1])
            if factor:
                return round(float(value["amount"]) * factor, 2)
    return None


def labels(entity: Dict[str, Any]) -> Dict[str, str]:
    return {lang: v.get("value", "") for lang, v in entity.get("labels", {}).items() if v.get("value")}


def descriptions(entity: Dict[str, Any]) -> Dict[str, str]:
    return {lang: d.get("value", "") for lang, d in entity.get("descriptions", {}).items() if d.get("value")}


def commons_url(entity: Dict[str, Any], prop: str = "P18") -> str:
    value = claim_value(entity, prop)
    return COMMONS_FILE + urllib.parse.quote(value.replace(" ", "_")) if value else ""


def subclasses(entity_id: str, limit: int = 50) -> List[str]:
    """Einträge, die 'Unterklasse von' (P279) diesem sind, z. B. Untergenres."""
    rows = sparql(f"SELECT ?item WHERE {{ ?item wdt:P279 wd:{entity_id} . }} LIMIT {limit}")
    return [qid(row["item"]) for row in rows if row.get("item")]


def sparql(query: str) -> List[Dict[str, str]]:
    """
    Führt eine SPARQL-Abfrage aus: eine Zeile pro Ergebnis, {variable: wert}.
    Alle Worker teilen sich den Endpunkt (eine Abfrage zur Zeit, siehe rate_limit.py).
    """
    params = urllib.parse.urlencode({"query": query, "format": "json"})
    data = fetch_json(f"{SPARQL}?{params}", headers={"Accept": "application/sparql-results+json"},
                      timeout=SPARQL_TIMEOUT, retry=SPARQL_RETRY)
    return [{k: v.get("value", "") for k, v in row.items()} for row in data.get("results", {}).get("bindings", [])]
